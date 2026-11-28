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