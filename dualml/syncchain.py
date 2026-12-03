"""Pure bookkeeping of the stage chain run by one click of the sync window.

No I/O: the caller performs each stage, then reports the outcome with
`Chain.done`.
"""

from dataclasses import dataclass

WRITE, RELOAD, VERIFY, SWITCH, SETTLE, BORN, TABLES = (
    "write", "reload", "verify", "switch", "settle", "born", "tables")

_RESULTS = ("ok", "nothing", "again", "failed")


@dataclass(frozen=True)
class Stage:
    """One step; `role` is the world it acts on (SWITCH: the world to load)."""
    kind: str
    role: str


def _step(role, tables=False):
    """WRITE, RELOAD, VERIFY of `role`; with `tables` the copy of the master's
    tables (TABLES) right after the write, before the reload."""
    return ((Stage(WRITE, role),) + ((Stage(TABLES, role),) if tables else ())
            + (Stage(RELOAD, role), Stage(VERIFY, role)))


def plan(loaded, target, step_here, tables_there=False, tables_here=False):
    """Stages of a click: a step on the loaded world, then on the target.
    `tables_there`: the step on the target (a world other than the loaded one)
    is followed by the copy of the master's tables; `tables_here`: the step on
    the loaded world (the slave's transplant) is."""
    stages = _step(loaded, tables_here) if step_here else ()
    if target != loaded:
        stages += (Stage(SWITCH, target),) + _step(target, tables_there)
    return stages


def birth_plan(stage):
    """Stages of the first synchronisation, from the master loaded.

    `stage` is "" (start) or "slave_done" (resume after the slave).
    """
    if stage == "":
        return (Stage(SETTLE, "master"), Stage(SWITCH, "slave"),
                Stage(SETTLE, "slave")) + _step("slave") + (
            Stage(SWITCH, "master"),) + birth_plan("slave_done")
    if stage == "slave_done":
        return _step("master") + (Stage(BORN, "master"),)
    raise ValueError(f"unknown birth stage: {stage!r}")


class Chain:
    """Walks a tuple of stages, driven by the result of each one."""

    def __init__(self, stages):
        self._stages = tuple(stages)
        self._index = 0
        self._failed = False
        self._again_used = False   # a SETTLE was already repeated
        self._saved = set()        # roles reloaded and not written since

    def current(self):
        if self._failed or self._index >= len(self._stages):
            return None
        return self._stages[self._index]

    def done(self, result):
        if result not in _RESULTS:
            raise ValueError(f"unknown result: {result!r}")
        stage = self.current()
        if stage is None:
            raise ValueError("no current stage")
        if result == "nothing" and stage.kind not in (WRITE, TABLES):
            raise ValueError("'nothing' is only valid after a write or the tables")
        if result == "again" and stage.kind != SETTLE:
            raise ValueError("'again' is only valid after a settle")

        if result == "again" and self._again_used:
            result = "failed"
        if result == "failed":
            self._failed = True
            if stage.kind in (WRITE, TABLES):
                self._saved.discard(stage.role)  # may be half-written
            return
        if result == "again":
            self._again_used = True
            return

        self._again_used = False
        self._index += 1
        if stage.kind == WRITE:
            if result == "ok":
                self._saved.discard(stage.role)
            else:  # "nothing": skip the tables, reload and verify that follow
                while (self.current() is not None
                       and self.current().kind in (TABLES, RELOAD, VERIFY)):
                    self._index += 1
        elif stage.kind == TABLES:
            # "ok" or "nothing": the reload and the check of the write go on
            if result == "ok":
                self._saved.discard(stage.role)
        elif stage.kind == RELOAD:
            self._saved.add(stage.role)

    def saved_here(self, role):
        """A reload of `role` completed here with no write on it since."""
        return role in self._saved

    def finished(self):
        return self.current() is None

    def failed(self):
        return self._failed
