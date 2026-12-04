"""No test ever shows a window (ruling R75 (3)): imported by every test module that builds a
DualML window, before `dualml.app`.

- `tkinter.Tk` / `tkinter.Toplevel` stay real Tcl objects (the window's tests need their
  widgets), but every one is WITHDRAWN as soon as it is created, before any idle event can map
  it. The patch is on the classes' own `__init__`, so `App` (a `Tk` subclass defined when
  `dualml.app` was imported, before or after this module) is covered too.
- every call that could map, raise into view or take the focus (`deiconify`, `iconify`,
  `state("normal")`, `focus_force`, `focus_set`, `grab_set`) is a recorded no-op;
  `mainloop`, `wait_window`, `wait_visibility` raise.
- every `messagebox`, `filedialog`, `simpledialog` and `commondialog` dialog RAISES `Blocked`
  unless the test replaces it itself (`mock.patch` puts its own object in place).
- every window is checked when it is destroyed: one found mapped (or not withdrawn) is kept
  in `MAPPED`; `assert_nothing_mapped` (each window module's `tearDownModule`) fails then.
- `RECORD`: what was asked for (an `update_idletasks`, a blocked dialog, …), for the reports.

Installing twice changes nothing."""
import tkinter
import tkinter.commondialog as _cd
import tkinter.filedialog as _fd
import tkinter.messagebox as _mb
import tkinter.simpledialog as _sd
import weakref

RECORD: list[str] = []          # what the tests asked for, in order
MAPPED: list[str] = []          # windows found mapped or not withdrawn
CREATED: list = []              # weak references to every window made


class Blocked(Exception):
    """A real dialog or event loop was asked for in a test."""


def _note(what: str) -> None:
    RECORD.append(what)


def _blocked(name: str):
    def f(*args, **kwargs):
        _note(name)
        raise Blocked("a real %s was asked for in a test" % name)
    f.screenguard = True
    f.__name__ = "blocked_" + name.replace(".", "_")
    return f


def _noop(name: str):
    def f(self, *args, **kwargs):
        _note(name)
        return ""
    f.screenguard = True
    return f


def _check(window) -> None:
    """A window about to be destroyed must never have been shown."""
    try:
        if not window.winfo_exists():
            return
        state = tkinter.Wm.wm_state(window)
        if window.winfo_ismapped() or state != "withdrawn":
            MAPPED.append("%s (%s, mapped=%s)" % (window, state, window.winfo_ismapped()))
    except tkinter.TclError:
        pass


def install() -> None:
    if getattr(tkinter.Tk.__init__, "screenguard", False):
        return
    for name in ("showinfo", "showwarning", "showerror", "askquestion", "askokcancel", "askyesno",
                 "askyesnocancel", "askretrycancel"):
        setattr(_mb, name, _blocked("messagebox." + name))
    for name in dir(_fd):
        if name.startswith("ask"):
            setattr(_fd, name, _blocked("filedialog." + name))
    for name in ("askstring", "askinteger", "askfloat"):
        setattr(_sd, name, _blocked("simpledialog." + name))
    _cd.Dialog.show = _blocked("commondialog.Dialog.show")

    for cls in (tkinter.Tk, tkinter.Toplevel):
        real_init, real_destroy = cls.__init__, cls.destroy

        def init(self, *args, _real=real_init, **kwargs):
            _real(self, *args, **kwargs)
            tkinter.Wm.wm_withdraw(self)          # before any idle event: never mapped
            CREATED.append(weakref.ref(self))

        def destroy(self, _real=real_destroy):
            _check(self)
            _real(self)
        init.screenguard = destroy.screenguard = True
        cls.__init__, cls.destroy = init, destroy

    tkinter.Wm.deiconify = tkinter.Wm.wm_deiconify = _noop("deiconify")
    tkinter.Wm.iconify = tkinter.Wm.wm_iconify = _noop("iconify")
    real_state = tkinter.Wm.wm_state

    def state(self, newstate=None):
        if newstate is None:
            return real_state(self)
        _note("state(%s)" % newstate)
        return ""
    tkinter.Wm.state = tkinter.Wm.wm_state = state
    for name in ("focus_force", "focus_set", "focus", "grab_set", "grab_set_global"):
        setattr(tkinter.Misc, name, _noop(name))

    def raising(name):
        def f(self, *args, **kwargs):
            _note(name)
            raise Blocked("%s was asked for in a test" % name)
        return f
    for name in ("mainloop", "wait_window", "wait_visibility"):
        setattr(tkinter.Misc, name, raising(name))
    tkinter.mainloop = _blocked("tkinter.mainloop")
    real_idle = tkinter.Misc.update_idletasks
    real_update = tkinter.Misc.update

    def idle(self):
        _note("update_idletasks")
        return real_idle(self)

    def update(self):
        _note("update")
        return real_update(self)
    tkinter.Misc.update_idletasks, tkinter.Misc.update = idle, update


def assert_nothing_mapped() -> None:
    """No window made so far was ever mapped (those still alive are checked now)."""
    for ref in CREATED:
        window = ref()
        if window is not None:
            _check(window)
    if MAPPED:
        found = list(MAPPED)
        MAPPED.clear()
        raise AssertionError("a window was shown during the tests: %s" % "; ".join(found))


install()
