# Campioni del segnale "menu pronto"

Byte reali letti dal gioco (`FL_2027.exe`) il 29/11/2026 con `tools\menuprobe.py sample`, in sola lettura. Servono ai test di `dualml/menustate.py` (piano 2c, Task 2). La ricetta completa è in `docs/re-notes.md`, sezione "Segnale del menu (29/11/2026)".

## Formato dei file `.bin`

Una sequenza di record, uno dopo l'altro, fino alla fine del file:

| Byte | Contenuto |
|---|---|
| 8 | indirizzo nel processo del gioco (u64, little endian) |
| 4 | lunghezza `n` (u32) |
| `n` | i byte letti a quell'indirizzo |

La base del modulo `FL_2027.exe` era `0x140000000` in tutte le sessioni (il modulo non viene spostato); gli indirizzi sotto sono scritti come base + offset.

Ordine dei record:

1. **Contatore c1**: indirizzo base + `0x36F95E0`, `0x20` byte. Dentro: puntatore (qword, +0x00), **c1** = i32 a +0x08 (cioè base + `0x36F95E8`), controllo = i32 a +0x10 (base + `0x36F95F0`), sempre 256 con una partita avviata; 0 sulla schermata del titolo.
2. **Contatore c2**: indirizzo base + `0x372CFD0`, `0x18` byte. Dentro: tabella dei metodi (qword, +0x00), che deve valere base + `0x2999888`, e **c2** = i32 a +0x08 (base + `0x372CFD8`).
3. **Selettori** (zero, uno o più record): ciascuno all'indirizzo del selettore meno 8, `0xB0` byte. Dentro, rispetto all'inizio del record:
   - +0x00: testa del blocco di memoria (qword). Blocco vivo: `(h & 0xE) == 2`, cioè ultima cifra 2 o 3, e `0xB0 <= (h & ~0xF) <= 0x100` (visti `0xB3`, `0xC3`, `0xB2` e `0xC2`);
   - +0x08: tabella dei metodi (qword) = base + `0x27C1AC0`;
   - +0x98: indicatore (i32), 1 per le finestre Sì/No, 0 altrimenti (= selettore + `0x90`);
   - +0x9C: indice della voce selezionata (i32) (= selettore + `0x94`).

I selettori di un campione sono quelli trovati dalla ricerca del momento (regioni private `PAGE_READWRITE` fino a 1 MiB). Un processo finto può servire ogni record come una regione a sé: la ricerca della tabella dei metodi allineata a 8 ritrova gli stessi selettori.

## Contenuto e stato atteso

`pronto` = livello 1, `avanzamento` = livello 2, `libero` = livello 3; "—" = sconosciuto (`None`). Regola: pronto se (c1, c2) = (130, 57) ed esiste un solo selettore vivo, con indicatore 0 e indice 0…5; avanzamento = indice 0 (solo se pronto); libero = sì se pronto, no se ci sono almeno due selettori vivi, altrimenti sconosciuto. Controlli falliti (record 1 o 2) → tutto sconosciuto.

| File | Schermata (verificata con la schermata accanto) | c1 | c2 | Selettori (indicatore, indice) | pronto | avanzamento | libero |
|---|---|---|---|---|---|---|---|
| `menu_avanzamento.bin` | Frosinone, riga delle schede, cursore su «Avanzamento» | 130 | 57 | (0, 0) | sì | sì | sì |
| `menu_avanzamento_roma.bin` | AS Roma, riga delle schede, cursore su «Avanzamento» | 130 | 57 | (0, 0) | sì | sì | sì |
| `menu_scheda2.bin` | Frosinone, riga, cursore su «Info sulla mia squadra» | 130 | 57 | (0, 2) | sì | no | sì |
| `menu_sistema.bin` | Frosinone, riga, cursore su «Sistema» | 130 | 57 | (0, 5) | sì | no | sì |
| `sottomenu_avanzamento.bin` | AS Roma, sottomenu di «Avanzamento» aperto (giorno di partita); un selettore ha testa `0xC3` | 137 | 67 | (0, 0), (0, 0) | no | — | no |
| `sottomenu_sistema.bin` | Frosinone, sottomenu di «Sistema» aperto | 137 | 67 | (0, 0), (0, 5) | no | — | no |
| `elenco_salva.bin` | Frosinone, elenco `Salva` (cursore sullo slot 2) | 55 | 28 | (0, 1) | no | — | — |
| `conferma_sovrascrivi.bin` | Frosinone, "Vuoi sovrascrivere questi dati?" | 79 | 31 | (1, 0), (0, 1) | no | — | no |
| `finestra_uscita.bin` | Frosinone, "Tornare al menu principale?" | 154 | 60 | (0, 5), (1, 0) | no | — | no |
| `risultati_giornata.bin` | AS Roma, risultati della giornata dopo `Salta l'incontro` | 160 | 37 | (0, 0) | no | — | — |
| `classifica.bin` | AS Roma, `Classifica` dopo `Salta l'incontro` | 192 | 53 | (0, 0) | no | — | — |
| `animazione_calendario.bin` | AS Roma, animazione del calendario dopo "avanti" | 59 | 51 | (0, 0) | no | — | — |
| `messaggi.bin` | Frosinone, schermata `Messaggi` (Ufficio allenatore) | 93 | 29 | (0, 0) | no | — | — |
| `menu_principale.bin` | menu `Campionato Master` dopo l'uscita | 564 | 787 | (0, 5), (0, 0) | no | — | no |
| `elenco_carica.bin` | elenco `Carica` | 55 | 27 | (0, 1) | no | — | — |
| `caricamento.bin` | schermata di caricamento dopo `ACCEDERE` | 20 | 15 | nessuno | no | — | — |
| `titolo.bin` | schermata del titolo `ACCEDERE`; il campo di controllo (base + `0x36F95F0`) vale 0, quindi tutto è sconosciuto. Le colonne c1 e c2 mostrano i valori grezzi del file (19 e 17), che la ricetta non usa | 19 | 17 | nessuno | — | — | — |

Nota: `menu_scheda2.bin`, `conferma_sovrascrivi.bin` e `messaggi.bin` vengono dalla prima e dalla seconda sessione, quando la ricerca accettava solo la testa `0xB3`; gli altri file vengono dalla quarta sessione, con la ricerca definitiva.
