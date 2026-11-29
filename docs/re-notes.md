# Note di decodifica — Master League, FL_2027.exe

Appunti delle prove del 25–26/11/2026 che non stanno nel progetto (`design.md`). Offset relativi alla base del blocco Master League, salvo dove indicato. Tutto letto sul gioco vero; "provato in scrittura" è detto esplicitamente.

## Strumenti (`tools\`)

Avviare con `python -I <script>` dalla cartella `tools`.

- `mlscan.py new|next|list|dump` — ricerca di valori nell'intero processo, filtro successivo, dump esadecimale. Sola lettura.
- `mlmap.py` — `find_block`, `rec`, `roster`, costanti. Nota: `RB` e `SIG` lì dentro sono vecchi (base fissa di una sessione, nome del primo giocatore); la versione corretta è quella del piano di fase 1 (`dualml/blockmap.py`).
- `mlpoke.py <addr_hex> <atteso> <nuovo>` — scrive un i32 solo se il valore attuale è quello atteso.
- `mlswap.py <dump> <backup>` — sostituisce l'intero blocco in memoria. Solo per prove.
- `mlsnap.py snap <nome> [--raw]`, `diff a1 a2 b1 b2` — confronto dell'intera memoria per pagine. Ogni `--raw` occupa circa 3,5 GB: cancellare dopo l'uso.

## Copie del blocco (`dumps\`)

| File | Stato |
|---|---|
| `roma_start.bin` | Roma, 1/8/2026, appena creata |
| `fros_start.bin` | Frosinone, 1/8/2026, appena creata (altra Master League) |
| `fros_after_md1.bin` | Frosinone, 29/8/2026, dopo la prima partita giocata |
| `offer_before.bin` | Roma, 1/8/2026, prima delle offerte |
| `offer_after.bin`, `offer_after2.bin`, `offer_after_save.bin` | dopo offerta a Calvani, dopo uscita dal menu, dopo salvataggio: identici a `offer_before.bin` |
| `adv_before.bin` | Roma, 1/8/2026, due offerte aperte (Calvani, Cittadini) |
| `adv_after.bin` | Roma, 4/8/2026, dopo un "avanti": risposte arrivate |

## ID utili

- Roma: id squadra 125, indice 35, token `0x001F4023`. Frosinone: id 4234, indice 25, token `0x04228019`.
- Giocatori: Dybala id 47179 pos. 1195; L. Pellegrini 108096 pos. 1193; Svilar 117373 pos. 1174; Mancini 106671 pos. 1182; Calvani 158764 pos. 830; Cittadini 151998 pos. 832.
- Giocatori del Frosinone: posizioni 826–856.

## Scheda giocatore (passo `0x17C`, da `0x40`)

Oltre ai campi nel progetto:
- `+0xC0…+0xFB`: coppie (u16 id squadra, u16 valore), probabile storico dei club; vuote = `ff ff 00 00`.
- `+0x120`: 8 byte che compaiono identici nella tabella contratti del club utente (`0x181C3BC` circa, passo `0x18`).
- `+0x134`/`+0x138`: club e data di arrivo.

## Tabelle "solo club utente"

Per ogni giocatore del club utente c'è una voce `(posizione u32, id u32, dati…)` in ciascuna di queste tabelle. Indirizzo della voce di Dybala nella Master League della Roma e passo tra voci:

| Offset voce Dybala | Passo | Contenuto visto |
|---|---|---|
| `0x1675508` | `0x2C` | zeri |
| `0x16C1554` | `0x170` | sequenza `43 14 14 43…` |
| `0x16E9E1C` | `0xC0` | curva crescente di valori (sviluppo?) |
| `0x16EECAC` | `0x34` | un valore piccolo (`0x37`) |
| `0x1736944` | `0x15FC` | struttura grande |
| `0x17B5C08` | `0x10` | `c0 00 00 00` |
| `0x181C3BC` | `0x18` | contratto: 8 byte + data |
| `0x1874E6C`, `0x1876448` | `0x6C` | zeri |

Più una tabella globale posizione→id a `0xAEDC74` circa (passo 8) che vale per tutti i giocatori.

Non ancora capito: come si aggiunge o si toglie una voce. Prova necessaria: confronto prima/dopo un acquisto e una cessione veri.

## Club utente

- 128 posizioni contengono il token del club utente in entrambe le Master League di prova (elenco ricavabile confrontando `roma_start.bin` e `fros_start.bin` con spostamento di 6 bit). Gruppi principali: calendario di lega (prima partita di ogni giornata), lista "le mie partite" da `0xED73DC` circa con passo `0x174C`, serie di eventi/obiettivi da `0x1642A3C` (token seguito da `ff ff ff ff 37 00 00 00`), contratto dell'allenatore a `0x17B59FC` (preceduto da due date).
- Provato in scrittura: cambiare 6 di queste posizioni (`0x1787AE4`, `0x1798AC0`, `0x17B579C`, `0x17B59FC`, `0x1874090`, `0x187566C`) ha spostato stemma e rosa mostrati; cambiarle tutte e 128 ha spostato in parte il calendario; notizie, trattative, classifica e obiettivi sono rimasti del club originale. Strada abbandonata.
- Fuori dal blocco: un i32 con l'id squadra del club utente, in una regione di circa `0x3B0000` byte, riconoscibile dal contesto `01 00 00 00 | 1a 0a 00 00 | <id> | 01 00 00 00 | 02 00 00 00`. Scriverlo da solo non cambia nulla; se non lo si aggiorna dopo una sostituzione del blocco, l'immagine nella schermata obiettivi resta del club precedente.

## Calendario

- Tabella da `0xD6ACA0`. Giornata = `0x208` byte: intestazione di 8 byte (`0a 00 00 xx | 12 00 00 00`, il secondo u16 è la competizione) + 16 caselle da `0x20` byte.
- Casella: token casa, token ospite, u16 numero partita, `ff ff`, u16 competizione, u16 (indice nella giornata × `0x40`), poi 4 × `ff ff f7 07` che NON cambiano dopo la partita: il risultato sta altrove.
- Competizione `0x12` = Serie A: 38 giornate × 10 partite, numeri partita da `0x17C`, +10 per giornata. La partita dell'utente è la prima di ogni giornata.
- Le altre leghe (per esempio `0x13`) sono identiche nelle due Master League di prova.
- Lista a `0xC15820`: i 20 club della lega dell'utente, utente per primo.
- Dopo una giornata giocata le zone che cambiano di più, fuori dall'array giocatori: `0xDBC2A0` (lung. `0x4110`), una ventina di blocchi tra `0xE9FF10` e `0x11E6140`, `0x16EE860`. Candidati per risultati, classifiche, statistiche.

## Trattative

- Offerte fatte: Calvani 4.396.600 / ingaggio 554.000 / 1 anno / rescissione 7.913.700; Cittadini 6.612.100 / 681.200 / 2 anni / 7.025.300.
- Né l'offerta confermata, né l'uscita dal menu, né il salvataggio nel gioco cambiano un solo byte del blocco.
- Le cifre compaiono solo in oggetti temporanei dell'heap (liste dell'interfaccia) e in celle da `0x80` byte con dati compressi a bit, in regioni che cambiano a ogni sessione. Lo stato stabile della trattativa non è stato trovato.
- Dopo un "avanti" compaiono nel blocco i messaggi di risposta: record da `0x50` byte attorno a `0x181EF60`. Campi visti: data a `+0x00`, tipo (`03`) a `+0x04`, token del club a `+0x14`, posizione e id giocatore a `+0x20`/`+0x24`, due importi ÷ 100 a `+0x38`/`+0x3C` (rilancio: cifra richiesta e differenza dall'offerta), codice a `+0x48`, tipo messaggio (`0x1b`) a `+0x4C`. Accettazione: importi a zero.

## File di salvataggio

- `%USERPROFILE%\Documents\SPGAME\Football Life\2027\save\ML0000000N`, circa 19,86 MB, cifrati con seme casuale: due salvataggi dello stesso stato differiscono in ogni byte. Slot 1 Roma, slot 2 Frosinone, slot 3 Roma con un'offerta aperta.
- Il blocco in memoria (25,69 MB) è più grande del file.

## Ambiente

- Il gioco non parte in sessione RDP ("Accesso in remoto non disponibile"): usare AnyDesk o lo schermo fisico.
- A ogni riavvio del gioco la base del blocco cambia (viste `0x7ff4e4f60000` e `0x7ff4e5580000`).
- Una seconda regione della stessa dimensione (`0x1880000`) contiene altro (dati tipo EDIT) e non supera il controllo della testa.
- Crash del gioco (`0xc0000005` in `FL_2027.exe`) visti il 27 e 28/11/2026, causa non accertata. Uno a gioco aperto, 6 secondi dopo un caricamento (27/11 18:52; lo standby per inattività è arrivato alle 18:57 e i tasti simulati non azzerano il timer di inattività di Windows). Nove all'avvio, 10-15 secondi dopo `Ignora`: sempre con `FL_2027.exe` avviato direttamente e `Ignora` premuto con un messaggio (`BM_CLICK`) mentre un'altra finestra era in primo piano; quattro volte allo stesso indirizzo (`0x118074f5`), anche a sessione sbloccata e senza programmi di lettura aperti. Due avvii riusciti su due con `FL 2027 start.exe` e clic vero su `Ignora`, anche con DualML e l'osservatore aperti. Un avvio diretto era riuscito il 27/11 con la finestra di avviso in primo piano. I file di salvataggio non ne hanno risentito.
- Con `FL 2027 start.exe` la finestra del gioco è più piccola che con l'avvio diretto.
- Il gioco si chiude in modo pulito con `WM_CLOSE` dal menu principale (circa 6 secondi).
- All'avvio il gioco mostra una finestra standard "Attenzione … (GPU:VRAM 2GB)" con `Interrompi / Riprova / Ignora`: si prosegue con `Ignora`.

## Prova sul gioco vero del passaggio guidato (27-28/11/2026)

Tutti i passi del Task 7 del piano 2a hanno dato l'esito atteso. Il suono non è stato verificato (prova fatta senza ascolto).

- Caricare uno slot non modifica il file (sha256 uguale prima e dopo).
- Salvare: il file `ML…` viene scritto una volta sola, circa 1 secondo dopo la conferma; `GRAPHICS000000` e `SYSTEM00000000` vengono riscritti 1,5 secondi dopo. Il gioco torna da solo al menu della Master League.
- DualML: salvataggio riconosciuto e copia automatica entro pochi secondi; `stato.json` e `snapshots\<mondo>.bin.z` (3,3 MB) creati al primo salvataggio riconosciuto; consigli coerenti (`Registra la slave…`, `Passaggio a AS Roma: salva nello slot 2.`, `Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).`, `Carica lo slot 1 (AS Roma).`, `Gioca con AS Roma.`).
- Un "avanti" (`Avanzamento` → `Avanti`) ha portato la data dal 01/08 al 04/08/2026; la data nel blocco cambia entro 1,5 secondi; nessun file viene scritto durante l'avanzamento (salvataggio automatico non attivo). Consiglio subito dopo: `Passaggio a Frosinone Calcio: salva nello slot 1.`; dopo il salvataggio: `Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).`; caricato lo slot 2: `Gioca con Frosinone Calcio.` Il testo `Attendo la copia…` non è comparso nel registro: la copia arriva prima.
- DualML chiuso e riaperto a metà passaggio: stesso consiglio.
- Slot sbagliato (Frosinone salvato nello slot 1): `ATTENZIONE: lo slot 1 contiene Frosinone Calcio, non AS Roma. Non salvare nello slot 1. Chiudi il gioco e recupera lo slot 1.` e pulsante `Recupera slot`. A gioco chiuso: conferma "Recuperare lo slot 1 (AS Roma) dalla copia n. 5? L'altro slot non viene toccato.", poi slot 1 con sha256 uguale alla copia n. 5, slot 2 invariato; il file recuperato si carica nel gioco (AS Roma al 04/08/2026).
- Due finestre DualML aperte insieme lavoravano sugli stessi file senza accorgersene: corretto con il blocco a istanza singola (`dualml/instance.py`).
- La dimensione del file `ML…` cambia tra un salvataggio e l'altro (19 860 207 → 19 860 876 byte).

## Automazione dei tasti (prova del 27-28/11/2026)

Strumento: `tools\keyprobe.py`.

- **Il gioco accetta tasti simulati**: `SendInput` con codici di scansione (frecce con il flag "esteso"), tasto tenuto 60 ms. Provato con frecce, Invio (= Conferma) ed Esc (= Indietro), con `Controller=ps5` nelle impostazioni. Non provati: `keybd_event`, controller scollegato.
- I tasti arrivano solo alla finestra in primo piano (titolo `SP Football Life 2027`). `SetForegroundWindow` da un processo che non possiede il primo piano viene rifiutato, anche con `AttachThreadInput`; funziona un clic vero sulla barra del titolo. Un processo che ha appena ricevuto un clic dall'utente (la finestra di DualML) può invece cedere il primo piano: verificato il 28/11 (vedi "Primo piano da DualML" sotto), riuscito 3 volte su 3.
- **Dopo aver ripreso il primo piano il gioco ignora i tasti per circa 2 secondi**: una sequenza partita subito ha perso i primi due tasti ed è finita in un altro menu. Attendere 2,5 secondi; tra un tasto e l'altro 0,9 secondi sono bastati. Questa sordità è stata vista dopo il clic vero sulla barra del titolo del gioco; dopo `SetForegroundWindow` chiamato da una finestra appena cliccata (28/11) non si è vista: tasti accettati da 0,05 s. `FOCUS_WAIT = 2,5` del piano 2b resta quindi valido per entrambi i casi.
- Percorsi (cursore di partenza tra parentesi):
  - Schermata iniziale `ACCEDERE`: Invio; poi "Dati modificati – Caricamento in corso…", circa 12 secondi.
  - Menu principale: 5 voci in colonna; la seconda è `Campionato Master`. Al primo ingresso il cursore è sulla prima voce; tornando dalla Master League è su `Campionato Master` (ricordato).
  - `Campionato Master` → Invio → `Continua / Nuovo / Carica` (cursore su `Continua`, fisso) → giù, giù, Invio → elenco `Carica`.
  - Elenchi `Carica` e `Salva`: **il cursore parte dall'ultimo slot usato** nella sessione (caricato o salvato), dal primo dopo un riavvio del gioco. In cima all'elenco "su" non fa il giro: resta sullo slot 1. Quindi: "su" tante volte quanti sono gli slot (20), poi "giù" (slot − 1) volte. Invio su `Carica` carica subito, senza conferma.
  - Menu della Master League: schede in riga `Avanzamento, Gestione squadra, Info sulla mia squadra, Ufficio allenatore, Database, Sistema`; dopo un caricamento il cursore è su `Avanzamento`. `Sistema` (5 volte destra) → Invio → `Salva` (prima voce; sotto c'è `Salvataggio automatico`) → Invio → elenco `Salva` → slot → Invio → "Vuoi sovrascrivere questi dati?" con cursore su `No` → destra, Invio. Dopo il salvataggio il cursore resta su `Sistema`.
  - Uscita: Esc dal menu della Master League → "Tornare al menu principale? I dati non salvati andranno persi." con cursore su `No` → destra, Invio.
- Segnali in memoria: dopo la conferma di uscita il blocco torna "nessuna Master League caricata" in circa 1 secondo; dopo Invio sullo slot il blocco è leggibile e coerente con il nuovo club in 2,5-3 secondi (misura del 27/11 sul blocco, con lo strumento di prova; il 28/11 lo stato `Master League caricata` di `dualml.monitor`, con ruolo e club giusti, è arrivato 1,7-1,9 s dopo l'Invio: vedi "Stati di DualML" sotto), mentre la schermata di caricamento dura circa 8 secondi. Il blocco da solo non dice quindi quando il menu è pronto a ricevere tasti.
- Imprevisti visti: una sequenza cieca finita in `Ufficio allenatore → Messaggi` (un Esc riporta al menu); l'animazione delle notizie nel menu non ha bloccato i tasti.
- Non fatto: messaggi a comparsa dopo un "avanti" nel giorno della partita e dopo una partita; più prove della schermata `Continua / Nuovo / Carica` subito dopo l'Invio su `Campionato Master` (un "giù" perso porterebbe in `Nuovo`); `keybd_event`; controller scollegato; puntatore stabile verso l'indice della scheda.

### Prova per il piano 2b (28/11/2026, Task 1)

Gioco avviato con `FL 2027 start.exe`, slot 3 come slot di prova, slot 1 e 2 solo caricati. Tasti con `SendInput`, tasto tenuto 60 ms.

- **Riga delle schede**: 6 schede, fa il giro in entrambi i sensi. "Destra" 6 volte da `Avanzamento` torna su `Avanzamento`; "sinistra" 6 volte da `Sistema` torna su `Sistema`. Nessun numero fisso di "destra" porta a `Sistema` da una scheda qualunque: 5 volte funziona solo partendo da `Avanzamento` (dove il cursore sta dopo un caricamento e dopo un "avanti"). Con il cursore su un'altra scheda, 5 "destra" finiscono sulla scheda sbagliata e il resto della sequenza (Invio, Invio, "su", "giù", Invio, destra, Invio) gira alla cieca in un altro menu.
- **Elenco degli slot**: 20 slot (`Carica` e `Salva`). "Giù" sullo slot 20 non fa il giro (resta sul 20); "su" sullo slot 1 non fa il giro (20 "su" dallo slot 19 finiscono sullo slot 1). Dallo slot 20 servono 19 "su". Spostare il cursore senza caricare né salvare non cambia lo slot di partenza della volta dopo. Nel `Salva` gli slot vuoti dicono `Crea da zero`, nel `Carica` `Nessun dato salvato.`
- **Esc**: dal sottomenu di `Sistema` (5 voci: `Salva`, `Salvataggio automatico`, `Salva dati squadra`, `Importa un giocatore myClub`, `Impostazioni generali`) 1 Esc torna alla riga; dall'elenco `Salva` 1 Esc torna direttamente alla riga; dalla finestra "Vuoi sovrascrivere questi dati?" 1 Esc torna all'elenco, 2 alla riga. Un Esc in più sulla riga apre "Tornare al menu principale?". In quella finestra, con il cursore su `No`, sia Invio sia Esc la chiudono e si resta sulla riga. Uscita con `esc, right, enter` a 0,9 s dalla riga riuscita 3 volte su 3. Il gioco si chiude con `WM_CLOSE` dal menu principale in circa 5 s.
- **Pause tra i tasti**: percorso di salvataggio completo (1 "destra" per tornare su `Avanzamento`, 5 "destra", Invio, Invio, 20 "su", 2 "giù", controllo a schermo del cursore sullo slot 3, poi Invio, destra, Invio) riuscito 5 volte su 5 con pausa 0,5 s e 5 su 5 con 0,3 s (tra l'inizio di un tasto e il successivo 0,57 s e 0,37 s). Ogni volta: file `ML00000002` scritto 1,2-1,7 s dopo l'inizio dei tre tasti di conferma, `GRAPHICS000000` e `SYSTEM00000000` 1,4-1,6 s dopo il file `ML…`; ritorno da solo alla riga con il cursore su `Sistema`; sha256 degli slot 1 e 2 invariati; sha256 dello slot 3 diverso a ogni salvataggio, dimensione invariata (19 860 207 byte).
- **Tasti persi dopo un cambio di schermata**: il gioco ignora i tasti per un momento dopo che si apre o si chiude un elenco. Apertura dell'elenco `Salva` (Invio su `Salva`): tasto perso a +0,3, +0,36, +0,56, +0,6, +0,72, +0,85 e +0,9 s, accettato a +0,95, +0,96, +1,05, +1,08, +1,12 e +1,2 s. Apertura dell'elenco `Carica`: perso a +0,6, accettato a +0,9 s. Esc dall'elenco `Salva` alla riga: perso a +0,3, +0,36, +0,56 e +0,6, accettato a +0,9 s. Nessuna perdita vista dopo: Invio su `Campionato Master` ("giù" accettato a +0,3 s in 1 prova e a +0,9 s in 1; poche prove: un "giù" perso lì farebbe entrare in `Nuovo` invece di `Carica`), apertura del sottomenu di `Sistema` e della finestra di conferma (+0,37 s), apertura della finestra di uscita (+0,9 s). Nei salvataggi a 0,5 e 0,3 s i primi 1-2 "su" dopo l'apertura dell'elenco andavano persi (prova a parte: 3 "giù" subito dopo l'apertura, ne arrivano 2 con 0,5 s e 1 con 0,3 s, 3 con 0,9 s); non si vedeva perché il cursore partiva dallo slot 3 e i "su" erano 20. Pausa scelta: 0,9 s. Osservato in 8 aperture di elenco (7 `Salva`, 1 `Carica`): nessun tasto perso da +0,95 s in poi; a +0,9 s esatti perso 1 volta su 1 (`Salva`) e accettato 1 volta su 1 (`Carica`); con pausa uniforme 0,9 s (+0,96 s) nessun tasto perso in 1 prova. A 0,9 s si è quindi visto perdere al massimo il primo tasto dopo l'apertura di un elenco, che nei percorsi è sempre un "su": `UP_PRESSES = 22` (20 slot + 2 di margine) copre un "su" perso da qualunque slot di partenza 1-20.
- **Primo piano da DualML**: programmino tkinter (scratchpad) con un pulsante; al clic (clic vero) chiama `SetForegroundWindow` sulla finestra del gioco. Riuscito 3 volte su 3: valore di ritorno 1, gioco in primo piano entro 50 ms. Il gioco accetta i tasti subito: 15 tasti su 15 con il primo a 0,3 s e a 0,05 s, anche dopo 30 s con il gioco in secondo piano. La sordità di circa 2 s vista finora (dopo il clic sulla barra del titolo) non si è ripresentata.
- **Dopo "avanti"** (slot 3, AS Roma, non salvato): 1° 01→04/08 (animazione `Avanzamento` / `Giorno delle trattative`), 2° 04→05/08 (stessa animazione), 3° 05→19/08 (animazione `Prossima partita` Slavia Prague - AS Roma, Champions League preliminari). Ogni volta: animazione del calendario, breve schermata di caricamento, ritorno da solo alla riga con il cursore su `Avanzamento` entro 8-11 s dall'Invio; nessuna finestra da chiudere. La data nel blocco cambia 1,2-2,4 s dopo l'Invio (al 3° a passi di 2 giorni ogni 0,18 s). La giornata della partita (19/08) e la partita non sono state provate.
- **Segnale in memoria** (circa 8 minuti): un intero a 4 byte con l'indice della scheda (0 = `Avanzamento` … 5 = `Sistema`), trovato con `mlscan.py new|next` (copia in scratchpad) a `0x4F3FF5D8` e `0x4F219F94`, nell'heap e non nel blocco. Con il sottomenu di `Sistema` aperto resta 5; nell'elenco `Salva` il primo diventa l'indice dello slot (2 = slot 3), il secondo viene sovrascritto; nel menu principale entrambi contengono altro. Dopo un nuovo caricamento l'indice sta a indirizzi diversi (`0x4F172D88`, `0x534B50E4`). Nessun valore per "sottomenu aperto". Indirizzo non stabile, puntatore non cercato: il prodotto usa la regola "premi «Esegui passaggio» solo dal menu della Master League, con il cursore su «Avanzamento» e senza sottomenu aperti" (testo fisso sotto i pulsanti, piano 2b, Task 4). DualML non può verificarla: con il cursore altrove la sequenza gira alla cieca in un altro menu (vedi "Riga delle schede") e il motore si ferma solo quando il salvataggio non arriva entro `SAVE_TIMEOUT` (regola 5 del Task 3).
- **Stati di DualML durante uscite e caricamenti** (`dualml.monitor`, circa 5,6 letture al secondo, lettura più lenta 0,17 s): 3 uscite al menu principale e 3 caricamenti (slot 3, 1, 2). Lo stato passa sempre direttamente da `Master League caricata` a `nessuna Master League caricata` (0,6-0,8 s dopo l'Invio su `Sì`) e da `nessuna Master League caricata` a `Master League caricata` (1,7-1,9 s dopo l'Invio sullo slot), mai per `elenco dei processi non leggibile`, `struttura non riconosciuta` o altri stati. Nei 10 salvataggi e nei 3 "avanti" lo stato è rimasto `Master League caricata` (cambiava solo la data). La riga delle schede compare 5-6 s dopo l'Invio sullo slot. Conseguenza: la regola 9 del Task 3 (stati `NO_LIST`/`BAD_LAYOUT` → fermo) non ha bisogno di un periodo di tolleranza; la conclusione si basa su 6 passaggi (3 uscite, 3 caricamenti).

## Prova sul gioco vero del passaggio automatico (29/11/2026)

Due prove. La prima (00:14-00:41) usava il codice **prima della correzione** (`09edce1`) e ha trovato D1 e D2. La seconda (00:50-01:38) usava il codice **dopo la correzione** (`fc51111`: `POST_SAVE_WAIT = 6,0`, `POST_EXIT_WAIT = 4,0`) e ha completato 13 passaggi su 13. Tutto ciò che sta sotto "Prima prova" descrive il codice di prima; lo stato attuale è in "Seconda prova".

### Prima prova: codice prima della correzione (`09edce1`)

Piano 2b, Task 5, codice a `09edce1`, 00:14-00:41. Gioco avviato con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash); DualML avviato una volta; `Esegui passaggio`, `Ferma` e `Copia ora` premuti con clic veri. Misure (scratchpad, sola lettura): stati di `dualml.monitor` e file della cartella dei salvataggi (circa 6 letture/s); ogni tasto con ora e finestra in primo piano (hook di tastiera); pulsanti `Esegui passaggio`/`Ferma` letti a schermo ogni 0,1 s (inizio e fine di ogni esecuzione); registro di DualML letto a schermo per intero alla fine. I tempi sotto partono da quando `Ferma` diventa attivo (= clic su `Esegui passaggio`). Prima della prima esecuzione: `Copia ora` → "Niente di nuovo da copiare." (ultima copia n. 7); sha256 `ML00000000` 1f7d25c0…, `ML00000001` 0a0713e0…, `ML00000002` 4e1ed775….

**Esito (codice prima della correzione): nessun passaggio automatico è arrivato in fondo.** Due difetti di tempo, visti in ogni esecuzione che li attraversa (D1 e D2 sotto). Fermi, `Ferma` e controllo del primo piano funzionano. Tutti i 309 tasti inviati da DualML sono arrivati alla finestra del gioco, nessuno ad altre finestre.

| # | Partenza | Consiglio alla partenza | Fine (registro) | Durata |
|---|---|---|---|---|
| 0 | Roma (slot 1, 04/08) caricata a mano | `Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).` | `Passaggio automatico fermato: il caricamento non è arrivato. Controlla il gioco e continua a mano.` (D2) | 77,0 s |
| 3a | Frosinone 04/08, dopo un "avanti" | `Passaggio a AS Roma: salva nello slot 2.` | `Passaggio automatico fermato: il gioco non è in primo piano.` | 30,2 s |
| 3b | come 3a | come 3a | come 3a | 6,0 s |
| 5 | come 3a | come 3a | `Passaggio automatico fermato: premuto «Ferma».` | 13,5 s |
| 4 | come 3a, sottomenu `Sistema` aperto | come 3a | `Passaggio automatico fermato: il salvataggio non è arrivato. Controlla il gioco e continua a mano.` | 63,5 s |
| 1 | come 3a | come 3a | `Passaggio automatico fermato: il gioco non è tornato al menu principale. Controlla il gioco e continua a mano.` (D1) | 52,0 s |
| 2 | Frosinone 04/08 salvato nello slot 2 | `Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).` | come 0 (D2) | 76,0 s |
| 3 | Roma 18/08, dopo un "avanti" | `Passaggio a Frosinone Calcio: salva nello slot 1.` | come 1 (D1) | 51,3 s |

Fasi misurate:
- Attesa del primo piano: primo tasto 2,4-2,6 s dopo il clic (7 esecuzioni). Pausa tra due tasti 0,93-0,99 s.
- Salvataggio (32 tasti per lo slot 1, 33 per lo slot 2): 29,8 e 30,8 s dal primo tasto all'Invio di conferma. File `ML…` scritto 0,34-0,37 s dopo l'Invio di conferma (una volta visto prima un `ML00000001.tmp`, 0,18 s prima), `GRAPHICS000000`/`SYSTEM00000000` 1,4-1,6 s dopo il file (5 salvataggi).
- Copia automatica (n. 8 e n. 11): cartella completa 1,0-1,3 s dopo il file `ML…` e 0,18 s prima dell'Esc di uscita, quindi sempre prima dei tasti di uscita. `Attendo la copia…` non è mai comparso nel registro; ordine delle righe: `Copia automatica n. 8`, `Salvataggio rilevato: Frosinone Calcio al 04/08/2026 nello slot 2.`, `Consiglio: Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).`
- Uscita dalla riga (esecuzioni 0 e 2): `nessuna Master League caricata` 0,72 s dopo l'Invio su `Sì`; primo tasto di caricamento 1,63 e 1,53 s dopo quell'Invio. Tasti di caricamento: 28 e 27 in 25,7 e 24,7 s.
- Tempi limite: caricamento 45,2 s dopo l'ultimo tasto, uscita 15,2-15,3 s, salvataggio 30,25 s, primo piano 30,2 s dal clic.
- Durata di un passaggio completo non misurabile. Somma delle fasi misurate: 2,5 + 30 + 1,5 (copia) + 2 (uscita) + 1 + 25 (caricamento) + 2 + 10 (attesa finale) ≈ 74 s, prima di aggiungere le attese che mancano (D1, D2). Il "circa 1 minuto" non è confermato.

Difetti (D1 e D2 corretti in `948919c`, verificati nella seconda prova; D3 resta come regola d'uso nel README):
- **D1, uscita subito dopo il salvataggio.** Il consiglio `carica lo slot …` arriva appena finita la copia, 1,4-1,7 s dopo l'Invio di conferma, e i tasti di uscita partono subito: Esc a +1,63/+1,89 s, destra a +2,55/+2,82 s, Invio a +3,49/+3,77 s dall'Invio di conferma. Il gioco sta ancora chiudendo il salvataggio: Esc e destra vanno persi, l'Invio arriva sulla riga (cursore su `Sistema`) e apre il sottomenu di `Sistema` (cursore su `Salva`); poi `EXIT_TIMEOUT`. Visto 2 volte su 2 (esecuzioni 1 e 3). Prova a mano (salvataggio dello slot 2 con lo stesso contenuto, poi un "destra"): perso a +2,9 s, accettato a +4,0 s dall'Invio di conferma. Il gioco accetta quindi tasti sulla riga da circa 3-3,5 s dopo l'Invio di conferma, 1,2-1,7 s dopo la scrittura di `GRAPHICS000000`/`SYSTEM00000000` (+1,76/+1,81 s).
- **D2, caricamento subito dopo l'uscita.** Il menu principale ignora i tasti per circa 1,6-1,9 s dopo l'Invio su `Sì`: "giù" perso a +1,6 s (2 prove su 2), accettato a +1,9, +2,2 e +3,0 s (1 prova ciascuno). Il motore manda il primo Invio al primo giro dopo `nessuna Master League caricata` (+0,7 s più fino a 1 s di lettura periodica): a +1,63 e +1,53 s è andato perso. I due "giù" portano allora il cursore da `Campionato Master` alla quarta voce `Controlli audio`, l'Invio la apre e i tasti restanti finiscono in `Lingua telecronaca` (esecuzione 0) o in `Musica menu` (esecuzione 2); poi `LOAD_TIMEOUT`. Uscendo da `Musica menu` con Esc il gioco ha riscritto `GRAPHICS000000` e `SYSTEM00000000`; nessuna opzione cambiata a vista. Visto 2 volte su 2. Con un tasto in più perso il cursore finirebbe su `Diventa un Mito`.
- **D3, tasti alla cieca con il sottomenu di `Sistema` aperto (passo 4).** Ricostruzione (passi intermedi rifatti a mano, salvo la conferma finale): i 5 "destra" non fanno nulla nel sottomenu; Invio su `Salva` apre l'elenco con il cursore sullo slot 2 (ultimo usato); il secondo Invio è accettato e apre "Vuoi sovrascrivere questi dati?" con il cursore su `No`; i 22 "su" e il "giù" non fanno nulla nella finestra; Invio su `No` torna all'elenco; **"destra" nell'elenco `Salva` salta di 3 slot** (2 → 5, verificato a mano); Invio sullo slot 5 vuoto (`Crea da zero`) salva subito, senza conferma. Creato `ML00000004` (Frosinone Calcio 04/08/2026, 19 860 991 byte), poi `GRAPHICS000000`/`SYSTEM00000000`. Il gioco torna sulla riga con il cursore su `Sistema`. DualML non segue lo slot 5: consiglio invariato, fermo per `SAVE_TIMEOUT`. Slot 1 e 2 invariati. Uno slot già pieno avrebbe chiesto conferma con il cursore su `No`. Il file dello slot 5 è rimasto (si cancella solo dal gioco).

Passi del Task 5 (codice prima della correzione; i passi 1, 2 e 6 sono stati rifatti nella seconda prova, i passi 3, 4 e 5 no):
- **Passo 1** (esecuzione 3, Roma 04/08 → "avanti" → 18/08): salvataggio nello slot 1 riuscito, copia n. 11 prima dell'uscita, poi D1. **Non riuscito.**
- **Passo 2**: nell'altro senso (esecuzione 1, Frosinone 01/08 → 04/08) stesso esito (D1); le due esecuzioni partite dal consiglio di caricamento (0 e 2) si fermano per D2. Dieci passaggi alternati: 0 fatti. Non tentati, perché D1 e D2 fermano ogni esecuzione nello stesso punto. **Non riuscito.**
- **Passo 3** (Blocco note aperto su un file vuoto): 3a, clic sul Blocco note 0,7 s dopo `Esegui passaggio`: nessun tasto, fermo dopo 30,2 s. 3b, clic sul Blocco note dopo 4 "destra": fermo al giro successivo, nessun altro tasto; il gioco resta con il cursore su `Database` (riportato a mano su `Avanzamento`). Blocco note: "0 caratteri", documento non modificato, chiuso senza salvare. **Riuscito.**
- **Passo 4**: `Copia ora` → "Niente di nuovo da copiare." (copia n. 7); fermo per `SAVE_TIMEOUT`, ma i tasti alla cieca hanno salvato nello slot 5 vuoto (D3). **Non riuscito** (nessun danno agli slot 1 e 2).
- **Passo 5**: `Ferma` dopo 12 tasti (5 destra, 2 Invio, 5 su); ultimo tasto 0,1 s prima del clic su `Ferma`, nessun tasto dopo. Consiglio invariato: `Passaggio a AS Roma: salva nello slot 2.` Il gioco resta nell'elenco `Salva` con il cursore sullo slot 1 (lo slot di Roma), e il consiglio non dice dove sta il cursore. **Riuscito** (nessun tasto dopo `Ferma`), con questa riserva.
- **Passo 6**: slot 1 `82449a7f…` e slot 2 `c244f6fa…` uguali a `last_good` di `stato.json` e alla copia n. 11; nessuna riga `ATTENZIONE` né `WRONG_SLOT` nel registro (letto per intero). **Riuscito.**
- Altro: un "avanti" su Roma (slot 1) è andato dal 04/08 al 18/08 (non al 05/08 come sullo slot 3 il 28/11); prossima partita di Roma il 19/08, di Frosinone il 22/08. Copie automatiche n. 9 e 10 dalle due prove a mano di D1 (slot 2 risalvato con lo stesso stato); la copia n. 1 è uscita dall'elenco (DualML ne tiene 10). Suite: `Ran 560 tests … OK` (nessun codice cambiato).
- Stato alla fine della prima prova: slot 1 AS Roma 18/08/2026, slot 2 Frosinone Calcio 04/08/2026 (il mondo da giocare è Frosinone), slot 3 invariato (`4e1ed775…`), slot 5 nuovo (D3). Gioco chiuso con `WM_CLOSE` dal menu principale; DualML, Blocco note e programmi di misura chiusi.

### Seconda prova: codice dopo la correzione (`fc51111`)

Codice a `fc51111`, 00:50-01:38. Stesso avvio (`FL 2027 start.exe`, clic vero su `Ignora`, nessun crash) e stesse misure della prima prova. Passi 3, 4 e 5 non rifatti. Lo slot 5 (`ML00000004`) è rimasto com'era.

**Esito: 13 passaggi automatici su 13 completati, nessun fermo.** 12 partiti dal consiglio di salvataggio, alternati (6 da Frosinone, 6 da Roma), ciascuno dopo uno o più "avanti" sul mondo caricato. 1 partito dal consiglio di caricamento (Roma caricata a mano). Ogni esecuzione: registro `Passaggio automatico avviato.` → `Copia automatica n. N` → `Salvataggio rilevato: …` → `Consiglio: Passaggio: torna al menu principale e carica lo slot …` → `Consiglio: Carica lo slot …` → `Consiglio: Gioca con …` → `Passaggio automatico completato.`. Il mondo atteso è sempre stato caricato e il gioco era sulla riga delle schede con il cursore su `Avanzamento`.

| # | Partenza (data) | Arrivo | Durata | Invio di conferma → Esc | Invio su `Sì` → primo tasto di caricamento |
|---|---|---|---|---|---|
| 1 | Frosinone (21/08) | Roma | 82,50 s | 6,08 s | 4,07 s |
| 2 | Roma (22/08) | Frosinone | 82,83 s | 6,00 s | 4,05 s |
| 3 | Frosinone (22/08) | Roma | 83,00 s | 6,05 s | 4,09 s |
| 4 | Roma (26/08) | Frosinone | 82,66 s | 6,04 s | 4,08 s |
| 5 | Frosinone (27/08) | Roma | 82,33 s | 6,03 s | 4,01 s |
| 6 | Roma (29/08) | Frosinone | 82,85 s | 6,02 s | 4,05 s |
| 7 | Frosinone (29/08) | Roma | 83,16 s | 6,09 s | 4,04 s |
| 8 | Roma (31/08) | Frosinone | 82,50 s | 6,07 s | 4,03 s |
| 9 | Frosinone (31/08) | Roma | 82,51 s | 6,11 s | 4,00 s |
| 10 | Roma (09/09) | Frosinone | 83,01 s | 6,04 s | 4,06 s |
| 11 | Frosinone (19/09) | Roma | 82,66 s | 6,01 s | 4,02 s |
| 12 | Roma (22/09) | Frosinone | 83,16 s | 6,01 s | 4,05 s |
| C | Roma (22/09), caricata a mano, consiglio `Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).` | Frosinone | 47,50 s | — | 4,07 s |

Fasi misurate:
- Tasti: 63 in ogni passaggio da salvataggio (32 o 33 di salvataggio, 3 di uscita, 28 o 27 di caricamento). 31 nel passaggio da caricamento. Tutti con il gioco in primo piano.
- Primo tasto 2,42-2,61 s dopo il clic. Pausa tra due tasti 0,92-1,01 s, salvo le due nuove attese.
- Primo tasto di uscita 6,00-6,11 s dopo l'Invio di conferma del salvataggio. Esc, destra e Invio sono sempre stati accettati: lo stato `nessuna Master League caricata` è arrivato 0,5-0,8 s dopo l'Invio su `Sì`.
- Primo tasto di caricamento 4,00-4,09 s dopo l'Invio su `Sì`, sempre accettato: il mondo atteso è caricato 1,6-1,8 s dopo l'ultimo tasto.
- `Passaggio automatico completato.` 10,3-10,8 s dopo il caricamento (`SETTLE` 10 s più la lettura periodica).
- Durata di un passaggio da salvataggio, dal clic alla riga finale: 82,33-83,16 s. Composizione: 2,5 (primo piano) + 30-31 (salvataggio) + 6 (attesa) + 2 (uscita) + 4 (attesa) + 25-26 (caricamento) + 12 (caricamento e `SETTLE`). Il "circa 1 minuto" non vale: un passaggio dura circa 1 minuto e 23 secondi.
- Copia automatica (n. 12-23) sempre prima dell'Esc. `Attendo la copia…` non è mai comparso.
- Guardie: nessun fermo per `lo stato del gioco è cambiato` né per `Passaggio automatico fermato: <consiglio>` durante le due nuove attese.
- Stati brevi visti dall'osservatore e innocui: `Master League caricata` con rosa vuota per 0,2-0,3 s prima di `nessuna Master League caricata` (passaggi 2 e 10), e dopo il caricamento prima della rosa piena (passaggi 4, 12 e C).
- Nessun tasto perso visto. Il numero di tasti è esatto e lo slot giusto è stato salvato e caricato ogni volta. I "su" in eccesso non rivelano un "su" perso.

Messaggi dopo "avanti" (seconda prova; prima non provati):
- **Giorno di partita**: Invio su `Avanzamento` apre un sottomenu di 4 voci: `Prossima partita`, `Procedi alla partita in Modalità allenatore`, `Impostazioni partecipanti`, `Salta l'incontro`. Percorso seguito: "giù" ×3, Invio. Compare la finestra "Seleziona "Salta l'incontro" quando non vuoi giocare un incontro. Il risultato verrà simulato. Vuoi continuare?" con il cursore su `Indietro`; poi destra, Invio. Seguono nessuna, una o due schermate di risultati, ciascuna chiusa con Invio: risultati del turno (`Preliminari`, `Giornata 1`) o `Classifica` (Serie A, Champions League). Dopo l'ultima, la data avanza alla data successiva, si vede l'animazione del calendario e il gioco torna sulla riga con il cursore su `Avanzamento`. Fatto 9 volte (Roma 19/08, 22/08, 26/08, 29/08, 09/09, 15/09, 19/09; Frosinone 22/08, 29/08), sempre riuscito.
- **Prima giornata di campionato** (il "avanti" che porta al 22/08, su entrambi i mondi): conferenza stampa con la domanda "Come si sente alla prospettiva della prima partita?" e 3 risposte; Invio sulla prima. Poi il gioco torna da solo alla riga.
- **Ultimo giorno di mercato (31/08)**: il sottomenu di `Avanzamento` ha 2 voci, `Salta 1 ora` e `Avanti`. Invio su `Salta 1 ora` (fatto per errore una volta) mostra "Ultimo giorno finestra mercato 10:59:51 / La finestra mercato si chiuderà tra 11 ora/e"; si chiude con Invio. "giù" e Invio su `Avanti` aprono "Avanzerai alla prossima giornata. Il periodo di trasferimento terminerà. Vuoi continuare?" con `No`/`Sì`; poi destra, Invio. Segue un video della Champions League di circa 30 s, e il gioco torna da solo alla riga.
- Altre scene animate (trattative, giocatori) finite da sole entro circa 25 s. Durante le scene e le attese DualML mostrava già il nuovo consiglio, ma il gioco non era ancora sulla riga: premere `Esegui passaggio` solo quando la riga delle schede è visibile.

Passi del Task 5 (codice dopo la correzione):
- **Passo 1** (passaggio 2, Roma 22/08 → Frosinone): **riuscito**, 82,83 s.
- **Passo 2**: nell'altro senso (passaggio 1, Frosinone 21/08 → Roma), **riuscito**, 82,50 s. Serie: passaggi 3-12 (10 alternati da salvataggio) tutti riusciti, zero errori. In totale 12/12 da salvataggio e 1/1 da caricamento. **Riuscito.**
- **Passo 6**: slot 1 `b44cece6…` (AS Roma 22/09/2026) e slot 2 `e5123ae9…` (Frosinone Calcio 19/09/2026) uguali a `last_good` di `stato.json` e alla copia n. 23. Nessuna riga `ATTENZIONE` né consiglio di slot sbagliato nel registro di questa sessione, letto per intero (00:50-01:37). **Riuscito.**
- **Passo 4**: non rifatto. D3 accettato come regola d'uso (README), più il rilevatore di salvataggi fuori coppia aggiunto dopo la prova.
- **Passo 5**: non rifatto.
- Stato finale: slot 1 AS Roma 22/09/2026, slot 2 Frosinone Calcio 19/09/2026 (il mondo da giocare è Frosinone). Slot 3 invariato (`4e1ed775…`). Slot 5 invariato (`68e38075…`). Copie 000014-000023 (DualML ne tiene 10). Gioco chiuso con `WM_CLOSE` dal menu principale; DualML e programmi di misura chiusi.
- Rettifica a "Stati di DualML durante uscite e caricamenti" (prova del 28/11): lì si legge che lo stato passa "sempre direttamente" da `Master League caricata` a `nessuna Master League caricata` e ritorno. In questa seconda prova si sono visti anche gli stati brevi di 0,2-0,3 s annotati sopra (`Master League caricata` con rosa vuota prima dell'uscita e dopo il caricamento). Sono stati innocui: nessun fermo.

### Dopo la prova: revisione finale (29/11/2026)

Le modifiche della revisione finale sono state fatte **dopo** i 13 passaggi sul gioco vero: guardia della data nel motore (data del mondo diversa o assente prima dell'uscita → fermo), `LOAD` per un ruolo diverso dal mondo atteso in `WAIT_MENU` e `LOADING` → fermo, attesa di 15 s (`QUIET_TIME`) prima che `Esegui passaggio` si attivi, rilevatore di salvataggi fuori coppia, riga di avvio diversa per la partenza dal consiglio di caricamento, controllo del primo piano anche nei giri saltati. Tasti, ordine e pause di un passaggio regolare non cambiano. Viste poi sul gioco vero (conferma sotto, codice `d3e2c31`): l'attesa di 15 s (dopo "avanti", dopo un caricamento a mano, dopo `Ferma`), le due righe di avvio, la ripartenza dopo un fermo, e nessun falso allarme della guardia della data, del rilevatore fuori coppia e del controllo del primo piano in 4 passaggi regolari. Non esercitati sul gioco (nessun caso che li faccia scattare): il fermo per data cambiata, il fermo per `LOAD` di un altro ruolo, il fermo per salvataggio fuori coppia, il fermo per primo piano perso in un giro saltato. Suite alla fine della revisione: `Ran 616 tests in 25.248s`, `OK`, nessun avviso.

### Conferma dopo la revisione finale (codice `d3e2c31`)

29/11/2026, 02:10-02:28. Stesso avvio (`FL 2027 start.exe`, clic vero su `Ignora`, nessun crash; DualML avviato una volta; pulsanti premuti con clic veri) e stesse misure della seconda prova, più due: la scritta `Attendo che il gioco sia fermo…` letta a schermo ogni 0,1 s, e la riga delle schede del gioco letta a schermo ogni 0,2 s (confronto con un'immagine di riferimento per club) e controllata con schermate ogni 1,5 s. Prima della prima esecuzione: `Copia ora` → "Niente di nuovo da copiare." (ultima copia n. 23); sha256 `ML00000000` b44cece6…, `ML00000001` e5123ae9…, `ML00000002` 4e1ed775… (28/11 23:12:46), `ML00000004` 68e38075… (29/11 00:28:37).

**Esito: 4 passaggi su 4 completati (3 da salvataggio, 1 da caricamento), più un'esecuzione fermata con `Ferma` e poi ripresa. Nessun fermo delle nuove guardie.** Tasti, ordine e attese uguali alla seconda prova.

| # | Partenza | Riga di avvio | Arrivo | Durata | Invio di conferma → Esc | Invio su `Sì` → primo tasto di caricamento |
|---|---|---|---|---|---|---|
| 1 | Frosinone 22/09 (dopo "avanti" con `Salta l'incontro`) | `Passaggio automatico avviato.` | Roma | 82,48 s | 6,00 s | 4,00 s |
| 2 | Roma 23/09 (dopo "avanti") | `Passaggio automatico avviato.` | Frosinone | 82,75 s | 6,07 s | 4,10 s |
| 3 | Roma 23/09 caricata a mano, consiglio `Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).` | `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.` | Frosinone | 46,98 s | — | 4,10 s |
| F | Frosinone 23/09 (dopo "avanti") | `Passaggio automatico avviato.` | — | 7,0 s | — | — |
| 4 | come F, ripartito dopo `Ferma` | `Passaggio automatico avviato.` | Roma | 82,36 s | 6,01 s | 4,01 s |

- Tasti: 63 nei passaggi da salvataggio, 31 in quello da caricamento, tutti con il gioco in primo piano. Primo tasto 2,35-2,58 s dopo il clic. Pausa tra due tasti 0,92-1,00 s. Ogni passaggio: copia automatica (n. 24, 25, 26) prima dell'Esc, mondo giusto caricato, gioco sulla riga con il cursore su `Avanzamento`.
- F: 5 "destra" inviati, poi `Ferma` (ultimo tasto prima del clic, nessuno dopo). Registro: `Passaggio automatico fermato: premuto «Ferma». Controlla il gioco e continua a mano.` Il gioco è rimasto sulla riga con il cursore su `Sistema`, nessun sottomenu: un "destra" a mano (la riga fa il giro) lo ha riportato su `Avanzamento`, poi il passaggio 4.
- Registro letto per intero (02:12-02:26): nessuna riga `ATTENZIONE`, nessun fermo diverso da `Ferma`.

Attesa di 15 s (`QUIET_TIME`):
- **Dopo "avanti"**, tre volte. `Esegui passaggio` resta disattivato e la scritta `Attendo che il gioco sia fermo…` è visibile da quando DualML vede la nuova data (0,6-0,7 s dopo il cambio nel blocco) per 15,2-15,3 s; poi il pulsante si attiva e la scritta sparisce.
  - Frosinone 19→22/09 (giorno di partita, `Salta l'incontro`, `Classifica`): scritta dalle 02:15:11,75; riga delle schede di nuovo visibile alle 02:15:16,4; pulsante attivo alle 02:15:26,96, **10,6 s dopo** la riga.
  - Roma 22→23/09 (`Avanti`): scritta dalle 02:18:10,28; pulsante attivo alle 02:18:25,62; riga di nuovo visibile solo alle 02:18:29,54 (scena animata nel corridoio, poi schermata di caricamento). **Pulsante attivo 3,9 s prima della riga.**
  - Frosinone 22→23/09 (`Avanti`): scritta dalle 02:23:22,63; pulsante attivo alle 02:23:37,93; riga di nuovo visibile solo alle 02:23:58,81 (scena animata sull'allenatore, poi caricamento). **Pulsante attivo 20,9 s prima della riga.**
  - Quindi l'attesa copre le scene brevi ma non quelle lunghe: le scene dopo "avanti" durano fino a 38 s dall'Invio e la data cambia già circa 1,1 s dopo l'Invio. Resta valida solo la regola d'uso del README ("aspetta comunque che la riga delle schede sia tornata").
- **Dopo un caricamento a mano** (passo 5, Roma slot 1): Invio sullo slot 02:21:13,9, mondo caricato 02:21:15,74, scritta dalle 02:21:16,57, riga visibile 02:21:18,74, pulsante attivo 02:21:31,80 (13,1 s dopo la riga).
- **Dopo la fine di un passaggio completato**: il consiglio è `Gioca con …`, il pulsante è disattivato comunque e la scritta non compare (compare solo quando l'attesa è l'unica cosa che manca).
- **Dopo `Ferma`**: scritta dalle 02:24:37,18 alle 02:24:52,53 (15,35 s), pulsante attivo alle 02:24:52,71. Il passaggio ripartito subito dopo (4) ha rispettato tutte le attese.

Nuove guardie e cartella dei salvataggi:
- Nessun fermo per `lo stato del gioco è cambiato`, per `Passaggio automatico fermato: <consiglio>`, per slot fuori coppia o per primo piano.
- `ML00000002` e `ML00000004`: dimensione e data di modifica mai cambiate durante la sessione (osservatore a circa 6 letture/s), né nei 4 salvataggi né all'apertura degli elenchi `Salva` (4) e `Carica` (4, uno a mano). Il gioco scrive solo lo slot salvato, `GRAPHICS000000` e `SYSTEM00000000`. Nel passaggio 1 è comparso per 0,18 s `ML00000001.tmp`: il rilevatore non lo conta (il nome deve essere esattamente `ML` più 8 cifre).

Stato finale: slot 1 AS Roma 23/09/2026 `be84f74b…`, slot 2 Frosinone Calcio 23/09/2026 `cd34b707…`, uguali a `last_good` di `stato.json` e alla copia n. 26. Slot 3 (`4e1ed775…`) e slot 5 (`68e38075…`) invariati, data di modifica compresa. Gioco chiuso con `WM_CLOSE` dal menu principale; DualML e programmi di misura chiusi.
