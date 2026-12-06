# Note di decodifica — Master League, FL_2027.exe

Appunti delle prove del 25–26/11/2026 che non stanno nel progetto (`design.md`). Offset relativi alla base del blocco Master League, salvo dove indicato. Tutto letto sul gioco vero; "provato in scrittura" è detto esplicitamente.

## Strumenti (`tools\`)

Avviare con `python -I <script>` dalla cartella `tools`.

- `mlscan.py new|next|list|dump` — ricerca di valori nell'intero processo, filtro successivo, dump esadecimale. Sola lettura.
- `mlmap.py` — `find_block`, `rec`, `roster`, costanti. Nota: `RB` e `SIG` lì dentro sono vecchi (base fissa di una sessione, nome del primo giocatore); la versione corretta è quella del piano di fase 1 (`dualml/blockmap.py`).
- `mlpoke.py <addr_hex> <atteso> <nuovo>` — scrive un i32 solo se il valore attuale è quello atteso.
- `mlswap.py <dump> <backup>` — sostituisce l'intero blocco in memoria. Solo per prove.
- `mlsnap.py snap <nome> [--raw]`, `diff a1 a2 b1 b2` — confronto dell'intera memoria per pagine. Ogni `--raw` occupa circa 3,5 GB: cancellare dopo l'uso.
- `menuprobe.py` — ricerca per il segnale del menu (29/11/2026): base e sezioni del modulo, ricerca di valori con filtro, puntatori, catene, oggetti per tabella dei metodi, copie dei globali del modulo e confronto per classi, `state` (ricetta del segnale con i tempi) e `sample` (campioni per i test). Sola lettura. File di lavoro nella cartella indicata da `MENUPROBE_DIR`.
- `calmap.py tables|show|cmp|club|results` — calendari di leghe e coppe e schede partita (29/11/2026, sotto "Esplorazione sincronizzazione — calendari"). Sola lettura; legge un dump (`.bin`, `.bin.z`) o il gioco (`live`).
- `caldump.py save|diff|info` — dump compresso del blocco e mappa delle differenze tra due blocchi, con etichette per zona. Sola lettura verso il gioco.
- `calwrite.py` — scrive nel gioco il calendario di una competizione preso da un dump (`--details` anche le schede partita, `--user-first` riordina le giornate). Senza `--write` non scrive; con `--write` salva prima tutto il blocco. Solo per prove.
- `resmap.py table|results|match|cmpres|find|ext|rankings|diff` — risultati, classifiche memorizzate (record dei club e righe fuori dal blocco), voci giocatore delle schede partita, confronto dei risultati tra due mondi, differenze di una giornata per categoria (29/11/2026, sotto "Esplorazione sincronizzazione — risultati e classifiche"). Sola lettura.
- `reswrite.py set|copy|table|ext` — cambia un risultato o copia i risultati di alcune giornate da un dump, abbinando le partite per club; con `--table` riscrive le righe di classifica dei club, con `--ext` le righe fuori dal blocco. Senza `--write` non scrive; con `--write` salva prima il blocco (e le righe esterne). Solo per prove.
- `trworld.py moves|squad|player|fields|find|clubrec|idrefs` — confronto di due mondi: giocatori con club diverso, rosa di un club, scheda giocatore campo per campo, record del club, riferimenti a un giocatore (29/11/2026, sotto "Esplorazione sincronizzazione — trapianto del mondo e trasferimenti IA"). Sola lettura.
- `trtransplant.py` — scrive nel gioco il blocco di un altro mondo tranne le zone del club utente ("overlay") e il puntatore a `0x1877070`. Senza `--write` non scrive; con `--write` salva prima il blocco. Solo per prove.
- `trtransfer.py` — replica nel gioco un trasferimento o un prestito tra club IA avvenuto in un altro mondo (campi della scheda, liste rosa, conteggio, numeri di maglia). Senza `--write` non scrive; con `--write` salva prima il blocco. Solo per prove.
- `tmtime.py date|next|watch` — campi della data, prossime partite dell'utente di tutte le competizioni (anche le schede oltre la n. 5759), calendario per giorni a `0x1642A40`, osservatore della data durante un "avanti" (29/11/2026, sotto "Esplorazione sincronizzazione — tempo e trapianto con salto di data"). Sola lettura.
- `tmtransplant.py` — trapianto del mondo con salto di data: come `trtransplant.py`, più data dalla sorgente, calendario per giorni ricostruito, risultati della lega dell'utente copiati, con `--timestate` lo stato del tempo della coda. Senza `--write` non scrive. Solo per prove.
- `tmunplay.py` — rimette "non giocata" una partita (scheda da un dump di prima, righe dei club ricalcolate, con `--date-from` data e stato del tempo da un altro dump). Senza `--write` non scrive. Solo per prove.
- `tmclubb.py` — scrive nella master la parte del club B presa dalla slave (schede intere dei giocatori, lista rosa, formazione, numeri, conteggio del record del club). Senza `--write` non scrive.
- `dealmap.py rows|tables|club|player|diff|cmpdeal` — affari del club utente (30/11/2026, sotto "Esplorazione sincronizzazione — affari del club utente"): righe di un giocatore nelle tabelle dell'utente, tabelle trovate, lista rosa e numeri di maglia di un club, campi di un affare nella scheda, differenze etichettate, confronto tra l'affare fatto dal gioco e lo stesso affare scritto da fuori. Sola lettura.
- `dealscan.py find|u32|date|pair` — ricerca di valori in tutto il processo (anche fuori dal blocco), con la regione e il contesto. Sola lettura.
- `dealwrite.py poke|pokeabs|buy|sell|swap|form-remove` — scrive un affare del club utente (acquisto, prestito in entrata, cessione, scambio) come lo scrive il gioco, e ripara formazione dell'utente e foglio squadra di un club IA. Senza `--write` non scrive; con `--write` salva prima il blocco. Solo per prove. Solo per prove.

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

## Segnale del menu (29/11/2026)

Piano 2c, Task 1. 09:28-10:31, circa 60 minuti di lavoro sul gioco in tutto (livelli 1, 2 e 3 insieme; limiti 90 + 60). Strumento `tools\menuprobe.py`, tutto in sola lettura (maschera `0x0410`). Cinque avvii del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash): il primo più 4 riavvii; AS Roma e Frosinone caricati negli avvii 1-4, AS Roma nel 5.

**Esito: livelli 1, 2 e 3 trovati, entro i limiti scritti qui sotto.** Un solo insieme di letture dà tutti e tre: due contatori globali del modulo e i "selettori" (oggetti dell'interfaccia con un cursore) nell'heap. Nei 121 momenti campionati con la schermata accanto il segnale non ha detto "pronto" fuori dal menu fermo. Nei registri continui (5 letture al secondo, una schermata al secondo, 5 avvii) nessun periodo "pronto" controllato a schermo comincia fuori dal menu.

Limiti della verifica, da tenere accanto al verdetto:
- **Dopo un tasto**: dopo Invio o Esc sulla riga, il segnale dice ancora "pronto" per circa 0,1 s, finché i contatori non cambiano. È un falso "pronto" breve, e il criterio (b) della spec tollera solo l'errore opposto. Per questo il motore deve ricontrollare subito prima del primo tasto.
- **Controllo a schermo con passo di 1 s**: le schermate erano una al secondo. Tre periodi "pronto" di 0,6 s non contengono nessuna schermata. Li ho ricostruiti dai tempi dei tasti (riga ferma fino al tasto successivo), ma non li ho visti a schermo.
- **Immagine centrale ancora in caricamento**: dopo un caricamento, "pronto" arriva circa 0,5 s prima che finisca di caricarsi l'immagine della notizia al centro del menu (simbolo di attesa). La riga delle schede però è già a schermo, e un tasto mandato in quel momento è stato accettato 5 volte su 5.
- **Valori 130 / 57 visti solo in un intervallo stretto**: date dal 23/09 al 03/10/2026, una carriera AS Roma e una Frosinone. Mai visti: precampionato, finestra del mercato, fine stagione, messaggi a comparsa di infortuni o notizie, la schermata di una partita vera, una carriera nuova. Dove i contatori hanno altri valori, il risultato resta lo stesso finché dura quel contenuto: `ready` = no, `on_advance` = sconosciuto, `clear` = no o sconosciuto. Il pulsante resta spento, senza falsi "pronto".

### Ricetta

Base = indirizzo del modulo `FL_2027.exe` (`EnumProcessModulesEx`, primo modulo). In tutte e cinque le sessioni era `0x140000000`: il modulo non viene spostato, ma conviene leggerla.

1. **Contatori (globali del modulo).**
   - c1 = i32 a base + `0x36F95E8`. Controllo: i32 a base + `0x36F95F0` = 256 (vale 0 sulla schermata del titolo).
   - c2 = i32 a base + `0x372CFD8`. Controllo: qword a base + `0x372CFD0` = base + `0x2999888` (tabella dei metodi dell'oggetto che lo contiene).
   - Un controllo che non torna: tutto sconosciuto (gioco cambiato, o partita non ancora avviata).
   - Significato non decodificato: contano oggetti dell'interfaccia in vita e cambiano con ogni schermata. Sul menu fermo valgono **130 e 57** su ogni scheda, in entrambi i mondi, in tutti i 5 avvii, dal 23/09 al 03/10, con e senza video nella notizia.
2. **Selettori (heap).** Oggetti di `0xA8` byte che cominciano con il qword base + `0x27C1AC0`. Il qword appena prima (testa del blocco di memoria) deve avere l'ultima cifra 2 o 3, cioè `(h & 0xE) == 2` (bit 1 = blocco in uso, bit 0 = blocco precedente in uso), e `0xB0 <= (h & ~0xF) <= 0x100` (visti `0xB3`, `0xC3`, `0xB2` e `0xC2`). Prima si accettava solo `(h & 0xF) == 3`; il 29/11/2026 sul gioco vero il selettore vivo della riga aveva la testa `0xB2` / `0xC2` (blocco precedente liberato) e veniva scartato, con "non pronto" per 24-41 s a riga sullo schermo (vedi "Riprova dopo la correzione (Task 10)", punto E). Campi: i32 a +`0x90` = 1 per le finestre Sì/No, 0 altrimenti; i32 a +`0x94` = indice della voce selezionata (sulla riga delle schede 0 = `Avanzamento` … 5 = `Sistema`).
   - Ricerca: regioni `MEM_COMMIT`, `MEM_PRIVATE` (`0x20000`), protezione esattamente `PAGE_READWRITE` (`0x04`), dimensione della regione fino a `0x100000`; si cerca il qword allineato a 8. Circa 92 MiB, **0,29-0,32 s**. Tutti i 32 selettori visti stavano in regioni da `0x10000` a `0x40000` sotto `0x80000000`; le regioni grandi e quelle `0x404` (memoria della scheda video) non servono.
   - Gli indirizzi si tengono finché a ogni lettura testa, tabella dei metodi e campi tornano (`0xA0` byte da indirizzo − 8). Quando uno non torna più: nuova ricerca. Nuova ricerca anche quando l'elenco tenuto è vuoto (dopo l'avvio, il titolo, un caricamento), altrimenti nulla fallirebbe mai e il segnale resterebbe "non pronto" per sempre. In particolare serve quando i contatori valgono (130, 57) e non c'è nessun selettore tenuto. Al massimo una ricerca ogni 2 s. Un selettore nuovo, per esempio quello di un sottomenu, non si vede fino alla ricerca successiva: per `ready` questo non è un pericolo, perché i contatori cambiano prima (entro 0,1 s dal tasto) e da soli bastano a dire "non pronto". I selettori nascono e muoiono con le schermate: quello della riga delle schede viene ricreato dopo l'elenco `Salva` e dopo ogni caricamento, quello di un sottomenu vive solo finché il sottomenu è aperto. Gli indirizzi cambiano a ogni avvio e a ogni ricreazione.
   - Senza il filtro sulla testa la stessa ricerca su tutto l'heap privato dava gli stessi oggetti (nessuna copia vecchia trovata), ma il filtro resta come difesa contro blocchi liberati.
3. **Stato.**
   - **pronto** (livello 1) = (c1, c2) = (130, 57) **e** un solo selettore vivo **e** il suo indicatore = 0 **e** indice tra 0 e 5;
   - **avanzamento** (livello 2) = indice = 0, solo se pronto; altrimenti sconosciuto;
   - **libero** (livello 3) = sì se pronto; no se ci sono almeno due selettori vivi (sottomenu o finestra sopra un altro elenco); altrimenti sconosciuto.
   - Quanto ci si può fidare di `clear`: il "sì" vale sempre, perché coincide con `ready`. Il "no" è affidabile solo se, mentre i contatori sono diversi da (130, 57), il lettore rifà la ricerca. Altrimenti il secondo selettore resta invisibile e `clear` vale sconosciuto invece di no. Regola proposta: rifare la ricerca anche quando i contatori sono diversi da (130, 57) e i selettori tenuti sono meno di due, sempre al massimo una ogni 2 s. Così il "no" di un sottomenu compare al più circa 2,3 s dopo l'apertura. Misurato solo con una ricerca continua in un thread (secondo selettore visto 0,2-0,6 s dopo il cambio dei contatori), non con questa regola. Senza quella ricerca `clear` va trattato come "sì quando pronto, altrimenti sconosciuto": il "no" può mancare. Anche il menu principale dà "no" (due selettori).
4. **Costi.** Lettura a regime (16 + 16 byte di contatori + `0xA0` byte per selettore): 0,03-0,05 ms. Nuova ricerca dei selettori: 0,29-0,32 s. Per confronto, la ricerca della stessa tabella dei metodi su tutto l'heap privato `PAGE_READWRITE` (circa 1,1 GB) richiede 1,4-3,4 s.

Campioni per i test in `tests/data/menu/` (17 file, formato nel `README.md` della cartella).

### Valori visti (c1 / c2 e selettori)

| Schermata | c1 / c2 | Selettori vivi |
|---|---|---|
| Riga delle schede ferma, ogni scheda, entrambi i mondi | 130 / 57 | 1 (0, scheda) |
| Riga appena tornata, immagine centrale ancora in caricamento | 132 / 58, 116 / 55-56, 118 / 57 per 0,2-3 s, poi 130 / 57 | 1 |
| Sottomenu di una scheda (tutte e 6) | 137 / 67 | 2 |
| Finestra "Tornare al menu principale?" | 154 / 60 | 2 (una con indicatore 1) |
| Elenco `Salva` | 55 / 28 | 1 (indice = slot − 1) o, prima della correzione della ricerca, 0 |
| "Vuoi sovrascrivere questi dati?" | 79 / 31 | 2 (una con indicatore 1) |
| Risultati della giornata dopo `Salta l'incontro` | 160 / 37 | 1 |
| `Classifica` | 192 / 53 | 1 |
| Animazione del calendario | 59 / 51 (60 / 53-54 all'inizio) | 1 |
| `Messaggi`; schermata di `Database` | 93 / 29; 62 / 39 | 1 |
| `Schema di gioco` e tutorial di `Gestione squadra` | 202-219 / 362-398 | 0-1 |
| Menu principale e `Campionato Master` | 564 / 787 (una volta 564 / 146) | 2 |
| Elenco `Carica` | 55 / 27 | 1 |
| Caricamenti | 19-41 / 14-27 | 0-1 |
| Titolo `ACCEDERE` | controllo di c1 = 0 (all'avvio) oppure 22 / 14 | 0 |

c2 scende per 0,2-1,5 s (a 10-37) dopo un cambio di scheda e in qualche altro momento sulla riga ferma (causa non chiarita): in quei momenti il segnale dice "non pronto" (errore tollerato, sotto i 3 s).

### Verifica dei criteri (spec §4.1)

- **Riavvii e mondi.** La ricetta, senza indirizzi scritti a mano, ha funzionato negli avvii 2, 3, 4 e 5 e con entrambi i mondi negli avvii 2, 3 e 4.
- **Momenti campionati** (121, ciascuno con la schermata, controllata a occhio):

| Momento | Campioni | pronto = sì |
|---|---|---|
| Riga delle schede ferma (schede 0-5, entrambi i mondi) | 39 | 37 (i 2 "no": una discesa di c2 subito dopo un "destra"; un selettore con testa `0xC3` non accettato dalla prima versione della ricerca, corretta subito dopo) |
| Sottomenu aperti (tutte le schede) | 16 | 0 |
| Schermate e finestre dentro `Gestione squadra` | 12 | 0 |
| Elenco `Salva` | 5 | 0 |
| "Vuoi sovrascrivere questi dati?" | 2 | 0 |
| "Tornare al menu principale?" | 6 | 0 |
| Risultati della giornata | 4 | 0 |
| `Classifica` | 5 | 0 |
| Animazione del calendario dopo "avanti" | 5 | 0 |
| `Messaggi`, `Database` | 2 | 0 |
| Menu principale / `Campionato Master` | 11 | 0 |
| Elenco `Carica` | 7 | 0 |
| Caricamento | 2 | 0 |
| Titolo `ACCEDERE` | 5 | 0 (2 sconosciuto) |

- **Registri continui**: 5 letture al secondo con la ricetta, una schermata al secondo, per tutta la durata degli avvii 1-5. 37 periodi "pronto", da 0,6 s a 47,6 s; la prima schermata di ogni periodo (almeno 0,3 s dopo l'inizio) mostra la riga delle schede senza nulla sopra. Il controllo ha passo di 1 s: tre periodi di 0,6 s non contengono nessuna schermata e li ho ricostruiti solo dai tempi dei tasti. Nessun "pronto" durante caricamenti, animazioni, risultati, sottomenu, elenchi e finestre.
- **Tasti accettati al primo "pronto"**: 13 prove (dopo un caricamento 5, dopo l'animazione di "avanti" 6, dopo l'uscita dall'elenco `Salva` 1, dopo un salvataggio 1): appena la ricetta dice "pronto" si manda "destra"; 13 volte su 13 l'indice è passato alla scheda successiva (letto 1,1-1,2 s dopo) e "sinistra" lo ha riportato indietro. Dopo il salvataggio il primo "pronto" è arrivato 3,5 s dopo l'Invio di conferma (coerente con D1: tasti accettati da 3-3,5 s).
- **Dopo un tasto**: con Invio ed Esc sulla riga (sottomenu, finestra di uscita, e ritorno) i contatori cambiano entro 0,11 s dal tasto (8 tasti, copie dei globali ogni 0,1 s). Resta quindi una finestra di circa un decimo di secondo in cui il segnale dice ancora "pronto" dopo un tasto che apre qualcosa: per questo il motore deve ricontrollare subito prima del primo tasto (già nella spec).
- **Tempi**: lettura a regime 0,03-0,05 ms; nuova ricerca 0,29-0,32 s (sotto 1 s, nessun blocco più lungo).

### Strade provate e scartate

- Indice della scheda tra i globali del modulo: nessun valore del modulo segue l'indice (6 copie dei globali, una per scheda). L'indice sta solo nei selettori dell'heap.
- Puntatori dai globali del modulo verso il selettore: nessun puntatore diretto; i puntatori trovati stanno tutti nell'heap. Non serve: la ricerca per tabella dei metodi costa meno di 1/3 di secondo.
- Oggetti con tabella dei metodi base + `0x27B3E00`: uno di essi ha l'indice della scheda a −`0x40`, ma ce ne sono altri con valori vecchi; scartati.
- Il selettore della riga da solo non basta per il livello 1: esiste già durante la schermata di caricamento dopo "avanti", e un selettore solitario c'è anche nell'animazione del calendario, nei risultati, in `Messaggi` e nell'elenco `Salva`. Servono i contatori.
- Il "proprietario" del selettore (qword a +`0x88`) è sempre la stessa finestra radice (nome `window`): non distingue riga, sottomenu ed elenchi.

### Limiti

- 130 / 57 sono numeri di oggetti, non uno stato con un nome. Il loro limite (intervallo di date stretto, contenuti mai visti) è scritto accanto all'esito, in cima alla sezione. Una schermata diversa con gli stessi due numeri e un solo selettore con indice 0-5 non si è mai vista.
- Un aggiornamento del gioco sposta quasi certamente gli offset: i due controlli (256 e tabella dei metodi) danno allora "sconosciuto".

### Imprevisto: salvataggio nello slot 4

Alle 10:21:56, nella prova "tasti dopo un salvataggio", un percorso `sinistra, Invio, Invio, Invio, destra, Invio` mandato con pausa di 0,9 s ha perso il terzo Invio (elenco `Salva` appena aperto, come già annotato in "Tasti persi dopo un cambio di schermata"); il "destra" ha spostato il cursore di 3 slot (1 → 4) e l'ultimo Invio ha salvato AS Roma 23/09/2026 nello slot 4 vuoto: nuovo file `ML00000003` (19 885 826 byte, sha256 `cbc11bbd…`). Slot 1, 2, 3 e 5 invariati (sha256 e data). Il file si cancella solo dal gioco ed è rimasto. Stessa dinamica del difetto D3.

`ML00000003` (slot 4, fuori coppia) è ancora sul disco. Le prove successive sul gioco vero devono considerarlo parte dello stato di partenza, come lo slot 5 (`ML00000004`).

## Prova del ripristino di un dump (29/11/2026)

Piano 2c, Task 8, codice `d35b2f0`. 11:50-12:24. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash), più un secondo avvio alla fine solo per controllare gli slot. Carriere di test: slot 1 AS Roma e slot 2 Frosinone Calcio, entrambe al 23/09/2026 all'inizio. DualML (la finestra) non era aperto. Unica scrittura nella memoria del gioco: `python -m dualml.restoredump` (2 volte, con `--si`). Letture con un programmino di sola lettura (`dualml.process.GameProcess`) e un osservatore con `dualml.monitor.Monitor` (stato, club, data, menu, file della cartella dei salvataggi, circa 5 letture al secondo). Il dump P1 è stato preso con `PreDumpStore` sulla cartella `predump\` dello strumento.

Due casi, con esiti diversi (il secondo è la prova aggiuntiva delle 12:29-12:47, sotto "Ripristino alla stessa data"):

- **Dump di una data diversa da quella caricata (salto di data): non affidabile.** La scrittura in sé funziona: il blocco in memoria diventa identico al dump, byte per byte, in meno di 1,2 s, e il gioco non si è bloccato. Ma il mondo che ne esce non è il mondo del dump: **la classifica del campionato resta quella del mondo caricato prima del ripristino**, mentre calendario, risultati, rosa e messaggi diventano quelli del dump. Salvando dal gioco questo stato misto finisce nel file dello slot e si ricarica così (visto in entrambi i mondi). La classifica è tornata coerente solo dopo un altro "avanti" con una giornata di campionato. Il blocco quindi non contiene tutto lo stato del mondo, e non si sa cos'altro resti indietro.
- **Dump della stessa data del mondo caricato (modifiche fatte nei menu dopo l'ultimo salvataggio, poi uscita senza salvare): funziona, con limiti.** Provate tre modifiche di tipo diverso (portiere titolare, modulo, giocatore messo nella lista dei trasferimenti): dopo il ripristino tornano tutte e tre, il resto del mondo non cambia, salvate restano dopo il ricaricamento, e un "avanti" dopo non mostra niente di rotto. Limiti: provato una volta, in un mondo, con quelle tre modifiche; il ripristino rimette anche un puntatore vecchio (8 byte a `0x1877070`, sotto "Il campo a `0x1877070`"); le modifiche fuori dal blocco, se ce ne sono, non tornano.

### Rumore (passo 1)

- AS Roma al 23/09, menu fermo: 4 letture del blocco a 30 s l'una dall'altra (11:53:33-11:55:03). **0 byte diversi.** Frosinone al 23/09: 2 letture a 30 s, 0 byte diversi.
- Il rumore a menu fermo è quindi zero, e un confronto byte per byte come quello dello strumento non dà falsi "NON riuscito" per colpa del gioco. Non c'è niente da tollerare.
- Due cambiamenti non sono rumore ma vengono da azioni precise:
  - **Ogni caricamento** riscrive 4 byte a `0x1877070`-`0x1877073` (qword a `0x1877070`, i 4 byte alti a zero). Valori visti: AS Roma `0x4B0EA020` (primo caricamento), `0x4B369B50` (ricaricato), `0x6490D540` (ricaricato dopo il salvataggio); Frosinone `0x049515A0`, `0x6E30B010`, `0x70A648A0`. Sembra un indirizzo dell'heap (un puntatore), non verificato.
  - **Aprire `Messaggi`** con messaggi non letti cambia 1 byte a `0x181F6EC` (da 1 a 0). Calendario, rosa e classifica aperti non cambiano nulla nel blocco.

### Controlli negativi (passo 2)

Senza `--si`, con `no` mandato sull'ingresso. Per ogni controllo: blocco letto prima e dopo, sha256 uguale (0 byte diversi), nessun dump nuovo in `predump\`, codice di uscita 1.

| Situazione | Uscita dello strumento |
|---|---|
| Gioco sul menu principale (dopo l'uscita da AS Roma), dump n. 1 (AS Roma) | `Nessuna Master League caricata, oppure più di una: carica il mondo giusto e fermati sul menu.` (la regione "vuota" del menu principale, sha256 `af7071e7…`, uguale prima e dopo) |
| AS Roma caricata al 23/09, dump n. 1 (AS Roma al 26/09), risposta `no` | `Nel gioco: AS Roma al 23/09/2026` / `Nel dump:  AS Roma al 26/09/2026` / `Scrivi ripristina per scrivere il dump nel gioco: Annullato.` |
| AS Roma caricata, finestra "Tornare al menu principale?" aperta, dump n. 1 | `Il menu della Master League non è pronto.` |
| Frosinone caricato, dump n. 1 (AS Roma) | `Il dump è di AS Roma, nel gioco c'è Frosinone Calcio: carica il mondo giusto.` |
| Frosinone caricato, copia del dump n. 3 (Frosinone) in una cartella di lavoro con 1 byte cambiato nel `.bin.z` (posizione `0x1B07D2`, `0x25` → `0x24`) | `Dump n. 3 non leggibile o alterato.` |
| Frosinone ricaricato al 23/09, dump n. 3 (Frosinone al 26/09), risposta `no` | `Nel gioco: Frosinone Calcio al 23/09/2026` / `Nel dump:  Frosinone Calcio al 26/09/2026` / `Scrivi ripristina per scrivere il dump nel gioco: Annullato.` |
| Gioco chiuso, dump n. 1 | `Il gioco non è avviato.` |

Senza argomenti lo strumento elenca i dump (`1  AS Roma  26/09/2026  11:56` …). Con l'uscita mandata in un'altra pipe le lettere accentate arrivano nella tabella codici di Windows (nella cattura si vedeva `pi�`); con `PYTHONIOENCODING=utf-8` sono giuste. In una finestra del terminale non è stato provato.

### Prova completa nel mondo dello slot 1 (passi 3-5, AS Roma)

1. Slot 1 caricato: AS Roma al 23/09/2026 (D0), giorno di partita. "Avanti" con `Salta l'incontro`: Parma - AS Roma 0-0, data 26/09/2026 (D1). Dump P1 = dump n. 1 (0,18 s, sha256 del blocco `f96167f5…`). Schermate di riferimento a D1: classifica dopo la giornata (Napoli 12, Genoa 9, Frosinone 9, AS Roma 8 con 4 partite), `Programma` (23: Parma 0-0 AS Roma; 26: AS Roma - Juventus, avversario 6° in campionato), `Rosa squadra` (33 giocatori), `Messaggi` (tre `Trattative` del 26/09 non lette).
2. Uscita senza salvare, slot 1 ricaricato: AS Roma al 23/09. Blocco uguale a quello del primo caricamento salvo i 4 byte di `0x1877070`.
3. `python -m dualml.restoredump 1 --si`:

   ```
   11:59:46.910 +0.000 (avvio)
   11:59:47.373 +0.463 Nel gioco: AS Roma al 23/09/2026
   11:59:47.373 +0.463 Nel dump:  AS Roma al 26/09/2026
   11:59:47.594 +0.684 Blocco attuale salvato come dump n. 2.
   11:59:47.687 +0.777 Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello slot giusto.
   ```
   Codice di uscita 0. Durata dall'avvio all'ultima riga: **0,78 s**. Controllo indipendente subito dopo: blocco in memoria = dump n. 1, 0 byte diversi. `dualml.monitor` ha visto la data 26/09 a 11:59:47,87. Gioco "Responding", nessun blocco visto, tasti accettati normalmente subito dopo.
4. Schermate dopo il ripristino, prima del salvataggio:
   - **Schermata del menu (`Avanzamento`) subito dopo**: ancora tutta come a D0 (notizia, partite 19/09 e "Prossima" Parma 23/09, classifica con AS Roma 7). Il gioco non ridisegna da solo.
   - `Programma`: come a D1 (23: Parma 0-0 AS Roma; 26: AS Roma - Juventus), **ma l'avversario risulta 9° in campionato** (a D1 era 6°: è la sua posizione a D0).
   - Tornando sulla riga, la striscia delle partite è passata a D1 (Parma 0-0, "Prossima" Juventus 26/09); **la classifica a destra è rimasta quella di D0**.
   - `Database` → `Info Competizione` → Italia → Serie A TIM → `Classifica`: **classifica di D0** (Napoli 9 con 3 partite, AS Roma 7 con 3 partite: 2 vinte, 1 pareggiata), mentre il calendario dice che la quarta partita (Parma 0-0) è già stata giocata.
   - `Rosa squadra`: uguale a D1. `Messaggi`: uguali a D1 (stesse tre `Trattative` del 26/09).
   - Blocco prima del salvataggio = dump n. 1 salvo il byte di `Messaggi` (`0x181F6EC`); è identico al blocco di D1 dopo l'apertura degli stessi menu (sha256 `3c5f3947…`).
5. **Salvataggio nello slot 1 nonostante la classifica sbagliata** (scostamento dal brief, che chiedeva di salvare solo senza anomalie: senza salvare non si poteva sapere se l'errore resta nel file; carriera di test, copia dello slot in `backups\000026` controllata prima). Elenco `Salva` con il cursore sullo slot 1 verificato a schermo prima dell'Invio. Scritto solo `ML00000000` (19 886 410 byte), poi `GRAPHICS000000` e `SYSTEM00000000`. Il salvataggio non cambia il blocco.
6. Uscita, slot 1 ricaricato (l'elenco mostra 26/9/2026): **data 26/09, classifica ancora quella di D0** (menu e schermata `Classifica`). Blocco contro P1 (passo 4 del brief): **2 intervalli, 5 byte**: `0x181F6EC` (1 byte, `Messaggi` letti) e `0x1877070`-`0x1877073` (4 byte, riscritti dal caricamento). Nient'altro.
7. Un altro "avanti" (passo 5): 26/09 giorno di partita, `Salta l'incontro`, AS Roma - Juventus 0-4, data 30/09/2026. Nessun blocco. La classifica dopo la giornata è **di nuovo coerente**: AS Roma 8 punti, 2 vinte, 2 pareggiate, 1 persa (comprende lo 0-0 di Parma), Juventus 10 con 5 partite. `Programma`, `Rosa squadra` (33) e `Messaggi` (nuove `Trattative` del 29/09) senza nulla di evidentemente rotto. Salvato nello slot 1 (30/09) e ricaricato: classifica coerente anche dopo il caricamento.

### Prova nel mondo dello slot 2 (Frosinone)

1. Slot 2 caricato: Frosinone al 23/09 (D0), giorno di partita. "Avanti" con `Salta l'incontro`: AC Monza - Frosinone 1-1, data 26/09 (D1). Dump P1 = dump n. 3 (0,19 s, `dbd42189…`). Riferimento a D1: Frosinone 17° con 2 punti, avversario del 26/09 (Cagliari) 6°.
2. Uscita senza salvare, slot 2 ricaricato al 23/09 (4 byte di `0x1877070` diversi, nient'altro). Qui i due controlli negativi con dump alterato e risposta `no` (tabella sopra).
3. `python -m dualml.restoredump 3 --si`:

   ```
   12:15:07.516 +0.000 (avvio)
   12:15:08.170 +0.654 Nel gioco: Frosinone Calcio al 23/09/2026
   12:15:08.170 +0.655 Nel dump:  Frosinone Calcio al 26/09/2026
   12:15:08.517 +1.002 Blocco attuale salvato come dump n. 4.
   12:15:08.645 +1.129 Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello slot giusto.
   ```
   Codice di uscita 0. Durata: **1,13 s**. Blocco = dump n. 3, 0 byte diversi. Data 26/09 vista dal monitor a 12:15:09,02. Nessun blocco del gioco.
4. Stesso quadro: menu ancora a D0 subito dopo; `Programma` a D1 (23: Monza 1-1 Frosinone; 26: Frosinone - Cagliari) ma Cagliari **2°** (posizione di D0, a D1 era 6°); `Classifica` di D0 (Frosinone 1 punto con 3 partite, nessun pareggio con il Monza); `Rosa squadra` (31) e `Messaggi` uguali a D1.
5. Salvato nello slot 2 (cursore verificato a schermo; scritto solo `ML00000001`, 19 885 893 byte), uscita, ricaricato (elenco: 26/9/2026): classifica ancora di D0. Blocco contro P1: **1 intervallo, 3 byte** (`0x1877071`-`0x1877073`, caricamento).
6. Un altro "avanti": Frosinone - Cagliari 0-0, data 03/10/2026. Nessun blocco. Classifica di nuovo coerente (Frosinone 3 punti: i due pareggi sono contati). `Programma`, `Rosa squadra` e `Messaggi` (rapporti mensili di settembre) senza nulla di evidentemente rotto. Non salvato.

### Cosa resta fuori dal blocco

- La classifica che il gioco mostra (menu, `Classifica`, posizione dell'avversario in `Programma`) non viene dal blocco: con il blocco identico al dump mostrava ancora la classifica del mondo caricato prima. Sta altrove in memoria e nel file di salvataggio, e il gioco la ricalcola quando gioca una giornata.
- Il campo a `0x1877070`, che ogni caricamento riscrive, viene sovrascritto dal ripristino con il valore della sessione in cui è stato preso il dump. È un puntatore (verificato nella prova aggiuntiva, sotto "Il campo a `0x1877070`"): dopo il ripristino punta a memoria vecchia. Nelle tre prove il gioco ha continuato per 2-4 minuti (menu, salvataggio, uscita) senza problemi.
- Non controllati: trattative, bilancio, statistiche dei giocatori, altre competizioni (coppe, Champions League). Etichetta da chiarire, vista già prima del ripristino: in `Programma` la stessa partita di Champions League del 30/09 compare come `Fase a gironi Giornata 5` quando la riga non è selezionata (a D1) e come `Fase a gironi - Giornata 3` quando è selezionata (a 30/09).

### Ripristino alla stessa data (prova aggiuntiva, AS Roma)

29/11/2026, 12:29-12:47, stesso codice. Caso d'uso dell'utente: dopo l'ultimo salvataggio si cambia qualcosa nei menu, senza "avanti"; un passaggio partito da "carica" esce senza salvare, e il dump preso prima del passaggio è l'unica copia di quelle modifiche. Nuovo avvio del gioco (nessun crash); prima caricato Frosinone (per il campo a `0x1877070`), poi lo slot 1.

1. Slot 1 caricato: AS Roma al 23/09/2026 (D0), menu fermo. Copia del blocco S0.
2. Tre modifiche, senza "avanti" e senza salvare:
   - `Gestione squadra` → `Schema di gioco` → `Schieramento/Modifica posizione` (al primo ingresso due pagine di guida): Mile Svilar (titolare) scambiato con Devis Vásquez (panchina);
   - nello stesso `Schema di gioco` → `Tattiche predefinite` → `Cambio formazione`: da 5-2-3 a 4-2-3-1;
   - `Gestione squadra` → `Trattative` → `La mia squadra` → Devis Vásquez → `Politica trasferimenti` → `Inserisci nella Lista dei trasferimenti` spuntato.

   Nel blocco: le due modifiche di `Schema di gioco` compaiono **solo all'uscita da `Schema di gioco`** (dentro l'editor il blocco resta uguale), 10 intervalli, 75 byte, tutti tra `0x0CB7BA7` e `0x0CB7D90`. La lista dei trasferimenti: 5 intervalli, 11 byte, cioè 1 byte nella scheda del giocatore (`0x006D17E`, da 0 a 2) e una voce nuova di `0x38` byte nella tabella che comincia a `0x18195C8` (numeri `0x37`, `0x497`, `0x1D549` e la data 23/09/2026). In tutto S0 → S1: **15 intervalli, 86 byte**. Tutte e tre le modifiche stanno nel blocco.
3. Dump P1 = dump n. 5 (0,19 s, sha256 `cdaa4b4c…`). Uscita senza salvare, slot 1 ricaricato (23/09). Le modifiche non ci sono più (`Schema di gioco`: 5-2-3 con Svilar in porta; Vásquez non in lista). Blocco = S0 salvo i 4 byte del caricamento.
4. `python -m dualml.restoredump 5 --si`:

   ```
   12:40:00.990 +0.000 (avvio)
   12:40:01.445 +0.455 Nel gioco: AS Roma al 23/09/2026
   12:40:01.445 +0.455 Nel dump:  AS Roma al 23/09/2026
   12:40:01.674 +0.684 Blocco attuale salvato come dump n. 6.
   12:40:01.760 +0.769 Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello slot giusto.
   ```
   Codice di uscita 0, 0,77 s. Blocco = dump n. 5, 0 byte diversi. **Tutte e tre le modifiche sono tornate**: `Schema di gioco` 4-2-3-1 con Vásquez in porta (valutazione di squadra 65 come prima dell'uscita), Vásquez primo in `Trattative`, casella della lista dei trasferimenti spuntata. `Programma`, classifica del menu e `Messaggi` come al 23/09, nulla di strano (stessa data: niente classifica vecchia). Nessun blocco del gioco.
5. Salvato nello slot 1 (cursore verificato a schermo; scritto solo `ML00000000`), uscita, ricaricato: **le tre modifiche ci sono ancora**. Blocco ricaricato contro P1: 6 intervalli, 14 byte: i byte del caricamento (`0x1877070`-`0x1877072`), 1 byte di `Messaggi` letti (`0x181F69C`) e 10 byte di una **seconda voce identica nella lista dei trasferimenti** (`0x1819600`-`0x1819637`). Questa seconda voce non viene dal ripristino: la aggiunge il gioco ogni volta che si chiude `Politica trasferimenti` di un giocatore già in lista, anche senza cambiare nulla. Prova: dopo il ricaricamento, aperta e chiusa di nuovo la stessa finestra senza toccare nulla, è comparsa una terza voce (`0x1819638`-`0x181966F`). Con il giocatore non in lista aprire e chiudere la finestra non cambia nulla.
6. Un "avanti" (giorno di partita, `Salta l'incontro`): Parma - AS Roma 1-1, data 26/09. Classifica coerente (AS Roma 8 punti con 4 partite), `Programma`, `Rosa squadra` (Vásquez primo, 33 giocatori) e `Messaggi` (nuove `Trattative` del 26/09) senza nulla di evidentemente rotto. Non salvato.

**Verdetto per la stessa data: funziona, con limiti.** Le modifiche provate stanno tutte nel blocco e il ripristino le riporta, anche dopo salvataggio e ricaricamento. Limiti: una sola prova, in un solo mondo, con tre tipi di modifica (formazione, modulo, lista dei trasferimenti); non provati rinnovi di contratto, acquisti e cessioni conclusi, allenamento, né modifiche nei giorni senza partita; il puntatore a `0x1877070` torna vecchio (sotto).

### Il campo a `0x1877070`

Letture di sola lettura (`ptr.py`, copia in `task8_schermate\`), seconda sessione del gioco (modulo `FL_2027.exe` a `0x140000000`, blocco a `0x7FF4E5610000`):

| Caricamento | Valore (qword a `0x1877070`) | Dove punta | Primo qword all'indirizzo |
|---|---|---|---|
| Frosinone, slot 2 | `0x828A30` | heap privato, `PAGE_READWRITE`, regione `0x828000`+`0x8000` | `0x142A85960` |
| AS Roma, slot 1 | `0x7C5690` | heap privato, regione `0x7C5000`+`0xB000` | `0x142A85960` |
| AS Roma, ricaricato | `0x54A21E40` | heap privato, regione `0x54A21000`+`0xF000` | `0x142A85960` |
| AS Roma, ricaricato dopo il salvataggio | `0x796DC0` | heap privato, regione `0x796000`+`0xA000` | `0x142A85960` |

- `0x1877060`-`0x187706F` e `0x1877078`-`0x187707F` sono sempre zero. Il valore è un **qword** (8 byte): i 4 byte alti sono zero solo perché l'indirizzo sta sotto i 4 GB. È un **puntatore a un oggetto dell'heap**: all'indirizzo c'è sempre come primo qword `0x142A85960` = modulo + `0x2A85960`, cioè la tabella dei metodi di una classe del gioco. Non punta né nel modulo né nel blocco. Nella prima sessione (prima parte della prova) i 6 valori visti, in entrambi i mondi, avevano la stessa forma (`0x049515A0` … `0x70A648A0`, 4 byte alti a zero); lì la regione non è stata controllata.
- **Cambia solo a ogni caricamento.** Fermo durante la navigazione nei menu, le modifiche in `Schema di gioco` e `Trattative`, il salvataggio e un "avanti" (`0x796DC0` prima e dopo l'"avanti" del passo 6).
- **Dopo un caricamento il vecchio indirizzo non contiene più l'oggetto**: `0x828A30` (Frosinone) dopo il caricamento di AS Roma conteneva altro (`19 00 0d c0 …`); `0x7C5690` dopo il ricaricamento conteneva un oggetto di un'altra classe (`0x142B909D0`), poi altri dati ancora. La memoria resta mappata, ma è stata riusata.
- **Dopo il ripristino** (passo 4): il gioco aveva `0x54A21E40` (oggetto vivo), il ripristino ha scritto `0x7C5690` (valore del dump), che a quel punto puntava a memoria riusata (`dd 03 31 21 20 00 9f 08 …`, nessuna tabella dei metodi). Il gioco ha continuato senza problemi visibili per i 2 minuti e 49 secondi successivi: navigazione in `Schema di gioco`, `Trattative`, `Programma`, `Messaggi`, salvataggio, uscita (12:42:50). Il caricamento successivo lo ha riscritto (`0x796DC0`). Stessa cosa nelle due prove con salto di data (2-4 minuti, salvataggio e uscita compresi).
- In tutti i confronti blocco contro blocco attraverso un caricamento (6 confronti, entrambi i mondi, due sessioni) questi sono gli unici byte che il caricamento cambia.
- **Giudizio**: lo strumento dovrebbe tenere i byte attuali del gioco in **`0x1877070`-`0x1877077`** (8 byte, il qword intero) e scrivere il dump solo nel resto: copiare quegli 8 byte dal blocco in memoria nei dati del dump prima della scrittura. Ragioni: è un puntatore che vale solo per il caricamento in cui è nato; quello del dump punta a memoria già riusata; il gioco lo rimette da sé a ogni caricamento, quindi il valore nel file di salvataggio non conta; non porta dati del mondo. Che oggi non abbia causato crash non dice che non li causerà: dipende da quando il gioco usa quel puntatore, e non lo sappiamo. Lo strumento non è stato cambiato; la rilettura di controllo dovrebbe allora confrontare tutto tranne quegli 8 byte.

### Stato finale

- Dopo la prova i file degli slot 1 e 2 contenevano mondi passati da un ripristino (slot 1 AS Roma al 30/09 dopo un "avanti", slot 2 Frosinone al 26/09 con la classifica sbagliata). **A gioco chiuso li ho rimessi dalla copia di DualML `backups\000026`** (identica a `save_prima_2c`), con la data di modifica di prima: slot 1 AS Roma 23/09/2026 `be84f74b…`, slot 2 Frosinone Calcio 23/09/2026 `cd34b707…`. Controllato in un secondo avvio: entrambi si caricano al 23/09 con la classifica coerente. I file dei mondi ripristinati sono conservati per studio in `.superpowers\sdd\2026-11-29-fase2c-sicurezza-passaggio\task8_salvataggi\`.
- Slot 3 (`4e1ed775…`), 4 (`cbc11bbd…`) e 5 (`68e38075…`) mai scritti (sha256 e data invariati).
- Dopo la prova alla stessa data lo slot 1 conteneva AS Roma al 23/09 con le tre modifiche (`40cb1bc0…`, conservato in `task8_salvataggi\`). A gioco chiuso l'ho rimesso di nuovo da `backups\000026`: **slot 1 AS Roma 23/09/2026 `be84f74b…`, slot 2 Frosinone Calcio 23/09/2026 `cd34b707…`** (lo slot 2 non è stato toccato nella prova aggiuntiva). Questo stesso file dello slot 1 si era caricato normalmente alle 12:22 e alle 12:31.
- `predump\`: dump n. 1 (AS Roma 26/09, P1), n. 2 (AS Roma 23/09, preso dallo strumento prima di scrivere), n. 3 (Frosinone 26/09, P1), n. 4 (Frosinone 23/09, preso dallo strumento), n. 5 (AS Roma 23/09 con le tre modifiche, P1 della prova alla stessa data), n. 6 (AS Roma 23/09 senza modifiche, preso dallo strumento).
- Gioco chiuso con `WM_CLOSE` dal menu principale dopo entrambe le parti, osservatore e `awake.py` fermati.
- Dopo la prova (29/11/2026): lo strumento conserva gli 8 byte a `0x1877070` e avvisa se le date sono diverse (commit e1b5860 e 83fcbaa). Riprovato sul gioco vero nella prova finale (codice `2b75880`, sotto, punto H): ripristino alla stessa data nel mondo Frosinone, memoria uguale al dump tranne `0x1877070`-`0x1877073`, rimasti al valore che il gioco aveva prima del ripristino (`0x4B7E3B80`; nel dump `0x6CF945C0`; `0x1877074`-`0x1877077` a zero in entrambi); modifica tornata, salvata e ancora presente dopo il ricaricamento; avviso `ATTENZIONE: le date sono diverse. …` visto con un dump di un'altra data e risposta `no`.

## Prova finale della fase 2c (29/11/2026)

Piano 2c, Task 9, codice `2b75880` (ramo `fase2c-sicurezza-passaggio`), 13:02-13:57. Un solo avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash, nessun blocco). DualML avviato una volta, chiuso e riaperto una volta per il punto F. Pulsanti e casella premuti con clic veri. Misure (scratchpad, sola lettura): osservatore con `dualml.monitor.Monitor` (stato, mondo, data, segnale del menu `ready`/`on_advance`/`clear`, file della cartella dei salvataggi, di `predump\`, `dualml.json`, `stato.json`, `auto.lock`; circa 5 letture al secondo); registro di ogni tasto con ora e finestra in primo piano (hook di tastiera); lettura a schermo ogni 0,1 s del testo di `Esegui passaggio` e `Ferma` (attivo o spento), della riga accanto ai pulsanti, della casella e della riga delle schede del gioco (confronto con un'immagine di riferimento per club); schermate intere ogni 1,5-3 s. I tempi del "pronto" sotto sono quelli dell'osservatore: DualML legge una volta al secondo e può vederlo fino a 1 s dopo.

Stato di partenza: slot 1 AS Roma 23/09/2026 (`be84f74b…`, 02:19:32), slot 2 Frosinone Calcio 23/09/2026 (`cd34b707…`, 02:25:52), slot 3 `4e1ed775…` (28/11 23:12:46), slot 4 `cbc11bbd…` (10:21:56), slot 5 `68e38075…` (00:28:37). `dualml.json` senza la voce `always_save` (scritto dalla versione di prima): letto con la casella spenta. `predump\`: dump n. 1-6 della prova del ripristino.

| Punto | Esito | In breve |
|---|---|---|
| A. Suite | riuscito | `Ran 874 tests in 37.933s`, `OK` |
| B. 6 passaggi alternati con "avanti" | riuscito, con riserva sui tempi | 6 su 6 completati; pulsante mai attivo prima del ritorno della riga delle schede; attivo 3,4-8,0 s dopo la riga (non "entro 3 s") |
| C. Cursore su un'altra scheda | riuscito | spento con `Porta il cursore su «Avanzamento».`; di nuovo su «Avanzamento»: attivo 1,0 s dopo il tasto |
| D. Sottomenu aperto (`Sistema` e `Avanzamento`) | riuscito, con riserva | spento con `Attendo il menu della Master League…`; clic vero sul pulsante spento: nulla; chiuso il sottomenu: attivo 4,2-4,6 s dopo l'Esc. Riserva: il pulsante resta attivo fino a 1,1 s dopo l'apertura del sottomenu (vedi anomalia 1) |
| E. Dump | riuscito | 11 avvii, 11 dump (n. 7-17), riga `Dump n. N salvato: …` ogni volta; dal clic ai file 0,30-0,56 s; alla fine restano 10 dump (n. 9-18) |
| F. Opzione `Salva sempre prima di uscire` | riuscito | spenta: `…esco senza salvare…`, 47,49 s, slot 2 invariato; accesa: `…salvo, poi carico l'altro mondo.`, 84,35 s, slot 2 riscritto, salvataggio riconosciuto e passaggio completato; resta dopo chiusura e riapertura; disattivata durante il passaggio; spenta alla fine |
| G. `Ferma` | riuscito, ma riga di registro diversa | 2 prove: fermo dopo 3 tasti, nessun tasto dopo, pulsanti come prima; il registro dice `Passaggio automatico fermato: il gioco non è in primo piano.` e non `…premuto «Ferma».` |
| H. Ripristino | riuscito | stessa data (Frosinone, cambio di modulo): memoria = dump tranne gli 8 byte del puntatore, rimasti quelli del gioco; modifica a schermo, salvata, ancora presente dopo il ricaricamento. Date diverse con `no`: riga `ATTENZIONE` prima della domanda, `Annullato.`, memoria invariata |
| I. Stato finale | riuscito | slot 1 e 2 uguali a `last_good` di `stato.json` e alla finestra; slot 3, 4, 5 invariati (sha256 e data); nessun file `ML…` nuovo |

Non provocabili oggi, quindi non provati: il ripiego "menu non riconosciuto" (servono contatori che il gioco non mostra a queste date: (130, 57) è stato visto anche oggi su tutte le date dal 23/09 al 17/10/2026, in entrambi i mondi); un dump che non riesce.

### B. Sei passaggi alternati

Tutti partiti dal consiglio di salvataggio (`Passaggio a … : salva nello slot N.`), ciascuno dopo un "avanti" (giorno di partita: `Salta l'incontro`, poi Invio su risultati e `Classifica`). "Tasto" è l'ultimo Invio dell'"avanti" (quello che chiude `Classifica`); "riga" è il ritorno della riga delle schede sullo schermo (confronto d'immagine, controllato sulle schermate); "pronto" è il primo `ready = sì` dell'osservatore.

| # | "Avanti" | Tasto → riga | Riga → pronto | Riga → pulsante attivo | Passaggio | Durata dal clic | Tasti |
|---|---|---|---|---|---|---|---|
| 1 | AS Roma 23→26/09 (Parma 0-2) | 6,2 s | 3,0 s | 6,8 s | Roma → Frosinone | 83,85 s | 63 |
| 2 | Frosinone 23→26/09 (Monza 0-3) | 5,8-7,4 s (tra due schermate) | 1,9-3,5 s | 6,4-8,0 s | Frosinone → Roma | 83,52 s | 63 |
| 3 | AS Roma 26→30/09 (Juventus 2-0) | 6,6 s | 0,9 s | 3,4 s | Roma → Frosinone | 84,81 s | 63 |
| 4 | Frosinone 26/09→03/10 (Cagliari 1-1) | 7,7 s | 3,3 s | 7,0 s | Frosinone → Roma | 84,31 s | 63 |
| — | AS Roma 30/09→03/10 (Champions League, Fenerbahçe 0-2) | 6,0 s | 3,1 s | — | nessuno: stessa data dei due mondi, consiglio `Gioca con AS Roma.`, pulsante giustamente spento | — | — |
| 5 | AS Roma 03→14/10 (Como 0-0) | 8,9 s | 1,4 s | 4,1 s | Roma → Frosinone | 84,09 s | 63 |
| 6 | Frosinone 03→17/10 (Parma 1-0) | 7,9 s | -0,1 s | 4,2 s | Frosinone → Roma | 84,36 s | 63 |

- **Pulsante mai attivo prima della riga** (7 "avanti" su 7). Il ritardo tra riga e pulsante è la somma di: schermata ancora in preparazione dopo il ritorno della riga (immagine al centro in caricamento; il segnale dice "non pronto" per 0-3,5 s, come in "Segnale del menu", contatori diversi da (130, 57) subito dopo il ritorno), i 3 s di "pronto" continuo, la lettura di DualML una volta al secondo. Misurato dal "pronto" dell'osservatore al pulsante: 2,5-4,5 s. Quindi "attivo entro circa 3 s dal ritorno del menu" vale solo se per "menu" si intende il menu pronto; dal ritorno della riga a schermo sono 3,4-8,0 s.
- **Righe accanto ai pulsanti** durante le scene: `Attendo il menu della Master League…` per quasi tutto il tempo; `Attendo che il gioco sia fermo…` per 1,1-1,4 s nelle schermate di caricamento (segnale "sconosciuto") e per circa 3,3 s dopo il primo "pronto". Nessuna riga quando il pulsante è attivo.
- **Nessuna scena lunga** in questa prova: il tempo massimo tra tasto e riga è stato 8,9 s. Le scene fino a 38 s viste nella fase 2b non si sono ripresentate e non sono state riprovate. In tutte le schermate di caricamento, calendario, risultati e `Classifica` il segnale è stato "non pronto" o "sconosciuto", mai "pronto".
- **Passaggi**: registro `Dump n. N salvato: …` → `Passaggio automatico avviato.` → `Copia automatica n. N` → `Salvataggio rilevato: …` → consigli → `Passaggio automatico completato.` (letto sulle schermate). File `ML…` visto 0,31-0,64 s dopo l'Invio di conferma (l'osservatore legge ogni 0,2-0,4 s), Esc di uscita 6,00-6,11 s dopo. Primo tasto 2,85-3,14 s dopo il clic (comprende il dump). Durata dal clic alla fine 83,52-84,81 s (dal momento in cui `Ferma` si attiva: 83,0-84,2 s; nella fase 2b 82,3-83,2 s). `auto.lock` presente solo durante ogni passaggio.

### C e D. Cursore su un'altra scheda, sottomenu aperto

- **C** (AS Roma 26/09, consiglio di salvataggio): "destra" su `Gestione squadra` → pulsante spento 1,2 s dopo il tasto, riga `Porta il cursore su «Avanzamento».`; "sinistra" → attivo 1,0 s dopo. Il "pronto" non si era mai interrotto (`on_advance` = no, `ready` = sì), quindi i 3 s erano già passati: l'attesa riparte solo quando cambia `ready`. Stessa riga vista dopo i due `Ferma` del punto G (cursore su `Ufficio allenatore`).
- **D1, sottomenu di `Sistema`** (il caso D3 della fase 2b): riga `Attendo il menu della Master League…`, pulsante spento. Clic vero sul pulsante spento (13:13:34): nessuna riga nel registro, nessun tasto, nessun file cambiato nella cartella dei salvataggi, nessun dump. Esc → menu pronto 0,5 s dopo, cursore su `Sistema` (riga `Porta il cursore…`); "destra" → attivo 4,6 s dopo l'Esc, 4,1 s dopo il "pronto".
- **D2, sottomenu di `Avanzamento`** (giorno di partita: `Prossima partita` … `Salta l'incontro`), cursore della riga su «Avanzamento»: dopo l'Invio il pulsante è rimasto **attivo ancora 1,1 s** (lettura di DualML una volta al secondo), poi spento con `Attendo il menu della Master League…`. Clic vero sul pulsante spento: nulla, come sopra. Esc → attivo 4,2 s dopo.
- Nessun file `ML…` cambiato durante C e D.

### E. Dump

| N. | Mondo e data | Avvio | Dal clic ai file |
|---|---|---|---|
| 7 | AS Roma 26/09 | passaggio 1 | 0,41 s |
| 8 | Frosinone 26/09 | passaggio 2 | 0,47 s |
| 9 | AS Roma 30/09 | G, prima prova (`Ferma`) | 0,53 s |
| 10 | AS Roma 30/09 | G, seconda prova (`Ferma`) | 0,37 s |
| 11 | AS Roma 30/09 | passaggio 3; cancellato il n. 1 | 0,34 s |
| 12 | Frosinone 03/10 | passaggio 4; cancellato il n. 2 | 0,56 s |
| 13 | AS Roma 14/10 | passaggio 5; cancellato il n. 3 | 0,40 s |
| 14 | Frosinone 17/10 | passaggio 6; cancellato il n. 4 | 0,44 s |
| 15 | Frosinone 17/10 | F, opzione accesa; cancellato il n. 5 | 0,52 s |
| 16 | Frosinone 17/10, con il cambio di modulo | avvio da pulsante attivo per errore (anomalia 1); cancellato il n. 6 | 0,30 s |
| 17 | Frosinone 17/10, con il cambio di modulo | F, opzione spenta (dump usato nel punto H); cancellato il n. 7 | 0,44 s |
| 18 | Frosinone 17/10, senza il cambio | preso da `restoredump` prima di scrivere; cancellato il n. 8 | — |

La riga `Salvo il dump…` compare 0,23-0,32 s dopo il clic. Il più vecchio sparisce entro 0,2 s dalla comparsa del nuovo. Dopo l'undicesimo dump di questa prova (n. 17) e quello dello strumento (n. 18): esattamente 10 dump, n. 9-18.

### F. Opzione `Salva sempre prima di uscire`

- **Spenta** (dualml.json `"always_save": false`): Frosinone 17/10 caricato a mano, consiglio `Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).`. Registro `Dump n. 17 salvato: Frosinone Calcio al 17/10/2026.` / `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.` / … / `Passaggio automatico completato.`. 30 tasti (3 di uscita, 27 di caricamento dello slot 1), 47,49 s. Slot 2 invariato (`acb4fd5d…`, nessuna scrittura).
- **Accesa**: stesso punto di partenza (Frosinone 17/10, salvato, nessuna modifica). Registro `Dump n. 15 salvato: Frosinone Calcio al 17/10/2026.` / `Passaggio automatico avviato: salvo, poi carico l'altro mondo.` / `Copia automatica n. 33` / `Salvataggio rilevato: Frosinone Calcio al 17/10/2026 nello slot 2.` / `Consiglio: Carica lo slot 1 (AS Roma).` / `Consiglio: Gioca con AS Roma.` / `Passaggio automatico completato.`. 63 tasti, 84,35 s. **Prima prova sul gioco vero della "prova del salvataggio" alla stessa data: riuscita.** Invio di conferma 13:41:41,032; `ML00000001` riscritto 13:41:41,410 (+0,38 s), sha256 da `5b0bfd21…` a `acb4fd5d…` (stesso contenuto di gioco, file diverso); Esc di uscita 13:41:47,034 (+6,0 s, `POST_SAVE_WAIT`). Nessun fermo per `il salvataggio non è arrivato`.
- La scelta si salva subito: `dualml.json` riceve `"always_save": true` al clic. DualML chiuso con il pulsante di chiusura e riaperto: casella ancora accesa. Durante il passaggio la casella è grigia (disattivata), letta a schermo e sulle schermate. Spenta di nuovo prima del passaggio da spenta; `"always_save": false` alla fine.

### G. `Ferma`

Due prove, AS Roma 30/09, consiglio di salvataggio, clic vero su `Ferma` 4,6 e 4,9 s dopo il clic su `Esegui passaggio`. Ogni volta: 3 "destra" inviati (il terzo 0,1-0,6 s prima del clic su `Ferma`), nessun tasto dopo, `Ferma` spento e `auto.lock` tolto entro 0,5 s, cursore del gioco rimasto su `Ufficio allenatore` (riportato a mano su «Avanzamento»), passaggio successivo regolare. **Il registro ha detto entrambe le volte `Passaggio automatico fermato: il gioco non è in primo piano.`**, non `Passaggio automatico fermato: premuto «Ferma».` come nella fase 2b. Spiegazione probabile, non verificata nel codice: il clic vero su DualML le toglie il primo piano già alla pressione del tasto del mouse, il motore controlla il primo piano a ogni giro (100 ms) e si ferma prima che il pulsante agisca al rilascio. L'effetto per l'utente è lo stesso (fermo, nessun altro tasto); cambia solo la frase.

### H. Ripristino (strumento con gli 8 byte conservati)

- **Date diverse, risposta `no`** (AS Roma caricata al 23/09, dump n. 1 = AS Roma al 26/09, senza `--si`):

  ```
  Nel gioco: AS Roma al 23/09/2026
  Nel dump:  AS Roma al 26/09/2026
  ATTENZIONE: le date sono diverse. Dopo il ripristino la classifica resterà quella della data caricata nel gioco fino al prossimo «avanti».
  Scrivi ripristina per scrivere il dump nel gioco: Annullato.
  ```
  Codice di uscita 1. Blocco prima e dopo: sha256 `0d8dd6fe…` uguale; nessun dump nuovo.
- **Stessa data** (caso d'uso dell'utente): Frosinone 17/10 caricato dallo slot 2 (blocco S0); `Gestione squadra` → `Schema di gioco` → `Tattiche predefinite` → `Cambio formazione`: da 4-3-3 a 4-2-3-1 (valutazione da 67 a 63); nel blocco 61 byte tra `0xCB7BAB` e `0xCB7C04`. Passaggio da "carica" con l'opzione spenta: dump n. 17, uscita senza salvare (il cambio è perso nel gioco). Slot 2 ricaricato: blocco = S0 tranne 4 byte a `0x1877070` (caricamento), modulo 4-3-3. Poi:

  ```
  start 13:51:44.667
  Nel gioco: Frosinone Calcio al 17/10/2026
  Nel dump:  Frosinone Calcio al 17/10/2026
  Blocco attuale salvato come dump n. 18.
  Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello slot giusto.
  exit=0 end 13:51:45.830
  ```
  Durata 1,16 s (avvio di Python compreso). Controllo di sola lettura subito dopo: memoria contro dump n. 17, **un solo intervallo diverso, `0x1877070`-`0x1877073`**; il qword a `0x1877070` vale `0x4B7E3B80`, uguale al valore del gioco prima del ripristino (nel dump `0x6CF945C0`); `0x1877074`-`0x1877077` a zero in entrambi. `Schema di gioco`: 4-2-3-1, valutazione 63. Poi 3 minuti nei menu (`Schema di gioco`, `Programma`, `Messaggi` letti, `Database` → competizioni), salvataggio a mano nello slot 2 (cursore e finestra "Vuoi sovrascrivere questi dati?" controllati a schermo; scritti solo `ML00000001`, `GRAPHICS000000`, `SYSTEM00000000`; DualML: `Copia automatica n. 34`, `Salvataggio rilevato: Frosinone Calcio al 17/10/2026 nello slot 2.`), uscita, ricaricamento: **4-2-3-1 ancora presente**; blocco contro dump n. 17: 6 byte (3 di `Messaggi` letti, `0x181F64C`, `0x181F73C`, `0x181F78C`; 3 del puntatore, `0x1877071`-`0x1877073`). Nessun blocco del gioco. Nessun "avanti" dopo il ripristino in questa prova.

### I. Stato finale

- Slot 1 AS Roma 14/10/2026 `3472b8e9…` (13:34:30), slot 2 Frosinone Calcio 17/10/2026 `0cd8e3f6…` (13:54:58, con il modulo 4-2-3-1 rimesso dal ripristino): uguali a `last_good` di `stato.json`; la finestra mostra `Master: AS Roma — slot 1 — salvata al 14/10/2026` e `Slave: Frosinone Calcio — slot 2 — salvata al 17/10/2026`. Il mondo da giocare è AS Roma.
- Slot 3 (`4e1ed775…`, 28/11 23:12:46), 4 (`cbc11bbd…`, 10:21:56) e 5 (`68e38075…`, 00:28:37) invariati, data compresa. Nessun file `ML…` nuovo. Nessuna riga `ATTENZIONE` né fermo per slot fuori coppia.
- `predump\`: dump n. 9-18. `dualml.json`: `"always_save": false`. Copie di sicurezza fino alla n. 34.
- Gioco chiuso con `WM_CLOSE` dal menu principale (13:57); DualML chiuso con il pulsante di chiusura; osservatori e `awake.py` fermati.

### Anomalie

1. **Pulsante attivo per un momento nei cambi di schermata dentro i menu.** Nei punti in cui si passa da una schermata all'altra (entrando o uscendo da `Schema di gioco`, `Cambio formazione`, tornando alla riga con il cursore su `Gestione squadra`) il lettore del menu dà "sconosciuto" per 0,5-1,6 s (il selettore tenuto sparisce e la nuova ricerca aspetta il suo turno di 2 s). Con `ready` sconosciuto la finestra applica l'attesa di ripiego di 45 s, che però conta dall'ultimo cambio di stato o di consiglio (il caricamento, minuti prima) ed è già passata: il pulsante si attiva subito. Visto 3 volte a mano (13:44:50, 2,5 s; 13:45:15, 1,4 s; 13:45:18, 2,5 s, quest'ultima con la riga a schermo e il cursore su `Gestione squadra`) e riprodotto apposta: alle 13:48:18 un Esc da `Schema di gioco`, pulsante attivo dopo 0,55 s, clic vero 0,5 s dopo. Il passaggio è partito: `Dump n. 16 salvato: Frosinone Calcio al 17/10/2026.`, `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.`. **Il controllo del motore prima del primo tasto lo ha trattenuto**: al momento dei tasti il segnale diceva `ready` = sì, `on_advance` = no; nessun tasto inviato; dopo 30 s `Passaggio automatico fermato: il menu del gioco non è pronto. Controlla il gioco e continua a mano.`; nessun file cambiato. Stessa natura, ma più breve: dopo l'apertura di un sottomenu il pulsante resta attivo fino alla lettura successiva di DualML (1,1 s nel punto D2). Da decidere: la finestra promette ("si attiva solo quando…") più di quanto fa; la protezione effettiva in questi casi è il controllo del motore, che non scatta se in quel momento il segnale è di nuovo "sconosciuto".
2. **"Non pronto" per almeno 44 s con la riga a schermo.** Uscendo da `Schema di gioco` (13:45:17, Esc da `Tattiche predefinite` e poi dalla schermata principale) e portando il cursore su «Avanzamento» (13:45:31), il segnale è rimasto `ready` = no fino alle 13:46:15, quando sono rientrato in `Gestione squadra`: pulsante spento con `Attendo il menu della Master League…`. La riga delle schede era a schermo (confronto d'immagine), ma in quel periodo non ho fatto schermate intere. Alle 13:48:18, uscendo di nuovo dallo stesso menu, il menu è stato riconosciuto subito. Causa non cercata (contatori diversi da (130, 57)?). È un errore nel verso sicuro, ma supera i 3 s tollerati dal criterio della spec §4.1.
3. **`Ferma`**: riga di registro `il gioco non è in primo piano` invece di `premuto «Ferma»` (punto G).
4. **Tempi del pulsante dopo "avanti"**: 3,4-8,0 s dal ritorno della riga a schermo, non "entro circa 3 s" (punto B).
5. Durata dei passaggi completi circa 1 s più lunga che nella fase 2b (83,5-84,8 s dal clic, dump compreso).


### Riprova dopo la correzione (Task 10)

Codice `18d4162` (ramo `fase2c-sicurezza-passaggio`), 29/11/2026, 14:15-15:03. Un solo avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash, nessun blocco); DualML avviato una volta e chiuso alla fine con il pulsante di chiusura. Pulsanti premuti con clic veri. Misure (scratchpad, sola lettura): un secondo lettore del menu con lo stesso codice di DualML (`dualml.menustate.MenuReader`) e i suoi campi grezzi (c1, c2, selettori tenuti con indicatore e indice), più il testo di `Esegui passaggio` e la riga accanto letti a schermo, tutto nella stessa riga di registro; una ricerca completa dei selettori ogni 1,2-1,6 s con la ricetta di `tools\menuprobe.py` ma senza il filtro sulla testa del blocco (testa, indicatore e indice di ognuno); registro dei tasti; osservatore di stati e file come nella prova finale. Frequenza del registro: nelle prime quattro serie di A in media 7,9-8,5 letture al secondo (intervallo mediano 0,10 s, il 95% sotto 0,17-0,38 s); nell'ultima serie di A (10 giri) 11,9 al secondo. Il lettore di prova non legge negli stessi istanti di DualML (una lettura al secondo): i tempi del lato DualML sono presi dalla riga accanto ai pulsanti, che cambia alla lettura di DualML.

Stato di partenza: slot 1 AS Roma 14/10/2026 (`3472b8e9…`), slot 2 Frosinone Calcio 17/10/2026 (`0cd8e3f6…`), slot 3, 4 e 5 come alla fine della prova finale; `predump\` con i dump n. 9-18; opzione `Salva sempre prima di uscire` spenta. A, B e C con Frosinone caricato a mano (consiglio `Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).`, pulsante attivo); l'ultima serie di A con Frosinone al 24/10 (consiglio di salvataggio).

| Punto | Esito | In breve |
|---|---|---|
| A. Cambi di schermata | riuscito | 49 entrate e uscite da `Schema di gioco` (2 passando da `Cambio formazione`): lettura sconosciuta per 0,75-2,57 s a ogni cambio; pulsante mai attivo in quei momenti; di nuovo attivo 2,9-3,5 s dopo il primo "pronto" di DualML |
| B. Clic nel buco | riuscito | 30 clic veri in 3 prove (alla prima lettura sconosciuta dopo l'Esc, al ritorno della riga, fino a 2,1 s dopo "sinistra"): nessun passaggio, nessuna riga nel registro, nessun dump, nessun tasto; `catch.py` della prova finale: pulsante mai attivo in 6 giri |
| C. Sottomenu di `Sistema` | riuscito, il limite resta | il pulsante resta attivo fino a circa 1 s dopo l'apertura (0,94 s nella misura senza clic); clic a +0,35 s: passaggio avviato (dump n. 19), nessun tasto, fermo dopo 30 s con il messaggio del menu; clic a +0,20 e +0,75 s: nulla |
| D. Passaggi normali | riuscito | da "carica" (Frosinone → AS Roma) 47,38 s, 30 tasti; da "salva" (AS Roma → Frosinone) 85,58 s, 63 tasti; un terzo in più da "salva" (Frosinone → AS Roma) 85,56 s, 63 tasti |
| E. "Non pronto" lungo | ripresentato, causa vista | 2 volte su 53 uscite da `Schema di gioco` (circa 41 s ciascuna) e per 4 minuti dopo il caricamento: la testa del blocco dell'unico selettore della riga vale `0xB2` o `0xC2`, il filtro la scarta, nessun selettore, quindi "non pronto" |
| F. Stato finale | riuscito | slot 1 AS Roma 20/10, slot 2 Frosinone Calcio 24/10, uguali a `last_good` e alla finestra; slot 3, 4, 5 invariati (sha256 e data); nessun file `ML…` nuovo |

Imprevisto, da decidere: il ripiego "menu non riconosciuto" ha attivato il pulsante durante una conferenza stampa dopo "avanti" (vedi D).

#### A. Entrate e uscite da `Schema di gioco`

Giro automatico, dalla riga con il cursore su «Avanzamento» e il pulsante attivo: "destra", Invio, Invio (`Schema di gioco`), 3 s, Esc (torna la riga con il cursore su `Gestione squadra`), "sinistra". Prima di ogni Invio una ricerca di sola lettura controlla il cursore. 47 giri in 5 serie (3, 12, 10, 12, 10), più 2 giri a mano passando da `Tattiche predefinite` → `Cambio formazione` (Esc senza scegliere: modulo invariato).

- 45 giri su 47 con la riga riconosciuta: lettura sconosciuta più lunga del giro 0,75-2,57 s; dall'Esc al ritorno dei contatori 130/57: 1,02-1,44 s; dal primo "pronto" di DualML (riga `Porta il cursore su «Avanzamento».`) al pulsante attivo: 2,93-3,49 s (il 2,93 sta dentro il passo di campionamento); dal ritorno della riga al pulsante attivo: 3,22-4,08 s; da "sinistra" al pulsante attivo: 2,43-3,21 s.
- In nessun giro il pulsante si è acceso durante la lettura sconosciuta del cambio di schermata, né con il cursore su `Gestione squadra` né dopo "sinistra"; tra il primo "pronto" di DualML e l'accensione la riga accanto non è mai tornata ad `Attendo il menu della Master League…`. Durante gli "sconosciuto" di DualML la riga accanto diceva `Attendo che il gioco sia fermo…`.
- I 2 giri senza pulsante sono il punto E.
- `Cambio formazione`: 2 giri, sconosciuto fino a circa 1,8 s, pulsante spento; nel secondo attivo 3,18 s dopo il primo "pronto" di DualML.
- Una discesa di c2 a 10 per un solo campione (14:33:50,7, 0,47 s prima di un'accensione) non vista da DualML: è la discesa già descritta in "Segnale del menu".
- **Pulsante "a scatti" sul menu fermo** (14:55-14:57, Frosinone 24/10): con un certo selettore della riga la testa del blocco passa da `0xB3` a `0xB2` per 5-17 ms ogni 0,13-0,26 s (letta circa 180 volte al secondo per 30 s: 429 cambi). Ogni lettura che cade in quel momento scarta il selettore e il lettore resta "sconosciuto" fino alla ricerca successiva (fino a 2 s). DualML ci è caduto 3 volte in 3 minuti: pulsante spento con `Attendo che il gioco sia fermo…` per 4,8-6,9 s e riacceso dopo 3 s di "pronto". Il lettore di prova, che legge 10 volte al secondo, ci cadeva molto più spesso: in quei minuti ha letto "sconosciuto" anche mentre il pulsante era attivo (2 giri, 23 campioni), in istanti diversi da quelli di DualML; con il pulsante attivo la riga accanto era vuota, cosa che con questa correzione succede solo dopo 3 s di "pronto" (o dopo 45 s di sole letture sconosciute).

#### B. Clic nel buco

- 3 prove (14:35:38-14:36:30): dopo 3 s in `Schema di gioco`, Esc; clic vero su `Esegui passaggio` alla prima lettura sconosciuta (0,1 s dopo l'Esc, contatori 75/24) e al ritorno dei contatori 130/57 (1,01-1,02 s dopo, lettura ancora sconosciuta, cursore su `Gestione squadra`); poi "sinistra" e 8 clic da 0 a 2,11 s dopo (lettura "pronto" da meno di 3 s). In tutti i 30 clic il pulsante era spento. Nessuna riga nel registro, nessun dump nuovo, nessun `auto.lock`, nel registro dei tasti solo i 15 tasti della prova. Pulsante attivo 6 s dopo ogni prova.
- `catch.py` della prova finale (14:37:00-14:37:41): Esc da `Schema di gioco`, poi Invio ed Esc sul sottomenu di `Gestione squadra`, 6 giri con 5 s di osservazione: pulsante mai visto attivo, nessun clic (nella prova finale lo aveva preso 0,55 s dopo l'Esc).

#### C. Sottomenu di `Sistema`

"Sinistra" e Invio a 0,13 s di distanza dalla riga con il pulsante attivo: il sottomenu si apre (contatori 137/67) prima che DualML legga il cursore spostato.

- Senza clic (14:38:46): pulsante attivo fino a +0,94 s dall'Invio, poi spento con `Attendo il menu della Master League…`.
- Prova 1 (14:39:06), clic a +0,35 s con il pulsante attivo: `Dump n. 19 salvato: Frosinone Calcio al 17/10/2026.` / `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.` / dopo 30,0 s (`auto.lock` dalle 14:39:06,97 alle 14:39:37,01) `Passaggio automatico fermato: il menu del gioco non è pronto. Controlla il gioco e continua a mano.`. Nessun tasto inviato da DualML (registro dei tasti), nessun file cambiato nella cartella dei salvataggi. Sottomenu lasciato aperto per tutta la prova.
- Prova 2 (14:40:18), clic a +0,75 s, pulsante attivo nel campione appena prima: nulla (nessuna riga, nessun dump); spento nel campione dopo (+1,16 s). Prova 3 (14:41:25), clic a +0,20 s: nulla; spento a +0,51 s. Probabile, non verificato: il pulsante si è spento tra la pressione e il rilascio del tasto del mouse.
- Quindi il limite resta: dopo l'apertura di un sottomenu il pulsante resta attivo fino alla lettura successiva di DualML (fino a circa 1 s); in quel caso il passaggio parte e salva il dump, e il controllo prima del primo tasto lo trattiene.

#### D. Passaggi normali (opzione spenta)

| # | Partenza | Consiglio alla partenza | Durata dal clic | Tasti | Primo tasto | Tempi |
|---|---|---|---|---|---|---|
| 1 | Frosinone 17/10, "carica" | `Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).` | 47,38 s | 30 | 2,91 s dopo il clic | primo tasto di caricamento 4,00 s dopo l'Invio di uscita |
| 2 | AS Roma 20/10, "salva" | `Passaggio a Frosinone Calcio: salva nello slot 1.` | 85,58 s | 63 | 2,77 s | `ML00000000` scritto 0,23 s dopo l'Invio di conferma; Esc 6,09 s dopo; primo tasto di caricamento 4,05 s dopo l'uscita |
| 3 (in più) | Frosinone 24/10, "salva" | `Passaggio a AS Roma: salva nello slot 2.` | 85,56 s | 63 | 2,92 s | `ML00000001` scritto 0,24 s dopo l'Invio di conferma; Esc 6,10 s dopo; primo tasto di caricamento 4,11 s dopo l'uscita |

Tutti i tasti alla finestra del gioco. Registro (letto sulle schermate):

- 1: `Dump n. 20 salvato: Frosinone Calcio al 17/10/2026.` / `Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.` / `Consiglio: Carica lo slot 1 (AS Roma).` / `Consiglio: Gioca con AS Roma.` / `Passaggio automatico completato.`
- 2: `Dump n. 21 salvato: AS Roma al 20/10/2026.` / `Passaggio automatico avviato.` / `Copia automatica n. 35` / `Salvataggio rilevato: AS Roma al 20/10/2026 nello slot 1.` / `Consiglio: Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).` / `Consiglio: Carica lo slot 2 (Frosinone Calcio).` / `Consiglio: Gioca con Frosinone Calcio.` / `Passaggio automatico completato.`
- 3: `Dump n. 22 salvato: Frosinone Calcio al 24/10/2026.` / `Passaggio automatico avviato.` / `Copia automatica n. 36` / `Salvataggio rilevato: Frosinone Calcio al 24/10/2026 nello slot 2.` / `Consiglio: Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).` / `Consiglio: Carica lo slot 1 (AS Roma).` / `Consiglio: Gioca con AS Roma.` / `Passaggio automatico completato.`

"Avanti" tra i passaggi (tutti giorni di partita, `Salta l'incontro`):

- AS Roma 14→17/10 (Champions League, FC Midtjylland 0-2 AS Roma): stessa data dei due mondi, consiglio `Gioca con AS Roma.`, pulsante giustamente spento; dall'ultimo Invio al "pronto" 28 s (schermata di caricamento).
- AS Roma 17→20/10 (Coppa Italia, AS Roma 1-0 FC Südtirol), con conferenza stampa: riga delle schede alle 14:48:34,05, pulsante attivo alle 14:48:39,0 (4,95 s dopo la riga, 3,5 s dopo il primo "pronto" del lettore di prova).
- Frosinone 17→24/10 (Coppa Italia, Frosinone 0-2 Torino): dall'ultimo Invio alla riga 7,8 s, dalla riga al "pronto" 3,1 s, dalla riga al pulsante 6,4 s.

**Ripiego "menu non riconosciuto" durante la conferenza stampa.** Nell'"avanti" 17→20/10 la data è cambiata alle 14:47:21,4; poi conferenza stampa (domanda con tre risposte, poi la risposta dell'allenatore), contatori 39/17 e un selettore (indicatore 0, indice 0). Il menu non era ancora stato riconosciuto a quella data, quindi dopo 45 s senza cambiamenti è scattato il ripiego: alle 14:48:07,8 il pulsante si è attivato con `Menu non riconosciuto: premi solo dal menu della Master League, con il cursore su «Avanzamento» e senza sottomenu aperti.` ed è rimasto attivo circa 26 s, finché la scena non è finita (14:48:33,5). Non è stato premuto. Un clic in quel momento avrebbe fatto partire il passaggio senza il controllo di `ready` (restano cursore e sottomenu, entrambi sconosciuti in quella scena): tasti alla cieca nella conferenza stampa.

#### E. "Non pronto" lungo con la riga a schermo

| Quando | Durata | c1 / c2 | Selettori trovati senza filtro (testa; indicatore, indice) | Lettura |
|---|---|---|---|---|
| Dopo il caricamento di Frosinone (14:18-14:23) | 24 s ogni 32,0 s | 130 / 57 | 1: `0xC3` per 8 s, `0xC2` per 24 s; 0, 0 | "pronto" solo con `0xC3`: pulsante attivo 3,5-4,7 s ogni 32 s |
| Uscita da `Schema di gioco` 14:29:05 | 41 s (fino al giro dopo) | 130 / 57 | 1: `0xB2`; 0, 1 poi 0, 0 | "non pronto", `Attendo il menu della Master League…` |
| Uscita da `Schema di gioco` 14:32:58 | 41 s (fino al giro dopo) | 130 / 57 | 1: `0xB2`; 0, 0 | come sopra; schermata con la riga a schermo e il cursore su «Avanzamento» |

- Criterio che non torna: "un solo selettore vivo". Contatori (130, 57), indicatore 0 e indice 0-1 sono giusti, ma la ricerca scarta l'unico selettore della riga perché la testa del blocco finisce con 2 invece che con 3 (filtro `(h & 0xF) == 3`): zero selettori, quindi "non pronto". Lo stesso valore, per pochi millesimi di secondo, dà il pulsante "a scatti" visto in A.
- Dopo il caricamento, in 2 cicli `0xC3` coincideva con la prima notizia del riquadro al centro del menu e `0xC2` con la seconda; alle 14:32:58 la testa era `0xB2` con la prima notizia a schermo: un legame con le notizie non è dimostrato.
- Entrare in un menu qualsiasi e uscirne crea un nuovo selettore della riga e fa tornare il pulsante (nei 47 giri automatici la testa letta subito dopo l'uscita era `0xB3` 43 volte, `0xC3` 2, `0xB2` 2).
- Uscite da `Schema di gioco` in tutto: 53 (47 giri automatici, 3 di B, 1 di `catch.py`, 2 da `Cambio formazione`).

#### F. Stato finale

- Slot 1 AS Roma 20/10/2026 `3bf0ca25…` (14:49:31), slot 2 Frosinone Calcio 24/10/2026 `1ca22d3c…` (15:00:46): uguali a `last_good` di `stato.json`; la finestra mostrava `Master: AS Roma — slot 1 — salvata al 20/10/2026` e `Slave: Frosinone Calcio — slot 2 — salvata al 24/10/2026`. Il mondo da giocare è AS Roma.
- Slot 3 (`4e1ed775…`), 4 (`cbc11bbd…`) e 5 (`68e38075…`) invariati, data compresa. Nessun file `ML…` nuovo.
- `predump\`: dump n. 13-22 (nuovi: 19 dalla prova C, 20-22 dai passaggi di D). Copie di sicurezza fino alla n. 36. Opzione spenta.
- Gioco chiuso con `WM_CLOSE` dal menu principale (15:02:44); DualML chiuso con il pulsante di chiusura; nessun `auto.lock`; osservatori fermati.

#### Anomalie della riprova

1. **Ripiego "menu non riconosciuto" attivo durante una scena dopo "avanti"** (D): circa 26 s con il pulsante attivo in una conferenza stampa, 46 s dopo il cambio di data. Rischio di tasti alla cieca. Da decidere.
2. **"Non pronto" lungo**: causa vista (testa del blocco del selettore con ultima cifra 2). Errore nel verso sicuro; da decidere se il filtro deve accettare anche quel valore.
3. **Sottomenu aperto**: il pulsante resta attivo fino a circa 1 s; un clic in quel momento avvia il passaggio (con dump), trattenuto dal controllo del motore e fermato dopo 30 s.
4. **Pulsante "a scatti"** sul menu fermo, per lo stesso motivo del punto 2 (spento 4,8-6,9 s, 3 volte in 3 minuti).
5. Misura: nelle prime quattro serie di A il registro ha fatto in media 7,9-8,5 letture al secondo invece di 10; l'ultima serie (10 giri) 11,9 al secondo, con gli stessi risultati.

### Riprova delle tre correzioni (Task 12)

Codice `d259a22` (ramo `fase2c-sicurezza-passaggio`; correzioni `e10a284` ripiego dopo "avanti", `9b18aff` testa del blocco con ultima cifra 2, `d259a22` lettura nuova al clic), 29/11/2026, 15:28-16:21. Un solo avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash, nessun blocco). DualML avviato una volta, chiuso e riaperto una volta (punto B), chiuso alla fine con il pulsante di chiusura. Misure di sola lettura come nella riprova del Task 10: un secondo lettore del menu con lo stesso codice di DualML, con contatori e ogni selettore tenuto (testa del blocco, indicatore, indice), testo di `Esegui passaggio`, riga accanto e riga delle schede letti a schermo, tutto nella stessa riga di registro; ricerca completa senza filtro sulla testa ogni 1,5 s in un processo a parte; registro dei tasti; osservatore di stati e file. Frequenza: 12,9 letture al secondo su tutta la prova (40 205 campioni, intervallo mediano 0,068 s, il 95% sotto 0,107 s). La riga delle schede a schermo si riconosce dal confronto con un'immagine presa in questa prova: per AS Roma dalle 15:33, per Frosinone dalle 15:57 (prima no).

Stato di partenza: slot 1 AS Roma 20/10/2026 (`3bf0ca25…`), slot 2 Frosinone Calcio 24/10/2026 (`1ca22d3c…`), slot 3, 4 e 5 come alla fine della riprova del Task 10; `predump\` con i dump n. 13-22; opzione `Salva sempre prima di uscire` spenta.

| Punto | Esito | In breve |
|---|---|---|
| A. Riga con testa che finisce con 2 | riuscito | dopo 5 caricamenti "pronto" 4,6-5,8 s dopo l'Invio sullo slot, poi sempre "pronto"; 42 uscite da `Schema di gioco`: "non pronto" con la riga a schermo al massimo 1,21 s; su tutta la prova al massimo 3,23 s; testa `0xB2` sul selettore vivo della riga visto una volta (Frosinone 02/12): "pronto" e pulsante attivo per tutti i 3 minuti di menu fermo; mai due selettori contati sul menu |
| B. Ripiego dopo "avanti" | riuscito | 4 scene senza riga di 87-133 s con un consiglio di passaggio, una dopo un cambio di data senza nessun "pronto" a quella data: pulsante sempre spento, `Attendo il menu della Master League…`; `Menu non riconosciuto…` mai visto; DualML chiuso e riaperto con la riga a schermo: pulsante attivo 2,8 s dopo la comparsa della finestra |
| C. Clic subito dopo l'apertura di `Sistema` | riuscito | 14 clic veri da +0,26 a +0,97 s: nessun passaggio, nessun dump, nessun tasto; 4 volte `Passaggio automatico non possibile adesso: segui il consiglio.` |
| D. Passaggi normali | riuscito | 3 passaggi da "salva" (AS Roma → Frosinone, Frosinone → AS Roma due volte): 84,2-84,9 s, 63 tasti ciascuno, nessun clic rifiutato |
| E. Stato finale | riuscito | slot 1 AS Roma 03/11, slot 2 Frosinone Calcio 02/12, uguali a `last_good` e alla finestra; slot 3, 4, 5 invariati (sha256 e data); nessun file `ML…` nuovo |

#### A. Testa del blocco con ultima cifra 2

- Caricamenti (dall'Invio sullo slot al primo "pronto" del lettore di prova): AS Roma a mano 4,64 s; Frosinone nel passaggio D1 5,83 s (contatori 130/57 senza selettore per 1,35 s prima, in attesa della ricerca successiva); Frosinone a mano 5,31 s, riga a schermo 0,63 s prima del "pronto", pulsante attivo 3,58 s dopo il "pronto"; AS Roma nei passaggi D2 e D3 5,16 e 5,11 s, riga riconosciuta insieme al "pronto". Dopo ogni caricamento il menu è rimasto "pronto" fino al tasto successivo (dopo AS Roma a mano 2 campioni isolati "non pronto" in 2 minuti e mezzo). L'andamento "24 s ogni 32" della riprova del Task 10 non si è visto; dopo i caricamenti la testa era sempre `0xB3`.
- 42 uscite da `Schema di gioco` con il giro automatico del Task 10 (32 con AS Roma al 28/10, 10 con Frosinone al 07/11). A ogni uscita: "non pronto" con la riga a schermo al massimo 1,21 s; dall'Esc al pulsante attivo 4,51-4,75 s (una volta 6,0 s); la riga accanto è passata sempre per `Attendo il menu della Master League…`, `Porta il cursore su «Avanzamento».`, `Attendo che il gioco sia fermo…`. Testa del selettore della riga dopo l'uscita: `0xB3` 40 volte, `0xC3` 2. Un solo campione con testa `0xB2` durante le uscite, dentro `Schema di gioco` (contatori 214/363, lettura "non pronto", giusta).
- **Testa `0xB2` sul menu.** Frosinone, dopo l'"avanti" al 02/12 (16:13): lo stesso selettore della riga (stesso indirizzo) è nato con testa `0xB3` ed è passato a `0xB2` 2,3 s dopo, con contatori 130/57, indicatore 0, indice 0. Lettura "pronto" da 16:13:44,87, pulsante attivo 3,67 s dopo. Nei 3 minuti di menu fermo che sono seguiti (16:14:13-16:17:15) la testa è passata 9 volte tra `0xB2` e `0xB3` (`0xB2` in 2 289 campioni su 2 524): lettura "pronto" in 2 287 di quei 2 289 (gli altri 2 sono campioni isolati con un contatore che scende per un attimo), pulsante attivo per tutti i 182 s, nessuno spegnimento. Con il filtro di prima (`(h & 0xF) == 3`) quel selettore sarebbe stato scartato in tutti quei campioni.
- In tutta la prova: 2 880 campioni con un selettore tenuto la cui testa finisce con 2, 2 868 letti "pronto". "Non pronto" con la riga a schermo al massimo 3,23 s (al ritorno da un "avanti"); nessun tratto oltre 5 s.
- Mai due selettori contati sul menu: 0 campioni con due o più selettori tenuti e contatori 130/57. La ricerca senza filtro ha trovato una volta (15:42:21, durante un cambio di schermata) un secondo oggetto con testa `0xF3` e campi senza senso (6422649, 6553651): passa sia il filtro di prima sia quello nuovo (ultima cifra 3), non è stato tenuto dal lettore e non è comparso sul menu.
- **Menu fermo, AS Roma al 28/10 (15:35:52-15:38:57, testa `0xB3`)**: un solo spegnimento: alle 15:38:53, senza tasti, i contatori sono passati a 132/58 per 2,75 s; pulsante spento 5,7 s (`Attendo il menu della Master League…`, poi `Attendo che il gioco sia fermo…`). Lo stesso 132/58 per circa 3 s si è visto una volta durante C (pulsante di nuovo attivo 8,1 s dopo la "destra" invece di circa 3) e dopo ogni ritorno da "avanti". Non c'entra la testa del blocco. Gli spegnimenti di 4,8-6,9 s del Task 10 (testa `0xB3` → `0xB2` per pochi millesimi di secondo) non si sono visti.

#### B. Scene dopo "avanti"

Tutti giorni di partita con `Salta l'incontro`; schermate dei risultati e della classifica lasciate a schermo senza tasti per più di 60 s. In tutte il consiglio era un passaggio (`Passaggio a Frosinone Calcio: salva nello slot 1.` o `Passaggio a AS Roma: salva nello slot 2.`).

| Scena | Senza riga | Cambio di data | Pulsante | Riga accanto |
|---|---|---|---|---|
| AS Roma 28/10 (US Lecce - AS Roma 1-0) | circa 94 s | 28→30/10 alle 15:51:57, riga 6 s dopo | spento 105 s | `Attendo il menu della Master League…` |
| AS Roma 31/10 (AS Roma - Frosinone 0-0) | circa 92 s | 31/10→03/11 alle 15:54:42, riga 6 s dopo | spento 99 s | come sopra |
| Frosinone 07/11 (Como - Frosinone 1-0) | circa 87 s | 07→18/11 alle 16:04:20, riga 8 s dopo | spento 97 s | come sopra |
| Frosinone 28/11 (Frosinone - Torino 0-0), dopo il cambio di data | circa 133 s (risultati tenuti 107 s senza tasti) | 21→28/11 alle 16:11:18, prima della scena | spento dall'inizio alla fine (fino a 6,4 s dopo il ritorno della riga) | `Attendo il menu della Master League…` (1 451 campioni), `Attendo che il gioco sia fermo…` (71) |

- Nelle prime tre la parte lunga è venuta prima del cambio di data: lì anche il codice di prima non avrebbe ripiegato.
- La quarta è il caso della riprova del Task 10. Dopo l'"avanti" 21→28/11 la data è cambiata alle 16:11:17,96 e la riga è tornata alle 16:11:24,93 con la lettura ancora sconosciuta; i miei tasti (Invio, giù ×3, Invio) sono partiti subito, prima di qualsiasi "pronto", e alle 16:11:28 era a schermo la schermata dei risultati, tenuta senza tasti fino alle 16:13:15; poi la classifica e la riga alle 16:13:42. Tra il cambio di data e la fine della scena né il lettore di prova (12,9 letture al secondo) né l'osservatore hanno mai letto "pronto": il menu non era mai stato riconosciuto a quella data. Lettura nella scena: contatori 160/37, un selettore, "non pronto". Con il codice di prima il ripiego sarebbe scattato 45 s dopo l'ultimo cambiamento; il pulsante è rimasto spento dalle 16:11:16 alle 16:13:48,5, cioè per tutta la scena, e si è acceso 6,4 s dopo il ritorno della riga.
- `Menu non riconosciuto: …` non è mai comparso in tutta la prova.
- **DualML chiuso e riaperto** con la riga a schermo (AS Roma 28/10, menu "pronto"): chiuso alle 15:49:57,3, nuovo processo alle 15:49:57,5, finestra al suo posto alle 15:49:59,2 con il pulsante spento e `Attendo che il gioco sia fermo…`, pulsante attivo alle 15:50:02,05 (2,8 s dopo la comparsa della finestra, 4,5 s dopo l'avvio del processo). Registro: `Consiglio: Passaggio a Frosinone Calcio: salva nello slot 1.`

#### C. Clic subito dopo l'apertura del sottomenu di `Sistema`

Dalla riga con il cursore su «Avanzamento» e il pulsante attivo: "sinistra" e Invio a 0,06 s di distanza (sottomenu aperto, contatori 137/67), clic vero su `Esegui passaggio`, 3 s di osservazione, poi Esc e "destra". Due giri con il clic a circa +0,2, +0,4, +0,6 e +0,8 s dall'Invio, più 6 prove con un'attesa diversa prima della "sinistra" (per cambiare il momento rispetto alla lettura di DualML).

| Prove | Pressione del tasto del mouse | Pulsante al clic | Risultato |
|---|---|---|---|
| 4 (3 prove in più a +0,2 e 1 a +0,15 s) | +0,26-0,27 s | attivo | `Passaggio automatico non possibile adesso: segui il consiglio.` (15:48 tre volte, 15:49 una) |
| 5 (giri 1 e 2 a +0,2 e +0,4; una prova in più a +0,4) | +0,27-0,57 s | attivo (nel campione appena prima) | nessuna riga nel registro |
| 5 | +0,54-0,97 s | spento | nessuna riga |

- Totale 14 clic: nessun passaggio, nessun dump nuovo (`predump\` invariato), nessun `auto.lock`, nel registro dei tasti solo i 56 tasti della prova (sinistra, Invio, Esc, destra per 14). Lettura del lettore di prova al momento di ogni clic: "non pronto", contatori 137/67.
- Nei due giri il pulsante si è spento sempre tra +0,44 e +0,73 s dall'Invio, e i 4 clic fatti con il pulsante ancora acceso non hanno lasciato nessuna riga: il pulsante risultava acceso sullo schermo ma il clic non è arrivato a DualML come pressione valida. Perché, non è verificato (forse DualML stava leggendo il gioco e ha spento il pulsante prima di gestire il clic). Con l'attesa cambiata, 4 clic su 5 con il pulsante acceso hanno dato il rifiuto.
- Dopo Esc e "destra" il pulsante è tornato attivo 2,4-3,4 s dopo la "destra" (una volta 8,1 s, per il 132/58 descritto in A).

#### D. Passaggi normali (opzione spenta)

| # | Partenza | Consiglio alla partenza | Durata dal clic | Tasti | Primo tasto | Tempi |
|---|---|---|---|---|---|---|
| 1 | AS Roma 03/11, "salva" | `Passaggio a Frosinone Calcio: salva nello slot 1.` | 84,2 s | 63 | 2,94 s dopo il clic | `ML00000000` scritto 0,24 s dopo l'Invio di conferma; Esc 6,06 s dopo; primo tasto di caricamento 4,03 s dopo l'uscita |
| 2 | Frosinone 18/11, "salva" | `Passaggio a AS Roma: salva nello slot 2.` | 84,9 s | 63 | 2,91 s | Esc 6,01 s dopo la conferma; primo tasto di caricamento 4,01 s dopo l'uscita |
| 3 (in più) | Frosinone 02/12, "salva" | come 2 | 84,9 s | 63 | 3,00 s | `ML00000001` scritto 0,22 s dopo la conferma; Esc 6,09 s dopo; primo tasto di caricamento 4,02 s dopo l'uscita |

Tutti i tasti alla finestra del gioco. Ogni clic fatto sul menu fermo e "pronto" ha fatto partire il passaggio: la lettura nuova al clic non ne ha rifiutato nessuno. Registro (letto sulle schermate):

- 1: `Dump n. 23 salvato: AS Roma al 03/11/2026.` / `Passaggio automatico avviato.` / `Copia automatica n. 37` / `Salvataggio rilevato: AS Roma al 03/11/2026 nello slot 1.` / `Consiglio: Passaggio: torna al menu principale e carica lo slot 2 (Frosinone Calcio).` / `Consiglio: Carica lo slot 2 (Frosinone Calcio).` / `Consiglio: Gioca con Frosinone Calcio.` / `Passaggio automatico completato.`
- 2: `Dump n. 24 salvato: Frosinone Calcio al 18/11/2026.` / `Passaggio automatico avviato.` / `Copia automatica n. 38` / `Salvataggio rilevato: Frosinone Calcio al 18/11/2026 nello slot 2.` / `Consiglio: Passaggio: torna al menu principale e carica lo slot 1 (AS Roma).` / `Consiglio: Carica lo slot 1 (AS Roma).` / `Consiglio: Gioca con AS Roma.` / `Passaggio automatico completato.`
- 3: come 2 con `Dump n. 25 salvato: Frosinone Calcio al 02/12/2026.`, `Copia automatica n. 39` e `Salvataggio rilevato: Frosinone Calcio al 02/12/2026 nello slot 2.`

Tra i passaggi: AS Roma 20→24→28→30→31/10→03/11 (5 "avanti") prima di 1; Frosinone 24→28→30→31/10→07→18/11 (5) prima di 2. Per la quarta scena di B, AS Roma (03/11, nulla cambiato dopo il caricamento) è stata chiusa a mano senza salvare e Frosinone ricaricato a mano; poi Frosinone 18→21→28/11→02/12 e il passaggio 3, così che entrambi i mondi finissero salvati.

#### E. Stato finale

- Slot 1 AS Roma 03/11/2026 `fed0f646…` (15:55:51), slot 2 Frosinone Calcio 02/12/2026 `2c3fddcf…` (16:18:06): uguali a `last_good` di `stato.json`; la finestra mostrava `Master: AS Roma — slot 1 — salvata al 03/11/2026` e `Slave: Frosinone Calcio — slot 2 — salvata al 02/12/2026`, consiglio `Carica lo slot 1 (AS Roma).`. Il mondo da giocare è AS Roma.
- Slot 3 (`4e1ed775…`), 4 (`cbc11bbd…`) e 5 (`68e38075…`) invariati, data compresa. Nessun file `ML…` nuovo.
- `predump\`: dump n. 16-25 (nuovi 23-25 dai passaggi di D). Copie di sicurezza fino alla n. 39. Opzione spenta.
- Gioco chiuso con `WM_CLOSE` dal menu principale (processo sparito entro le 16:20:26); DualML chiuso con il pulsante di chiusura; nessun `auto.lock`; programmi di misura fermati.

#### Note della riprova

1. **Contatori 132/58 sul menu fermo**: due volte in tutta la prova, senza tasti, per circa 3 s; il pulsante resta spento circa 6 s (5,7 s sul menu fermo; durante C è tornato 8,1 s dopo la "destra" invece di circa 3). Errore nel verso sicuro, causa diversa dalla testa del blocco.
2. **Clic che non arrivano**: 5 clic su 9 fatti con il pulsante acceso in C non hanno avuto nessun effetto, nemmeno la riga di rifiuto (come le prove 2 e 3 del Task 10). Nessun danno; motivo non verificato.
3. La testa `0xB2` all'uscita da `Schema di gioco` (2 volte su 53 nel Task 10) non si è ripresentata in 42 uscite; il caso si è visto invece dopo un "avanti".

## Esplorazione sincronizzazione — calendari (29/11/2026)

Spike, fase 1 (ramo `esplorazione-sync`), 19:11-20:13. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash, nessun blocco), chiuso con `WM_CLOSE` dal menu principale. Strumenti nuovi: `tools\calmap.py`, `tools\caldump.py`, `tools\calwrite.py`. Dump, schermate e copie dei salvataggi in `.superpowers\spike\2026-11-29-esplorazione-sync\` (fuori da git). Offset relativi alla base del blocco. Le cose dedotte e non verificate sono scritte come tali.

### Coppie create

Quattro Master League nuove, salvate al 01/08/2026 prima di qualsiasi "avanti". Stesse scelte in tutte e quattro:

- `Campionato Master` → `Nuovo` → `Formazione club` → OK sul messaggio → lega → club → aspetto n. 1 (`Luis Figo`) → OK su "Immetti i dati dell'allenatore" → `Impostazioni allenatore` lasciate come sono (`Luis Figo`, `PORTOGALLO`, `Elegante`) → `Impostazioni generali` lasciate come sono (`Frequenza trasferimenti Normale`, `Disponibilità Normale`, `Budget di partenza Normale`, `1ª finestra trasferimenti Attivata`, `Visualizzazione ingaggi Annuale`, `Livello abilità avversario Medio`, `Durata della partita 10 min.`, `Valuta Yen`, `Stop durante la finestra mercato Solo se ci sono progressi`) → OK.
- Nei filmati una sola domanda (obiettivi), risposta sempre la prima voce (`Sono d'accordo.` per AS Roma e Cagliari, `Dovremmo anche cercare di conquistare il titolo di campionato.` per Benevento). Le altre risposte del filmato sono automatiche. Nessuna scelta a sorte visibile a schermo; ciò che è casuale si vede solo nel blocco (sotto).
- Elenco leghe (cursore su `Jupiler Pro League`): 6 "giù" = `Serie A TIM`, 7 = `Serie BKT`. Elenco club in ordine alfabetico senza prefisso: Serie A `AS Roma` 15 "giù", `Cagliari Calcio` 2; Serie BKT `Benevento Calcio` 3.

| Coppia | Slot | Club | Dump giorno zero |
|---|---|---|---|
| C (stessa lega) | 1 master | AS Roma (`0x001F4023`) | `C_master_d0.bin.z` |
| C | 2 slave | Cagliari Calcio (`0x00500016`) | `C_slave_d0.bin.z` |
| B (stessa nazione, leghe diverse) | 4 master | AS Roma | `B_master_d0.bin.z` |
| B | 5 slave | Benevento Calcio (`0x0422013B`, Serie BKT) | `B_slave_d0.bin.z` |

In questo gioco il Frosinone è in Serie A: per la coppia B è stato scelto il Benevento. Dump presi sul menu, subito prima del salvataggio; salvare non cambia il blocco (0 byte diversi dopo il salvataggio, tutte e quattro le volte).

### Differenze al giorno zero (mappa)

`caldump.py diff`, master contro slave. Mappe complete in `diff_C_d0.txt` e `diff_B_d0.txt` (intervalli uniti se distano meno di 16 byte) e `diff_*_d0_gap4096.txt` (uniti entro 4096 byte, 114 intervalli).

| | Coppia C | Coppia B |
|---|---|---|
| Byte diversi | 51.154 | 55.511 |
| Intervalli (grezzi / uniti a 16 byte) | 38.502 / 20.938 | 39.112 / 21.309 |
| Schede giocatori | 17.244 | 17.200 |
| Tabelle "solo club utente", contratti, messaggi (`0x1675000`-`0x1880000`) | 18.518 | 17.177 |
| Schede partita (tutte le competizioni; di cui lega o leghe del club utente) | 10.291 (Serie A 2.724) | 12.941 (Serie A 2.917, Serie BKT 2.864) |
| Matrice delle giornate | 3.068 | 5.725 |
| Ordine delle classifiche (`0x0C13000`-`0x0C36000`) | 928 | 1.062 |
| Eventi/obiettivi (`0x1642A40`…) | 353 | 623 |
| Formazione e tattica del club utente (`0x0CB7xxx`) | 213 | 265 |
| Altro (record dei club, tabella posizione→id, lista trasferimenti, data/club utente, budget, puntatore, zone non note) | 539 | 518 |

Cosa sono, zona per zona:

- **Schede giocatori: diverse per sorte, non per il club scelto.** Anno di scadenza del contratto (`+0x108`) diverso per 12.050 giocatori su 26.475 (per esempio 2029 in un mondo e 2028 nell'altro, scarti di 1-3 anni); il byte `+0x117` vale `0x12` in un mondo e `0x52` nell'altro per 4.277 giocatori (significato non noto); 16 svincolati assegnati a club asiatici diversi (Tractor FC, Sydney FC, Persepolis…). **Quindi rose e contratti non sono identici tra due carriere nuove**, al contrario di quanto scritto in `design.md` §5.6.
- **Tabelle del club utente** (`0x1675000`-`0x1880000`): attese, diverse perché i club utente sono diversi.
- **Calendari e schede partita**: sotto.
- **Ordine delle classifiche**: liste di token dei club, una per lega o girone, a partire da `0x0C13330`. Quella della Serie A sta a `0x0C15820` (20 token) ed è l'ordine mostrato nella classifica del menu al giorno zero (verificato a schermo in entrambi i mondi). Al giorno zero l'ordine è casuale con l'utente per primo; anche le liste delle altre leghe sono diverse tra i due mondi.

Avvertenza per i confronti: **il primo caricamento di una carriera appena creata cambia il blocco** (slot 2 appena creato contro slot 2 ricaricato: 165.107 byte; `+0x104` e `+0x110`-`+0x113` di tutti i giocatori, record dei club, zona `0x0AD…`-`0x0C3…`). I caricamenti successivi cambiano solo il puntatore a `0x1877070`. Confrontare quindi blocchi presi nello stesso stato (tutti appena creati o tutti ricaricati). I quattro dump del giorno zero sono "appena creati".

### Il calendario

**Matrice delle giornate**, da `0x0D65F74`, `0x208` byte per giornata, una dopo l'altra per tutte le competizioni fino a `0x0DBC2A8`:

- `+0x000` u32 codice competizione; `+0x004` 16 caselle da `0x20` byte; `+0x204` u32: byte basso = numero di partite della giornata, byte alto >> 2 = indice del turno (nelle leghe la giornata 0-37; nelle coppe numeri come 46, 47, 48, 51…). Correzione della sezione "Calendario" sopra: gli 8 byte `0a 00 00 xx | 12 00 00 00` sono la coda della giornata precedente più il codice di competizione della giornata seguente; la tabella della Serie A comincia a `0x0D6ACA4`.
- Casella: u32 casa, u32 ospite, u16 numero partita, `ff ff`, u16 competizione, u16 `(posizione << 6) | turno`, poi 16 byte. Nelle leghe questi 16 byte sono sempre `ff ff f7 07` × 4 e non cambiano dopo la partita. Nelle coppe contengono riferimenti (u16 competizione, u16 posizione/turno) alla partita del turno successivo e a quelle da cui vengono le squadre (casella con squadra mancante = vincente da decidere). Dedotto dai valori, non provato.
- Competizioni al giorno zero (C master): 17 leghe (`0x11` Premier League n. 0-379, `0x12` Serie A n. 380-759, `0x13` LaLiga, `0x14`-`0x16`, `0x32`, `0x4F`, `0x50`, `0x51`, `0x52` Serie BKT n. 3684-4063, `0x73`-`0x76`, `0x86`, `0x93`); coppe nazionali `0x17`-`0x1C`, `0x35`, `0x7A`-`0x7D`, `0x89`, `0x8E` (`0x18` = Coppa Italia: primi due turni sorteggiati, gli altri vuoti); supercoppe `0x56`-`0x82` e `0x07` (una partita ciascuna); preliminari di Champions League `0x0402`…`0x2002` (8 doppie sfide, una giornata ciascuna; nella casella la competizione vale `0x02`); `0x69` e `0x6B` = `Pre-season friendly Cup` (due gironi da 4, 3 giornate). Dopo `0x0DBC2A8` ci sono 1.321 giornate vuote (`0xFFFF`): spazio per i sorteggi futuri (dedotto).

**Schede partita**, da `0x0E9FF18`, `0x254` byte per partita, indice = numero partita (5.760 schede; Serie A `0x0ED73C8`-`0x0F0E878`, Serie BKT `0x10B7FE8`-`0x10EF498`):

- `+0x00` u32 numero, `+0x04` u16 competizione, `+0x06` u8 turno, `+0x07` flag (`0x20`, `0x60` dopo la partita: bit `0x40` = giocata), `+0x08` **data** (u16 anno, u8 mese, u8 giorno), `+0x0C` u32 0/1 (significato non noto), `+0x10` u32 **ora di inizio** (19 = le 19:00 viste a schermo), `+0x14` casa, `+0x18` ospite, `+0x1C` u8 **gol in casa**, `+0x1F` u8 **gol ospite** (Roma-Venezia 3-1 = `03 00 00 01`), poi voci da `0x10` byte (eventi e marcatori, non decodificati).
- **Le date stanno qui, una per partita**, e sono uguali nei due mondi: tra master e slave cambiano solo `+0x0C`, `+0x10` e casa/ospite. La data è la stessa per tutta la giornata (Serie A: 22/08, 29/08, 19/09, 23/09…).
- **Il risultato sta nella scheda**, non nella matrice. La classifica a schermo dopo 3 giornate corrisponde punto per punto ai risultati letti dalle schede (`calmap.py results`).

**Come differiscono i due mondi al giorno zero**

- **Il calendario di una lega è uno schema fisso con una permutazione dei club.** Le 38 giornate di master e slave della coppia C sono lo stesso schema (stesse posizioni, stessi numeri partita, stesse date) con i club scambiati: una permutazione coerente su tutte le 380 partite (AS Roma → Cagliari, Venezia → Monza, Frosinone → Udinese, …). Nessuna giornata ha le stesse partite nell'altro mondo, neanche in altro ordine: è un sorteggio diverso, non un riordino.
- **Il club utente è al posto 0**: la sua partita è la prima di ogni giornata (38 su 38, in tutti e quattro i mondi) ed è il primo della lista di classifica.
- **Le leghe senza club utente hanno lo schema in ordine alfabetico** (Serie A senza utente: `Atalanta BC - Bologna FC` per prima; Serie BKT: `SS Arezzo - Ascoli Calcio`), identico in tutti i mondi, anche nei dump del 25/11 (`dumps\roma_start.bin`, `fros_start.bin`).
- Coppia C: tra le leghe è diversa solo la Serie A. Coppia B: diverse la Serie A (master sorteggiata, slave alfabetica) e la Serie BKT (master alfabetica, slave sorteggiata); le altre 15 leghe sono identiche.
- **Coppe: primo turno sorteggiato a ogni creazione**, diverso tra i due mondi, in tutte le coppe nazionali di tutte le nazioni, nei preliminari di Champions League e nei due gironi della `Pre-season friendly Cup`; i turni successivi sono vuoti e uguali. Le supercoppe sono identiche. Esempio: nella coppia C la Roma ha il preliminare con il Galatasaray, nella coppia B con il Como.
- **Ore di inizio e campo `+0x0C` sono a sorte per tutte le partite di tutte le leghe** (Premier League: 325 schede su 380 diverse tra master e slave della coppia C), non solo nella lega del club utente.

### Prova di scrittura (a): calendario della master nella slave, così com'è

Slot 2 (Cagliari) caricato, menu fermo, blocco salvato prima (`probeA_pre.bin.z`). `calwrite.py C_master_d0.bin.z 0x12 --details --write`: matrice della Serie A (`0x0D6ACA4`-`0x0D6F9D4`, 19.760 byte, 2.204 diversi) e schede n. 380-759 (`0x0ED73C8`-`0x0F0E878`, 226.480 byte, 2.724 diversi). Scrittura e rilettura uguali. Nient'altro scritto (non la lista di classifica, non le coppe).

- `Info sulla mia squadra` → `Programma` subito dopo: 22/08 `AC Monza - Cagliari Calcio` (prima della scrittura `Cagliari - Monza`), 29/08 `Cagliari Calcio - Bologna FC`. È il calendario scritto, con la partita del Cagliari al 6° posto della giornata. Avversario e forza mostrati giusti.
- **La striscia `Prossima` del menu mostrava invece le partite dell'AS Roma** (Roma-Venezia 19:00, Como-Roma, Roma-Atalanta, Fiorentina-Roma), cioè la prima partita di ogni giornata. Così anche dopo salvataggio e ricaricamento e dopo il primo "avanti" (04/08). Dal 10/08 la striscia era giusta (partite del Cagliari) senza nessun intervento. Dedotto: il menu prende la prima casella di ogni giornata finché qualcosa che il gioco ricalcola durante l'avanzamento non la sostituisce; quel "qualcosa" non è stato trovato (i numeri partita del Cagliari non compaiono in sequenza nel blocco).
- Salvato nello slot 3, uscita, ricaricato: blocco uguale a quello appena scritto salvo 3 byte del puntatore a `0x1877070`. Il calendario scritto resta nel salvataggio.
- Avanzato fino al 19/09 (giornate 1, 2, 3, `Salta l'incontro` per il Cagliari): il gioco ha riconosciuto la partita del Cagliari come partita dell'utente (notizia "Grande attesa per la partita contro AC Monza", controller accanto a `AC Monza 1-0 Cagliari Calcio` nei risultati), ha giocato esattamente le 30 partite scritte e ha scritto i risultati nelle schede; la classifica a schermo dopo la terza giornata coincide in punti, gol fatti e subiti con quella calcolata dalle schede. Nessun blocco, nessuna anomalia a schermo oltre alla striscia. Salvato nello slot 3 (l'elenco lo mostra al 22/9/2026).
- Visto anche: tre partite di IA finite 4-1 nella prima giornata (Inter-Genoa, Lazio-Torino, Sassuolo-Juventus). Probabilmente un caso; da tenere d'occhio.

### Prova di scrittura (b): partita dell'utente per prima

Dallo slot 2 del giorno zero (mai sovrascritto), `calwrite.py … --details --user-first --write`: in ogni giornata la partita del Cagliari è scambiata con la casella 0 (casa/ospite nella matrice; flag `+0x0C`, ora, casa e ospite nelle schede; numeri partita e posizioni lasciati dove sono). 36 giornate riordinate (nelle altre 2 il Cagliari era già primo: è l'avversario della Roma). Dopo il salvataggio nello slot 6 la striscia `Prossima` mostrava subito le partite del Cagliari (Monza-Cagliari 12:00, Cagliari-Bologna 15:00, Napoli-Cagliari 13:00, Cagliari-Udinese 18:00). Non avanzato.

Conclusione: il calendario scritto byte per byte funziona anche senza riordino (giornate, risultati, classifica, salvataggio). Riordinare con l'utente al primo posto toglie l'unico difetto visto (striscia del menu sbagliata nei primi giorni) e rispetta la regola che il gioco segue nelle carriere create da lui. Con il riordino le giornate dei due mondi hanno le stesse partite ma in ordine diverso e con numeri partita diversi per la stessa partita: chi sincronizza i risultati deve accoppiare le partite per club, non per numero.

### Coppia B: calendario della lega IA scritto nella master

Slot 4 (AS Roma) caricato, `calwrite.py B_slave_d0.bin.z 0x52 --details --write` (Serie BKT della slave, sorteggiata con il Benevento primo, nella master dove la Serie BKT era alfabetica): 2.394 + 2.864 byte diversi. Avanzato fino al 22/09 (partite della Roma saltate: preliminari di Champions League, eliminata, poi Europa League e Serie A). Le giornate 1 (22/08) e 2 (19/09) della Serie BKT sono state giocate dall'IA esattamente con gli accoppiamenti scritti (20 partite, risultati nelle schede), e `Database` → `Info Competizione` → `ITALIA` → `Serie BKT` → `Classifica` coincide con i risultati delle schede. Non salvato (slot 4 rimasto al giorno zero). Nella prima conferenza stampa di Europa League tre "giù" mandati alla cieca sono finiti su una domanda: risposta diversa dalla prima, senza conseguenze per la prova.

### Stato finale

Slot 1, 2, 4, 5: coppie del giorno zero, sha256 uguali alle copie in `save_giorno0\`. Slot 3: Cagliari con il calendario della Roma, al 22/09 dopo 3 giornate (prova a). Slot 6 (nuovo, `ML00000005`): Cagliari con il calendario riordinato, giorno zero (prova b). Il vecchio slot 3 (AS Roma 1/8, `4e1ed775…`) è stato sovrascritto; la copia è in `save_inizio\` con tutti i file com'erano alle 19:11.

### Domande aperte

- Dove il gioco tiene la lista "prossime partite" del menu che si corregge da sola durante l'avanzamento.
- Significato di `+0x0C` della scheda partita e di `+0x117` della scheda giocatore.
- Come e dove vengono sorteggiati i turni successivi delle coppe (zona da `0x0DBC2A8`) e se scrivere un turno di coppa regge come una lega.
- Le liste di ordine della classifica (`0x0C13330`…): non scritte; nelle prove la classifica a schermo è stata giusta lo stesso dopo le giornate.
- I contratti diversi tra due carriere nuove: la fase 3 deve partire da rose e contratti uguali.

## Esplorazione sincronizzazione — risultati e classifiche (29/11/2026)

Spike, fase 2 (ramo `esplorazione-sync`), 20:18-21:13 e 22:52-23:00 (in mezzo la sessione di lavoro si è interrotta per un errore di rete). Due avvii del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash e nessun blocco del gioco; un arresto forzato (sotto, "Imprevisti"). Strumenti nuovi: `tools\resmap.py`, `tools\reswrite.py`. Dump in `dumps2\`, schermate `shots\s2_*`, copie dei salvataggi in `save_prove2\`, analisi in `stage2\`, tutto dentro `.superpowers\spike\2026-11-29-esplorazione-sync\` (fuori da git). Offset relativi alla base del blocco salvo dove detto. Le cose dedotte sono scritte come tali.

Mondi usati: master = slot 1 (AS Roma, giorno zero), salvata poi nello slot 3; slave = slot 6 (Cagliari col calendario della master riordinato, prova (b) della fase 1); slot 7 nuovo per le prove sulla classifica. Gli slot 1, 2, 4, 5 non sono mai stati sovrascritti (sha256 uguali a `save_giorno0\` alla fine).

### Cosa cambia una giornata

`resmap.py diff`, menu fermo prima e dopo. Mondo master.

| | Giorno senza partite dell'utente (01→04/08, 4 amichevoli di coppa estiva) | Giornata 1 (22→26/08, 153 partite di tutte le leghe, 10 di Serie A) |
|---|---|---|
| Byte diversi (intervalli) | 6.649 (3.650) | 51.090 (24.663) |
| Schede partita: voci giocatore | 713 | 27.125 |
| Schede partita: punteggio / flag giocata | 5 / 4 | 182 / 153 |
| Schede giocatori | 1.252 (744 giocatori) | 8.568 (5.237 giocatori) |
| Fogli squadra (formazioni dei club IA, nome allenatore, `0x0C36000`-`0x0CB7000`, dedotto) | 1.094 | 7.979 |
| Record dei club `+0x154`-`+0x2EB` (liste di rosa/formazione, dedotto) | 1.277 | 3.180 |
| Record dei club: righe di classifica `+0x2EC` / `+0x300` | 0 / 0 | 1.221 / 100 |
| Tabelle "solo club utente" (soprattutto `0x16Cxxxx`) | 1.696 | 1.890 |
| Messaggi | 6 | 26 |
| Liste di ordine della classifica `0x0C13000`-`0x0C36000` | 0 | **0** |
| Data | 1 | 1 |

Stessa forma nella giornata della fase 1 (mondo Cagliari, 47.981 byte). Campi delle schede giocatori: sotto, "Dati dei giocatori". Mappe in `stage2\diff_M_*.txt`.

### Dove sta la classifica

Tre posti:

1. **Schede partita** (`0x0E9FF18`, `0x254` per partita): risultato (`+0x1C`, `+0x1F`), flag giocata (`+0x07`) e, da `+0x24` (casa) e da `+0x134` (ospite), 17 voci giocatore da `0x10` byte: u16 posizione, u16 0, u32 id, u8 gol, u8 assist, 2 byte sempre 0, u32 a bit (minuti nei bit 0-6, sempre 90; voto ×10 nei bit 7-13, 50-65; posto in formazione nei bit 14-20). Correzione della fase 1: le voci partono da `+0x24`, non da `+0x20`.
2. **Righe di classifica nei record dei club** (`0xADF4CC + indice × 0x690`, indice = token & `0x3FFF`): tre righe da `0x14` byte, `+0x2EC` lega, `+0x300` coppa nazionale, `+0x314` coppa internazionale (per esempio `0x1402`, preliminari di Champions League). Riga: u16 competizione (`0xFFFF` = nessuna), u8 punti, u8 giocate, u8 vinte, u8 pareggiate, u8 perse, u8 vinte in trasferta, u32 gol fatti, u32 gol subiti, u32 gol fatti in trasferta. In tutti i dump senza scritture coincidono con la classifica calcolata dalle schede (`resmap.py table`).
3. **Righe fuori dal blocco**, nella regione privata di `0x3B0000` byte (la stessa del club utente, sezione "Club utente"), a `+0x61F4` dall'inizio della regione in tutte e tre le sessioni viste: 20 righe da `0x14` byte, nell'ordine mostrato: u32 token, u32 posizione (1 + club con più punti), u8 punti, 3 byte (vinte nei bit 0-5, perse 6-11, pareggiate 12-17, vinte in trasferta 18-23), 3 byte (gol fatti nei bit 0-11, subiti 12-23), u8 giocate, u32 gol fatti in trasferta. Dalla seconda giornata c'è una seconda serie a `+0x65B8` con la classifica precedente (dedotto: serve per le frecce di salita/discesa). **È quello che leggono il menu e `Database → Info Competizione → Classifica`.** Le stesse righe stanno nel file di salvataggio: dopo salvataggio e ricaricamento erano allo stesso indirizzo con gli stessi valori. Questo spiega la classifica vecchia dopo il ripristino di un dump di un'altra data (sezione "Prova del ripristino di un dump").

Ricerca nell'intero processo delle righe `+0x2EC` dei 20 club: fuori dal blocco solo 3 copie dell'intero record del club utente (AS Roma), nessuna degli altri club.

Prove (master al 26/08 dopo la giornata 1, Roma-Venezia 3-0 cambiato in 0-3):

| Scrittura | `Classifica` riaperta | Menu |
|---|---|---|
| solo punteggio nella scheda (`reswrite.py set 380 0 3`) | invariata | risultato 0-3 nella striscia, classifica invariata |
| + righe dei club (`reswrite.py table`) | invariata | invariata |
| + righe fuori dal blocco (`reswrite.py ext`) | **cambiata** (Venezia 3 punti, Roma 13ª) alla riapertura | cambiata all'uscita da `Database` |
| salvato nello slot 7, uscita, ricaricato | uguale | uguale; blocco = scritto salvo 195 byte (`+0x113` di 192 giocatori e 3 byte a `0x187xxxx`, li cambia ogni caricamento) |

Chi ricostruisce cosa alla giornata dopo (ricaricato lo slot 7, poi avanti fino al 31/08 con la giornata 2):

- **Prova A**: schede e righe dei club con lo 0-3, righe esterne rimesse vecchie (Roma 3 punti). Dopo la giornata 2 le righe esterne correnti sono di nuovo uguali alle righe dei club (Roma 3 punti = 0 + vittoria a Como); le righe vecchie scritte da me sono finite nella serie "precedente".
- **Prova B**: scheda rimessa a 3-0, righe dei club lasciate con lo 0-3. Dopo la giornata 2 (Como-Roma 2-2) le righe dei club dicono Roma 1 punto (0 + 1): **il gioco aggiorna le righe dei club in modo incrementale, partita per partita, e ricostruisce le righe esterne dalle righe dei club**. Le schede delle partite già giocate non vengono rilette. Schermata `s2_TB_end.jpg`: Roma 15ª con 1 punto, mentre dalle schede avrebbe 4 punti.

**Scritture minime per un cambio di risultato coerente**: scheda partita (flag + punteggio; anche le voci giocatore se si vogliono marcatori e voti), riga `+0x2EC` dei due club, righe correnti fuori dal blocco (ricalcolate e riordinate). Con queste tre il risultato e la classifica sono giusti subito (dopo aver riaperto la schermata), dopo salvataggio e ricaricamento e dopo la giornata successiva. Senza le righe esterne la schermata resta vecchia fino alla giornata successiva (anche salvando), poi si corregge da sola dalle righe dei club. Senza le righe dei club la classifica resta sbagliata per sempre. La serie "precedente" non è stata scritta: nessun effetto visto, salvo forse le frecce (non controllato).

Limite: l'ordine tra club a pari punti, differenza reti e gol fatti nelle righe scritte da `reswrite.py` non è sempre quello che sceglierebbe il gioco (master e slave hanno mostrato lo stesso gruppo di 8 club a 3 punti in ordine diverso; posizioni e numeri uguali).

### Prova di sincronizzazione sulla coppia C

1. Slave (slot 6) giocata fino al 27/08 (giornata 1, Monza-Cagliari 0-1); master (slot 1) fino al 26/08 (giornata 1, Roma-Venezia 3-0). Ogni mondo con i suoi risultati IA: 9 partite su 10 diverse.
2. Nella slave: `reswrite.py copy <dump master> 0x12 --md 0 --except 0x00500016 --events --table --ext` (9 partite: flag, punteggio e voci giocatore; 18 righe di club; righe esterne). 915 byte in 48 intervalli + 400 byte fuori dal blocco. Classifica e menu giusti alla riapertura (`s2_S_cl_post.jpg`, `s2_S_sync_menu.jpg`). Salvato, ricaricato: blocco = scritto salvo 206 byte del caricamento, righe esterne giuste.
3. Nella master: `copy <dump slave> 0x12 --md 0 --only 0x00500016 --events --table --ext` (1 partita, 2 righe di club). Salvato, ricaricato: giusto.
4. Confronto (`stage2\cmp_worlds.py`): **380 risultati su 380 uguali, righe di classifica dei club uguali, punteggio e voci giocatore uguali in tutte le partite giocate**. Ancora diversi: numero partita di 72 partite (calendario riordinato), lista d'ordine `0x0C15820`, record dei club `+0x154`-`+0x2EB` (rose/formazioni), riga `+0x314` (partite di Champions League della Roma, non sincronizzate), alcuni byte a `+0x328`-`+0x33D` e `+0x426`, contatore presenze di 270 giocatori dei club di Serie A, classifiche marcatori/assist fino alla giornata dopo, ordine a pari merito.
5. Giornata 2 nella master: giocata normalmente sopra la giornata 1 sincronizzata, righe dei club = classifica dalle schede, righe esterne giuste. Nessun blocco.

### Mondi a date diverse

Master avanti di una giornata (31/08, giornata 2 giocata), slave al 27/08. Nella slave nulla scritto della giornata 2 della master: la slave l'ha giocata da sola (Cagliari-Bologna 0-1, le altre 9 diverse dalla master). Poi sovrascritti i 9 risultati della slave con quelli della master (`--md 1 --except 0x00500016`, 918 byte): righe dei club ricalcolate dalle schede = giuste, righe esterne giuste; salvato e ricaricato: giusto. Master: ricevuto Cagliari-Bologna 0-1. Di nuovo 380 risultati e righe dei club uguali nei due mondi. Giornata 3 nella slave (19/09, Napoli-Cagliari 4-1): giocata normalmente, righe dei club = schede, classifica a schermo coerente (`s2_S_md3_after2.jpg`), marcatori ricostruiti dalle schede. Nessun blocco.

Dopo due righe esterne (giornata 2 in poi) `reswrite.py` sceglie come serie corrente quella uguale alle righe dei club del blocco.

### Dati dei giocatori legati a una partita (solo mappa)

- **Voci giocatore della scheda partita** (sopra): chi ha giocato, gol, assist, minuti, voto, posto. Si copiano con la scheda (`--events`). Certezza alta su gol e assist (le somme coincidono con le classifiche), media su minuti e voto.
- **Scheda giocatore `+0x10C`**: u16, dal bit 6 in su contatore presenze, +1 per ciascuno dei 3.366 giocatori scesi in campo nella giornata (anche nelle amichevoli). Valori sui 300 per i titolari: probabilmente presenze in carriera. Certezza alta sul legame con la partita. Dopo una sincronizzazione dei soli risultati resta il conteggio della versione scartata (270 giocatori diversi tra i due mondi dopo la giornata 1, 366 dopo la 2).
- `+0x10E`: +4 a chi ha giocato, −4 a chi no (1.190 / 934 giocatori): dedotto forma o condizione di gara. Certezza media.
- `+0x116`: da 100 a 85-91 per 22 giocatori che hanno giocato (e 11 no): forse condizione fisica o infortunio. Certezza bassa.
- `+0x117`, `+0x11A`, `+0x125`, `+0x113`: cambiano anche nei giorni senza partite: tempo che passa, non partite.
- **Cartellini e squalifiche: non trovati.** I due byte liberi delle voci giocatore erano 0 in tutte le 4.466 voci della giornata; nessun campo con un legame chiaro. Infortuni: forse `+0x116`, non verificato.
- **Classifiche marcatori e assist**: memorizzate fuori dal blocco, nella stessa regione di `0x3B0000` (Serie A: marcatori a `+0x69B4`, al massimo 40 righe; assist a `+0x6CE0`), righe da `0x14`: u32 posizione, u32 id, u32 token del club, u32 posizione in classifica, u32 numero. Non cambiano quando si scrive una scheda (dopo la sincronizzazione della giornata 1 la slave mostrava ancora i suoi marcatori, `s2_S_gol_post.jpg`); alla giornata successiva il gioco le ricostruisce dalle voci giocatore di tutte le schede giocate (dopo la giornata 2 e la 3 della slave: 0 differenze tra righe memorizzate e somme delle voci, salvo il taglio a 40 righe). Quindi: copiando le voci i marcatori si correggono alla giornata dopo; copiando solo il punteggio resterebbero per sempre i marcatori della partita scartata (dedotto).
- Tabelle "solo club utente" `0x16Cxxxx`: circa 1.900 byte per giornata, statistiche dei giocatori del club utente (dedotto, non decodificate).

### Imprevisti

- Il 31/08 è "ultimo giorno di mercato": dopo "avanti" compare il sottomenu `Salta 1 ora / Avanti` (il primo Invio salta un'ora), poi una conferma "Avanzerai alla prossima giornata… Vuoi continuare?" con il cursore su `No`.
- Il controllo "partita dell'utente oggi" usato nei giri di avanzamento (schede con la data del giorno e il club utente) non ha visto la partita di Champions League della Roma del 09/09: i tasti di "avanti" hanno avviato la partita vera. Gioco chiuso con `Stop-Process` durante la partita (nessun salvataggio dopo le 21:08) e riavviato senza problemi. Causa del mancato riconoscimento non cercata.
- Nella slave un "Salta l'incontro" è finito nelle domande della conferenza stampa prima della prima partita (risposte diverse dalla prima, senza conseguenze per la prova).

### Non fatto

- Coppia B (Serie BKT nel mondo Roma dai risultati del mondo Benevento): non fatta per tempo.
- Giornata 3 nella master dopo il caso delle date diverse: non giocata (fermata dall'imprevisto della Champions League); la giornata 3 è stata giocata solo nella slave.
- Serie "precedente" delle righe esterne, cartellini, squalifiche, infortuni, significato di `+0x10E` e `+0x116`: non verificati.

## Esplorazione sincronizzazione — trapianto del mondo e trasferimenti IA (29/11/2026)

Spike, fase 3 (ramo `esplorazione-sync`), 23:01-23:55. Due avvii del gioco con `FL 2027 start.exe` e clic vero su `Ignora` (nessun crash); un arresto forzato durante una partita avviata per errore (sotto, "Imprevisti"). Strumenti nuovi: `tools\trworld.py` (sola lettura), `tools\trtransplant.py`, `tools\trtransfer.py` (scrivono solo con `--write`, dopo aver salvato il blocco). Dump in `dumps3\`, schermate `shots3\`, analisi `stage3\`, copie dei salvataggi `save_prove3\`, tutto in `.superpowers\spike\2026-11-29-esplorazione-sync\` (fuori da git). Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali.

Materiale di partenza: slot 3 = master (AS Roma, 31/08 ore 12:00, giornate 1-2 sincronizzate), slot 6 = slave (Cagliari, 31/08 ore 12:00, stesso calendario riordinato e stessi risultati di Serie A). Copia della cartella dei salvataggi all'inizio: `save_inizio_stage3\` (+ `.txt` con dimensioni, date, sha256).

### Differenze tra i due mondi al 31/08

Dump `M_0831_load` e `S_0831_load`, entrambi appena caricati, menu fermo. `caldump.py diff` e `resmap.py diff`, mappe in `stage3\diff_MS_0831*.txt`, `stage3\diffcat_MS_0831.txt`.

- **152.814 byte diversi** in 100.047 intervalli (32.453 uniti a 16 byte). Al giorno zero erano 51.154.
- Per struttura: schede giocatori 56.013 (19.140 giocatori toccati; dentro c'è anche la sorte del giorno zero: `+0x108` scadenza 12.423, `+0x117` 9.425); schede partita 30.185 (voci giocatore delle partite non di Serie A, ore e campo `+0x0C` a sorte) + 446 di punteggi (coppe, Champions, altre leghe: ogni mondo ha giocato le sue); record dei club `+0x154`-`+0x2EB` 17.995 (liste rosa, numeri di maglia, formazione) + righe di classifica `+0x2EC/+0x300/+0x314` 1.617; fogli squadra `0x0C36000`-`0x0CB7000` 11.584 (formazioni dei club IA); calendari e sorteggi di coppa 2.894; liste d'ordine delle classifiche 1.026; tabelle "solo club utente" e coda del blocco da `0x1642A30` 20.479; formazione dell'utente 213.
- **Mondo contro club utente**: con l'overlay scelto sotto, 22.326 byte (15%) restano della slave e 130.488 (85%) arrivano dalla master. Tutte le 110 posizioni in cui la master ha il token della Roma e la slave quello del Cagliari stanno nella coda da `0x1642A30` (98), nel calendario e nelle schede della Serie A (24) e nella lista d'ordine `0x0C15820` (1).
- **703 giocatori con club diverso** tra i due mondi, tutti agli stessi slot (26.475 su 26.475, stessi id): 299 spostati solo nella master, 302 solo nella slave, 87 in entrambe in modo diverso, 15 diversi già al giorno zero. La rosa del Cagliari (30 giocatori) è identica nei due mondi: né l'IA della master né l'utente della slave l'hanno toccata. L'IA della slave ha comprato per la Roma (Fumagalli, Amasifuén), cosa che nella master (Roma utente) non c'è.

### Overlay usato (zone che restano della slave)

| Nome | Zona | Perché |
|---|---|---|
| `tail` | `0x1642A30`-`0x1880000` (tranne gli 8 byte di `0x1877070`) | data, token del club utente, lista delle partite dell'utente, tabelle "solo club utente" (allenamento, sviluppo, contratti), budget, lista trasferimenti, messaggi, notizie, ultime partite dell'utente. Nel confronto dei due mondi questa zona è quasi tutta "club utente" (solo 14 intervalli su 326 sono nati dopo il giorno zero, tutti messaggi/notizie/liste dell'utente) |
| `formation` | `0x0CB7000`-`0x0CB8000` | formazione e tattica dell'utente |
| `league` | matrice della Serie A `0x0D6ACA4`-`0x0D6F9D4` + schede n. 380-759 | calendario con la partita dell'utente per prima; risultati già sincronizzati |
| `order` | `0x0C15820`-`0x0C15870` | lista d'ordine della Serie A con l'utente per primo |
| `clubflags` | record di Roma e Cagliari: `+0x28C`-`+0x293` e `+0x41C`-`+0x41F` | **segni del club utente nei record dei club**, trovati qui: `+0x41D` = `0x00` per il club utente, `0xFF` per tutti gli altri 730; `+0x28C` = `0x2DB` (731, "nessuno") e `+0x290` = `-11` per il club utente, mentre per un club IA `+0x28C` = indice del club e `+0x290` = id dell'allenatore (dedotto) |

Tutto il resto dalla master, comprese le schede dei giocatori del Cagliari e il record del Cagliari (salvo i campi sopra).

### Prova del trapianto

`trtransplant.py dumps3\M_0831_load.bin.z --pre dumps3\X1_pre.bin.z --write` con lo slot 6 caricato: 30.365 intervalli, 391.482 byte scritti (130.488 diversi), riletti uguali.

- **Menu e identità**: Cagliari utente, stemma e immagini del Cagliari, allenatore Luis Figo, budget della slave (`¥ 3.401.662.500`, valore in `0x16ECC04` = 27.213.300 della slave), `Schema di gioco` 3-3-2-2 della slave, rosa di 30, `Trattative`: "Al momento non hai trattative in corso".
- **Contratti**: `Trattative → La mia squadra` mostra per Caprile la scadenza 31/8/2027, cioè quella della **tabella contratti dell'utente** (`0x181C3BC`, slave), mentre la scheda del giocatore ha ora `+0x108` = 31/08/2029 (master). Per 18 giocatori del Cagliari su 30 la scadenza nella scheda e quella nella tabella dell'utente non coincidono più; anche `+0x120`-`+0x127` (gli 8 byte copiati nella tabella contratti) sono diversi in 29 su 30. Il gioco non ha protestato; cosa succede alla scadenza o al rinnovo non è stato provato.
- **Classifica e risultati**: uguali (risultati già sincronizzati); dopo le giornate righe dei club = classifica dalle schede (`resmap.py table`: 20 su 20).
- **Altri club**: `Database → Informazioni squadra → Atalanta` mostra la rosa della master (Pedro Velurtas, svincolato nella slave, c'è).
- **Notizie di calciomercato** (`Database`): mostrano i trasferimenti **della slave** (Copley in prestito al Nottingham Forest, Moura ai Tampines Rovers), non quelli della master che ora stanno nelle schede. Alla chiusura del mercato il gioco ha generato la notizia "Raya dall'Arsenal al Manchester City", trasferimento che esiste solo nella slave. Queste righe **non stanno nel blocco**: record da `0x30` byte in una piccola regione dell'heap (64 KB, indirizzo diverso a ogni sessione, una seconda copia altrove): u32 slot, u32 id, u32 club di arrivo, u32 club di partenza, u32 costo (÷100, in euro: 28.552 = ¥ 356.900.000), data, flag, puntatore. Si salvano nel file (stessa lista dopo il ricaricamento). Prestito o cessione: campo non decodificato.
- **Salvataggio e ricaricamento** (slot 7): blocco ricaricato = blocco scritto salvo 4 byte del puntatore. Menu uguale.
- **Avanzamento**: 31/08 → 19/09 (giornata 3, `Salta l'incontro`), 23/09 (giornata 4), 26/09 (5), 03/10 (6), 17/10 (Coppa Italia, turno 2), nessun blocco e nessun crash; il gioco ha riconosciuto ogni volta la partita del Cagliari come partita dell'utente (controller accanto al Cagliari) e gli avversari erano quelli del calendario.
- **Coppa Italia**: il sorteggio è quello della master (Venezia-Cagliari, n. 5480; nella slave era Cagliari-Frosinone, n. 5493). Il gioco ha giocato Venezia-Cagliari come partita dell'utente (2-3 dopo i supplementari), ma la striscia del menu mostrava come "Prossima" e poi come ultimo risultato **Udinese-Parma** (n. 5493 nel sorteggio della master). Causa: la **lista delle partite dell'utente** a `0x1642A40` (nella coda, quindi della slave) contiene i numeri partita: voci da `0x10` byte, u16 numero partita, u16 competizione, u32 turno, u32 (2), u32 token del club utente; voce vuota `ffffffff 00000037 00000003 ffffffff`. (Correzione: la nota "serie di eventi/obiettivi da `0x1642A3C`" è questa lista.)

**Verdetto (A)**: la slave che riceve il mondo intero della master, con l'overlay sopra, si carica, si salva, si ricarica e avanza (5 giornate di campionato e un turno di coppa) senza blocchi. Quello che resta incoerente sono le strutture in cui il club utente e il mondo si toccano.

### Dove club utente e mondo si toccano

1. **Record dei club** (`0xADF4CC + indice × 0x690`): segni del club utente `+0x28C`, `+0x290`, `+0x41D` per entrambi i club utente (risolto nell'overlay). Nei club IA della slave anche `+0x254`-`+0x260` (coppie u32 ?, u32 id: gli ultimi acquisti, dedotto; vuoti per un club utente).
2. **Schede dei giocatori del club utente** (mondo) contro **tabelle "solo club utente"** (coda): `+0x108` scadenza e `+0x120`-`+0x127` sono doppi; le schermate dell'utente leggono la tabella. Le tabelle sono indicizzate per slot del giocatore: con rose uguali nei due mondi (questo caso) gli slot coincidono; con una rosa diversa non si potrebbero tenere.
3. **Lista delle partite dell'utente** `0x1642A40` (coda) contro calendari e sorteggi (mondo): numeri partita. Va ricostruita dal calendario trapiantato.
4. **Notizie di calciomercato** fuori dal blocco: restano del mondo vecchio.
5. **Calendario della lega dell'utente** e lista d'ordine: l'utente è primo (risolto nell'overlay).

### Cosa è successo alla rosa del Cagliari

Stessi 30 giocatori negli stessi slot nei due mondi, quindi la rosa a schermo è giusta. Le schede vengono dalla master: scadenze (`+0x108`, sorte del giorno zero: 18 diverse), `+0x120`-`+0x127`, presenze e forma (`+0x10C`, `+0x10E`), `+0x116`, `+0x117`, `+0x11A`, `+0x125` sono quelle della master (il Cagliari della master è stato guidato dall'IA). Le tabelle dell'utente (contratti, allenamento, sviluppo) e la formazione sono quelle della slave.

Cosa il programma dovrebbe copiare slave → master per il club B (dedotto da quanto sopra): le schede dei giocatori del club B (tutti i campi, almeno club, contratto, `+0x120`, presenze), il record del club B (lista rosa `+0x14C`, numeri `+0x294`, conteggio `+0x426`, formazione; non i segni del club utente), il foglio squadra del club B (`0x0C36000`…), le partite del club B (risultato e voci, già fatto in fase 2) e, per ogni acquisto o cessione del club B, anche i record dell'altro club coinvolto e la notizia di mercato.

### Trasferimenti e prestiti dei club IA

Confronto della master tra il 01/08 (caricata) e il 31/08: 119 trasferimenti, 120 prestiti, 179 ingaggi di svincolati, 0 giocatori passati da un club agli svincolati. Campi della scheda che cambiano (percentuale dei giocatori, `stage3\master_only_moves.txt`):

| Campo | Trasferimento | Prestito | Svincolato ingaggiato |
|---|---|---|---|
| `+0xFC` club | nuovo club | club del prestito | nuovo club |
| `+0x108` scadenza contratto | nuova (73%) | invariata (contratto col proprietario) | nuova |
| `+0x12C` u32 (ingaggio o valore, dedotto) | cambia (86%) | invariato | cambia |
| `+0x130` club precedente (`0xFFFFFFFF` = nessuno) | club di partenza | **club proprietario** | resta `0xFFFFFFFF` |
| `+0x134` | invariato (club a inizio stagione; la nota "club di arrivo" era sbagliata) | invariato | invariato |
| `+0x138` data | data del trasferimento | invariata | data dell'ingaggio |
| `+0x13C` | `0x0000FFFF` | **fine del prestito** (u16 anno, u8 mese, u8 giorno: 31/12/2026) | `0x0000FFFF` |
| `+0x10C` bit 0-5 | `0x30` acceso | `0x30` acceso | — |
| `+0x11A` | 82% | `06` → `01` | — |
| `+0xCC`-`+0xD7` storico club | si aggiorna | si aggiorna | si aggiorna |

- **Prestito** = `+0x13C` con una data e `+0x130` = proprietario. **Opzione o obbligo di riscatto: non trovati** nella scheda (nessun altro campo distingue i prestiti); forse nel record di notizia fuori dal blocco o altrove, non cercato oltre.
- Fuori dalla scheda: **lista rosa nel record del club**, da `+0x14C`, 40 voci da 8 byte (u32 slot, u32 id), voci libere `(0xFFFF, 0)`; chi parte viene tolto e le voci dopo salgono, chi arriva va in coda. **Conteggio della rosa a `+0x426`** (u8). A `+0x294` 40 u16 paralleli alla lista (numeri di maglia, dedotto: chi arriva prende numeri come 60, 61, 62). Correzione: la "tabella globale posizione→id a `0xAEDC74`" di una nota vecchia è la lista rosa della Roma. Formazioni dei club IA nei record (`+0x294`…`+0x2EB`) e nei fogli squadra `0x0C36000`-`0x0CB7000`: cambiano anche loro, non decodificate. Budget dei club IA: non trovati. Notizie di mercato: fuori dal blocco (sopra).

### Prova di scrittura dei trasferimenti

Slot 6 (slave al 31/08) caricato, `trtransfer.py dumps3\M_0831_load.bin.z <id> --write` per tre movimenti avvenuti solo nella master: Christian Comotto (178102) Milan → Torino, trasferimento del 26/08; Federico Bergonzi (153957) Atalanta → Wolverhampton, prestito fino al 31/12/2026; Romano Floriani (148223) Lazio → EC Bahia, prestito.

- **Prima versione** (scheda + liste rosa, senza conteggio): salvato nello slot 8 e ricaricato, **il caricamento ha reso svincolati Comotto e Bergonzi** (`+0xFC` = `0xFFFFFFFF`, bit `0x08000000` di `+0x110` spento) e ha scritto il token del Milan nel campo club di un record fantasma subito dopo l'array dei giocatori (`0x0998410` = slot 26.475). Spiegazione (dedotta, coerente con quanto visto): il caricamento ricostruisce il club di ogni giocatore dalle liste rosa leggendo solo `+0x426` voci: il Torino con 34 ignorava la 35ª (Comotto), il Milan con 38 leggeva come 38ª la voce vuota (id 0 → slot fuori dall'array).
- **Seconda versione** (in più conteggio `+0x426` e numeri `+0x294`): salvata nello slot 8, ricaricata: blocco = scritto salvo 2 byte di `+0x113` e il puntatore. Dopo un "avanti" al 19/09 e la giornata 3 (`Salta l'incontro`): Comotto ancora al Torino, Bergonzi al Wolverhampton e **in campo** per il Wolverhampton (Wolverhampton-Burnley del 19/09, presenze 881 → 882), Floriani al Bahia; lista e conteggio del Torino 35, del Milan 37. Nessun blocco.
- **Ma le schermate della rosa non seguono**: `Database → Informazioni squadra → Torino → Rosa squadra` mostra 34 giocatori senza Comotto, sia subito dopo la scrittura sia dopo salvataggio e ricaricamento; il Milan mostrava ancora 38. Quindi la schermata della rosa dei club IA legge un'altra struttura (probabilmente il foglio squadra `0x0C36000`…, dove stanno liste di indici di formazione, dedotto; non trovata). Comotto non ha giocato nella giornata 3 (non dice niente: non giocava neanche nella master).

Verdetto (B): i campi della scheda, la lista rosa e il conteggio bastano perché il trasferimento regga al salvataggio, al caricamento e a una giornata, e un prestito è stato schierato dal nuovo club; per un trasferimento completo mancano la formazione/foglio squadra dei due club (schermata della rosa), il budget e la notizia di mercato.

### Svincolati, ritiri, giovani

Nessun giocatore nuovo e nessuno sparito al 31/08: stessi 26.475 id agli stessi slot nei due mondi. In agosto la master ha ingaggiato 179 svincolati, la slave 192; nessun club ha svincolato giocatori. Ritiri e giovani non ancora visti (probabilmente a fine stagione).

### Imprevisti

- **Partita vera avviata per errore** (23:20): `run2.ps1` ha mandato `invio, giù×3, invio` mentre il menu stava ancora cambiando giorno: il primo invio è andato perso, il secondo ha aperto il sottomenu e l'ultimo ha scelto `Prossima partita`. Gioco chiuso con `Stop-Process` durante la presentazione delle squadre (nulla salvato dopo le 23:15), riavviato senza problemi. Da lì in poi `stage3\safeskip.ps1`: legge i pixel del sottomenu (testo rosso sulla riga `Prossima partita`, sfondo chiaro sulla riga `Salta l'incontro`), manda `giù×3`, controlla che la riga rossa sia `Salta l'incontro` e solo allora preme invio. Un secondo invio andato nella schermata pre-partita (`Calcio d'inizio`) è stato annullato con `Indietro` + `Sì`.

### Stato finale

Slot 1, 2, 4, 5: giorno zero (sha256 uguali a `save_giorno0\`). Slot 3 (master 31/08) e slot 6 (slave 31/08): mai sovrascritti. Slot 7 (`ML00000006`): slave trapiantata al 31/08 (`0a973411…`). Slot 8 (`ML00000007`, nuovo): slave al 31/08 con i tre trasferimenti replicati, seconda versione (`fc3f600d…`). Copie in `save_prove3\`, elenco finale in `save_fine_stage3.txt`. Gioco chiuso con `WM_CLOSE` dal menu principale, `awake.py` fermato.

### Domande aperte

- La struttura che usa la schermata `Rosa squadra` dei club IA (foglio squadra?) e la formazione dei club IA.
- Opzione di riscatto dei prestiti, budget dei club IA, tipo (prestito/cessione) nel record di notizia.
- Cosa fa il gioco alla scadenza di un contratto quando scheda e tabella dell'utente non coincidono.
- Come ricostruire la lista delle partite dell'utente (`0x1642A40`) dopo un trapianto.

## Esplorazione sincronizzazione — tempo e trapianto con salto di data (29/11/2026)

Spike, fase 4 (ramo `esplorazione-sync`), 29/11 23:55 - 30/11 00:45. Due avvii del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash; un blocco del gioco (sotto, "Imprevisti"), arresto forzato e riavvio. Strumenti nuovi: `tools\tmtime.py` (sola lettura), `tools\tmtransplant.py`, `tools\tmunplay.py`, `tools\tmclubb.py` (scrivono solo con `--write`, dopo aver salvato tutto il blocco). Dump in `dumps4\`, schermate `shots4\`, appunti e registri dell'osservatore in `stage4\`, copie dei salvataggi in `save_prove4\`, tutto dentro `.superpowers\spike\2026-11-29-esplorazione-sync\` (fuori da git). Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali.

Materiale: slot 3 = master (AS Roma, 31/08), slot 6 = slave (Cagliari, 31/08), stesso calendario di Serie A (riordinato) e stessi risultati fino alla giornata 2. Copia della cartella dei salvataggi all'inizio: `save_inizio_stage4\` (+ `.txt`).

### Come "avanti" muove il tempo (master, 31/08 → 26/09)

Osservatore: `tmtime.py watch` legge in continuazione i 12 byte della data (`0x1642A2C`, circa 3 µs per lettura) e registra ogni cambio con l'ora.

**Campi della data**: `0x1642A2C` u16 giorno dell'anno (da 0), `0x1642A2E` u16 anno, `0x1642A30` u32 giorni dell'anno (365), `0x1642A34` data (u16 anno, u8 mese, u8 giorno).

**Fermate viste**:

| Fermata | Motivo | Prevista dalle schede partita? |
|---|---|---|
| 31/08 (caricato) | ultimo giorno di mercato: sottomenu `Salta 1 ora / Avanti`; `Salta 1 ora` mostra un conto alla rovescia e sposta l'ora di 1; `Avanti` chiede conferma ("Il periodo di trasferimento terminerà", cursore su `No`) | – |
| 09/09 | Champions League, fase a campionato, Sturm Graz-Roma (n. 5777), prima un lungo filmato | sì |
| 16/09 | Champions League, Roma-Malmö (n. 5795) | sì |
| 19/09 | Serie A giornata 3, Roma-Atalanta (n. 400) | sì |
| **22/09** | **nessuna partita**: "Annuncio selezione squadra nazionale" (si vede in `Programma`); il sottomenu ha solo `Avanti` | **no** (sta nell'agenda, sotto) |
| 23/09 | Serie A giornata 4, Fiorentina-Roma; dopo `Avanti` dal 22/09 un filmato con la dirigenza ("per la vittoria serve un cambiamento") | sì |
| 26/09 | Serie A giornata 5, Roma-Milan | sì |

- **Cosa ferma l'avanzamento**: le partite dell'utente di ogni competizione e gli eventi senza partita dell'agenda (annuncio delle convocazioni in nazionale). Le offerte dell'IA per giocatori dell'utente (notizia "Un'offerta per Mile Svilar") non fermano nulla. **Un messaggio che chiede risposta non ferma l'avanzamento ma ne blocca la partenza**: con la risposta a un rinnovo in attesa, `Avanti` chiede "Ci sono delle trattative per la proroga del contratto in attesa di risposta. Se non rispondi a un'offerta, le condizioni proposte verranno accettate automaticamente. Vuoi davvero continuare?" (cursore su `No`); con `Sì` l'avanzamento è partito e il rinnovo è stato accettato da solo.
- **`Salta l'incontro` gioca la giornata e prosegue fino alla fermata successiva** nella stessa azione (dal 09/09 al menu del 16/09).
- **Passi di un giorno: nessuno trovato.** Nei giorni senza partita il sottomenu ha solo `Avanti`; solo l'ultimo giorno di mercato offre `Salta 1 ora`. Nessuna impostazione vista per avanzare giorno per giorno (non provata `Stop durante la finestra mercato`). Interrompere un avanzamento in corso: in pratica impossibile, il salto 31/08 → 09/09 dura **0,2 s** nel blocco.
- **La data non scorre giorno per giorno.** Il blocco passa solo per i giorni in cui succede qualcosa a qualcuno (partite di altre competizioni): 31/08 → 01/09 → 08/09 → 09/09; 09/09 → 10 → 12 → 15 → 16/09; 16/09 → 17 → 19/09; 19/09 → 21 → 22/09; 23/09 → 26/09. Circa 0,1 s per passo. L'osservatore ha visto ogni data scritta; i giorni vuoti (02-07/09) non vengono mai scritti.
- **Prossima fermata letta dalla memoria**: la prossima partita dell'utente è la scheda partita non giocata con la data più vicina in cui il club utente è casa o ospite. **Le schede partita continuano oltre la n. 5759**: la fase a campionato della Champions League (competizione `0x403`) ha numeri da 5777, stessa forma, stessa formula `0xE9FF18 + n × 0x254`. Per questo `today.py` della fase 2 non aveva visto la partita di Champions del 09/09. Leggendo tutte le schede (`tmtime.py next`): 5 fermate per partita su 5 previste esattamente (09/09, 16/09, 19/09, 23/09, 26/09).
- **Agenda** (nuova): da `0x182157C`, voci da `0x20` byte: u32 tipo, data (u16 anno, u8 mese, u8 giorno), u32 numero partita, u32 competizione, u32 turno, u32 (2 o 3), u32 token dell'avversario, u32 extra. Nella master al 26/09: 19/08 (tipo 4, preliminare di Champions), 21/08 (tipo `0x0E`, senza partita, extra `0x16`), 22/08 (tipo 1), 26/08, 27/08 (`0x0E`), 31/08 (`0x0E`, extra 5), 09/09 e 16/09 (tipo 4), 19/09 (tipo 7), **22/09 (tipo `0x0E`, extra `0x16`)**, 26/09 (tipo 7), 29/09 (tipo 4). Le voci di settembre non c'erano nel dump del 31/08 e c'erano in quello del 19/09 (scritte all'inizio del mese, dedotto). Le partite di campionato in trasferta (29/08, 23/09) mancano: il significato dei tipi non è chiaro. Tipo `0x0E` con extra `0x16` = annuncio delle convocazioni (visto a schermo per il 22/09). Regola provata su questa corsa: prossima fermata = la prima tra la prossima partita dell'utente (schede) e la prossima voce di tipo `0x0E` dell'agenda: 6 fermate su 6.
- **Calendario per giorni dell'utente** (correzione della fase 3): la tabella a `0x1642A40` ha **una voce da `0x10` byte per ogni giorno dell'anno** (indice = giorno dell'anno da 0, 365 voci): u16 numero partita, u16 competizione, u32 turno, u32 2, u32 token del club utente; vuota = `ffffffff 37 3 ffffffff`. La voce 289 (17/10) è la Coppa Italia: nella fase 3 conteneva la partita n. 5493 della slave invece della n. 5480 della master, da qui la striscia sbagliata (Udinese-Parma). `tmtransplant.py` la ricostruisce dalle schede del mondo nuovo; dopo il trapianto la striscia mostrava giusto `Venezia - Cagliari 17/10`.

### Impostazione della prova con salto di data

- Master: avanzata come sopra; dump a ogni fermata (`dumps4\M_0909_stop` … `M_0926_stop`); salvata al 26/09 nello slot 9 (`ML00000008`).
- Slave (slot 6, 31/08, ultimo giorno di mercato): due azioni dell'utente. (i) Rinnovo del contratto di Elia Caprile (5 anni, condizioni proposte dal gioco): nell'ultimo giorno di mercato la trattativa "dura 2 ore" e consuma subito 2 ore dell'orologio (12:00 → 14:00); la risposta arriva subito ("I termini di rinnovo del contratto sono stati finalizzati", in attesa della risposta dell'utente). (ii) Raphael Kofler inserito nella lista dei trasferimenti. Un'offerta d'acquisto a un club IA non è stata fatta: nell'ultimo giorno di mercato si risolve in poche ore, quindi non resta in sospeso per giorni. Salvata nello slot 10 (`ML00000009`, 31/08 14:00), dump `S_0831_pend`.
- **Controllo**: la stessa slave avanzata normalmente: dal 31/08 è arrivata **direttamente al 19/09** (passando per gli stessi giorni della master: 01, 08, 09, 10, 12, 15, 16, 17, 19/09), nessuna fermata in mezzo; il rinnovo di Caprile è stato accettato da solo (notizia "Favorito del club riconfermato", scadenza 2031). Dump `S_0919_ctrl`. Quindi Dm = 19/09: la master alla fermata del 19/09 ha la partita del Cagliari del giorno (Napoli-Cagliari) ancora da giocare, come la slave di controllo.

### Caso X: salto 31/08 → 19/09 senza partite del Cagliari nell'intervallo

`tmtransplant.py dumps4\M_0919_stop.bin.z --write` con lo slot 10 caricato: overlay della fase 3 + data della master + calendario per giorni ricostruito (cambiata 1 voce: giorno 289, n. 5493 → n. 5480) + risultati della lega dell'utente copiati per le partite senza il club utente (0 qui: la giornata 3 era ancora da giocare). 33.457 intervalli, 175.562 byte diversi, riletti uguali.

- **Subito dopo**: `Programma` giusto (19/09 Napoli-Cagliari, 22/09 annuncio delle convocazioni, 23/09 Cagliari-Udinese, 26/09 Frosinone-Cagliari); striscia del menu giusta (19/09 Napoli). Classifica e risultati giusti senza scrivere le righe esterne (stessi risultati fino al 31/08, nessuna partita di Serie A in mezzo). La schermata del menu non si ridisegna da sola (come nelle fasi precedenti).
- **Rosa del Cagliari: quella della master**, 29 giocatori: nella master l'IA aveva ceduto Nicola Grandu l'ultimo giorno di mercato. Il budget ingaggi è passato da ¥ 133.912.500 a ¥ 157.475.000 (ricalcolato dagli ingaggi della rosa, dedotto). Le tabelle dell'utente restano indicizzate per slot: con un giocatore in meno la voce di Grandu resta nelle tabelle (non controllato cosa succede).
- **Prima prova: blocco del gioco.** Salvato nello slot 11 (l'elenco mostrava "19/9/2026 14:00": l'ora dell'ultimo giorno di mercato era rimasta), ricaricato (blocco = scritto salvo 56 byte del caricamento), `Salta l'incontro`: Napoli 3-0 Cagliari giocata, poi al posto della classifica una schermata provvisoria "@@Common/CmnStandingsFlow / @@proceed"; dopo `Conferma` schermo vuoto con la rotellina, data ferma al 19/09, gioco "Responding" ma fermo per più di un minuto. Arresto forzato.
- **Causa (dedotta da una prova sola)**: lo **stato del tempo nella coda del blocco**. La coda (`0x1642A30`-`0x1880000`) restava della slave al 31/08 ore 14:00, cioè nell'"ultimo giorno di mercato": ore mancanti alla chiusura `0x1795DCC` (0x0A), segni di finestra `0x1795D50`, `0x17894A8`, `0x1789518`, seconde copie della data `0x1674DA4` e `0x178948A`, intervalli di date `0x1872AB7`, `0x182447D`, `0x17894C2`. Sono i byte della coda che un avanzamento normale 31/08 → 19/09 ha cambiato nella slave e che sono uguali nella master al 19/09 (229 byte in 97 intervalli in tutto; questi 9 intervalli sono quelli non legati ai giocatori o ai messaggi). Elenco in `tmtransplant.TIMESTATE`.
- **Seconda prova con `--timestate`** (quei 9 intervalli presi dalla master): dopo la scrittura il sottomenu era ancora `Salta 1 ora / Avanti` (il menu in memoria non legge il blocco), quindi salvato nello slot 12 e ricaricato: l'elenco mostrava "19/9/2026" senza ora; sottomenu da giorno di partita; `Salta l'incontro`: Napoli 4-0 Cagliari, classifica normale, fermata al 22/09 (convocazioni) come nella master, poi filmato "Inaugurazione campionato Capitolo 3" e 23/09: Cagliari 0-2 Udinese, poi 26/09. **Nessun blocco**, avversari giusti, striscia giusta (Coppa Italia 17/10 Venezia-Cagliari).
- **Trattative in sospeso**: il rinnovo di Caprile (risposta in attesa) era ancora elencato dopo il trapianto ("I termini di rinnovo… finalizzati"); al primo avanzamento dopo il salto è stato **annullato** ("Le rinegoziazioni per il contratto sono state annullate", scadenza rimasta 31/8/2027), mentre nel controllo era stato accettato. Kofler è rimasto nella lista dei trasferimenti (la lista sta nella coda). I giorni saltati non hanno contato per le trattative: la scadenza "2 ore" del 31/08 si è chiusa con un annullamento.
- **Contratti a schermo**: la scadenza mostrata per Caprile (31/8/2027) è quella della slave prima del salto; nella scheda del giocatore (dalla master) c'è il 31/08/2029 (sorte del giorno zero). Nella coda non c'è nessuna copia del 31/08/2027 vicino all'id di Caprile: la voce a `0x181C1C4` (slot, id, 8 byte, data 01/07/2026) non è la scadenza, e i suoi 8 byte non coincidono con `+0x120`-`+0x127` della scheda neanche nella slave di controllo (0 su 30). Quindi: la schermata legge la scadenza da un posto che non è né la scheda né la coda (fuori dal blocco, dedotto, come le notizie di mercato), e quella copia resta della slave anche dopo salvataggio e ricaricamento. La regola "chi si scrive da chi" non è stata trovata.
- **Giocatori del Cagliari: salto contro controllo** (`X_written` contro `S_0919_ctrl`, 29 giocatori). Le schede vengono dalla master, dove il Cagliari ha vissuto gli stessi giorni guidato dall'IA, quindi le cose del tempo ci sono: condizione `+0x116` 85 → 100 sia nel controllo sia nel salto (recupero non saltato), crescita `+0x119` uguale. Diversi: `+0x10E` (forma, controllo 236-248, salto 228-232), `+0x10C` presenze (13), `+0x125` (±1-2), `+0x117` (sorte del giorno zero), `+0x108` scadenza (17, sorte), `+0x120`-`+0x125` (28). **Saltato davvero dal salto: le tabelle dell'utente nella coda**, che restano al 31/08: tabella a `0x16BF000`-`0x16C4FFF` (circa 2.600 byte in 19 giorni), contatore u32 per giocatore a `0x16EE868` (passo `0x34`), che nel controllo cresce di 36-144 in 19 giorni, sempre multipli di 9 (punti di allenamento, dedotto), più messaggi e liste. La master non ha queste tabelle per un club IA, quindi **non si possono copiare dalla master**; si potrebbero solo stimare dai giorni passati (dedotto, non provato).

### Caso Y: salto 31/08 → 23/09 con una partita del Cagliari nell'intervallo

`tmtransplant.py dumps4\M_0923_stop.bin.z --timestate --user-results --write` (slot 10), poi `reswrite.py ext 0x12` (righe della classifica fuori dal blocco). Copiate 10 partite (giornata 3 compresa Napoli-Cagliari giocata dall'IA della master).

- **La partita risulta giocata nella slave con il risultato dell'IA**: `Programma` mostra 19/09 Napoli 0-0 Cagliari.
- **Riparazione provata** (`tmunplay.py 400 --from dumps4\Y_pre.bin.z --date-from dumps4\M_0919_stop.bin.z --write`, poi `reswrite.py ext 0x12`): flag giocata e punteggio/voci giocatore della scheda n. 400 presi dalla slave di prima (non giocata), righe di classifica dei club ricalcolate dalle schede (2 cambiate: Napoli e Cagliari), data e i 9 intervalli del tempo riportati al 19/09 (dalla master al 19/09). Salvato nello slot 13, ricaricato: sottomenu da giorno di partita, "Prossima" Napoli 19/09. `Salta l'incontro`: **il gioco ha giocato Napoli-Cagliari come partita dell'utente** (3-0, controller), le altre 4 partite della giornata mostrate con i risultati della master (non rigiocate); poi fermata al 22/09. Classifica: righe dei club = classifica dalle schede per 20 club su 20. Nessuna altra scheda già giocata cambiata; nuova solo la n. 400.
- **Resta sbagliato**: i dati dei giocatori della partita dell'IA non tornano indietro, quindi contano due volte (contatore `+0x10C` di Caprile: 982 al 31/08, 983 dopo la partita dell'IA, 984 dopo quella dell'utente; così per tutti quelli che hanno giocato entrambe); probabilmente anche forma e condizione (non misurato); i marcatori della partita dell'IA restano nelle classifiche marcatori fino alla giornata dopo (fase 2). Il mondo torna indietro di 4 giorni: le partite delle altre competizioni dal 19 al 22/09 erano già giocate e non sono state rigiocate, ma cosa fa il gioco con gli eventi senza partita di quei giorni (agenda, messaggi) non è stato controllato.
- Giudizio: rimettere "non giocata" una partita del club B si può (scheda + righe dei club + righe esterne + data e stato del tempo), con il difetto dei dati dei giocatori. La strada più pulita resta quella della fase 2: giocare la partita di B nella slave prima che la master superi quella data e mandare il risultato alla master dopo ("arrivo in ritardo").

### Club B rimandato nella master

Sorgente: la slave del caso X dopo le giornate 3 (Napoli 4-0 Cagliari) e 4 (Cagliari 0-2 Udinese), con Ivan Sulev svincolato (`La mia squadra` → `Svincola`, liquidazione ¥ 787.500), dump `S_P3_0926`. Formazione non cambiata (tempo). Destinazione: master slot 9 (26/09), dove le due partite le aveva giocate l'IA (Napoli 0-0, Cagliari 0-1).

1. `reswrite.py copy dumps4\S_P3_0926.bin.z 0x12 --md 2,3 --only 0x00500016 --events --table --ext --write`: 2 schede (n. 404 ← 400, n. 414 ← 410, accoppiate per club), 3 righe di club (Napoli, Cagliari, Udinese), righe esterne (113 byte).
2. `tmclubb.py dumps4\S_P3_0926.bin.z 0x00500016 --write`: schede intere (`0x17C`) dei 29 giocatori che sono del Cagliari in uno dei due mondi (Sulev compreso, ora svincolato), record del club `+0x14C`-`+0x28B`, `+0x294`-`+0x2EB` e conteggio `+0x426` (29 → 28). 46 intervalli, 226 byte.

Controlli nella master:
- Menu: classifica con Napoli 9 punti (4-0 sul Cagliari), Udinese 6.
- `Database → Informazioni squadra → Serie A TIM → Cagliari Calcio`: **rosa di 28 senza Sulev**, ordinata come una formazione (Radunović portiere in testa). Diversamente dalla fase 3 (dove la rosa del Torino non seguiva la lista) qui la schermata è giusta: in più sono stati copiati i dati di formazione del record del club (`+0x154`-`+0x2EB`). Dedotto: la schermata della rosa dei club IA legge la formazione nel record del club, non solo la lista `+0x14C`.
- Salvato nello slot 14 (`ML0000000D`), ricaricato: blocco = scritto salvo 5 byte (caricamento).
- Un "avanti" (giornata 5, Roma-Milan 1-1 saltata): Frosinone 0-0 Cagliari giocata dall'IA con 11 giocatori della rosa scritta (Caprile, Adopo, Kofler, Zé Pedro, Winks, Fazzini, Gagliardini, Sugawara, Felici, Carlos, Nzola); Sulev svincolato (`+0xFC` = `0xFFFFFFFF`) e non in campo; righe dei club = classifica dalle schede 20 su 20; data 29/09. Nessun blocco.
- Non controllati: la pagina di Sulev tra gli svincolati, la notizia di mercato dello svincolo (fuori dal blocco), il foglio squadra `0x0C36000`… (non scritto), i budget.

### Imprevisti

- Un blocco del gioco (caso X, prima prova, causa sopra): `Stop-Process`, riavvio senza problemi. Nella seconda prova con lo stato del tempo copiato nessun blocco.
- Il sottomenu di avanzamento non legge il blocco dopo una scrittura: dopo il trapianto restava `Salta 1 ora / Avanti` finché non si è salvato e ricaricato.
- La schermata della slave dopo il salvataggio dello slot 11 mostrava "L'attuale posizione in classifica di Cagliari Calcio è: 161" (classifica mondiale dei club, dedotto; non controllato).

### Stato finale

Slot 1, 2, 4, 5: giorno zero (sha256 uguali a `save_giorno0\`). Slot 3 e 6: mai scritti. Nuovi: slot 9 `ML00000008` master al 26/09; slot 10 `ML00000009` slave al 31/08 14:00 con rinnovo in attesa e Kofler in lista; slot 11 `ML0000000A` slave trapiantata al 19/09 senza stato del tempo (si blocca dopo la prima partita); slot 12 `ML0000000B` slave trapiantata al 19/09 con stato del tempo; slot 13 `ML0000000C` caso Y riparato (19/09, Napoli-Cagliari non giocata); slot 14 `ML0000000D` master al 26/09 con la parte del Cagliari scritta dalla slave. Copie in `save_prove4\`, elenco in `save_fine_stage4.txt`. Gioco chiuso con `WM_CLOSE` dal menu principale, aiutanti fermati.

### Domande aperte

- Da dove la schermata `La mia squadra` prende la scadenza del contratto (non dalla scheda né dalla coda).
- Significato dei tipi dell'agenda (`0x182157C`) e perché mancano le partite in trasferta; se esistono altre fermate senza partita oltre alle convocazioni.
- Stato del tempo nella coda: l'elenco `TIMESTATE` viene da un solo confronto; altri periodi (finestra di gennaio, fine stagione) avranno altri byte.
- Tabelle dell'utente saltate dal salto (allenamento, contatore a `0x16EE868`): come stimarle.
- Offerta d'acquisto in sospeso su più giorni (fuori dall'ultimo giorno di mercato): non provata.
- Formazione scelta dall'utente della slave e foglio squadra del club B nella master.

## Esplorazione sincronizzazione — affari del club utente (30/11/2026)

Spike, fase 5 (ramo `esplorazione-sync`), 30/11 00:46-01:58. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash, nessun blocco. Strumenti nuovi: `tools\dealmap.py`, `tools\dealscan.py` (sola lettura), `tools\dealwrite.py` (scrive solo con `--write`, dopo aver salvato tutto il blocco). Dump in `dumps5\`, schermate `shots5\`, confronti e appunti in `stage5\`, copie dei salvataggi in `save_prove5\`, rapporto `stage-5-report.md`, tutto dentro `.superpowers\spike\2026-11-29-esplorazione-sync\` (fuori da git). Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali. Copia della cartella dei salvataggi all'inizio: `save_inizio_stage5\` (+ `.txt`).

Materiale: slot 3 = master AS Roma al 31/08/2026 ore 12:00, ultimo giorno di mercato. Ogni passo di trattativa dura 2 ore di gioco e la finestra chiude alle 24:00, quindi un affare si chiude in 2-4 ore. Lo slot 3 è stato caricato tre volte e mai sovrascritto.

**Diff pulito**: l'affare viene scritto tra il `Sì` e la schermata "Informazioni" ("Ora disponi di …"); le 2 ore di mondo (trasferimenti dell'IA, circa 20.000 byte) arrivano dopo la conferma di quella schermata. Il dump fatto sulla schermata "Informazioni" contiene solo l'affare (442 byte per l'acquisto).

**Denaro**: valore memorizzato × 12.500 = yen a schermo, per budget (`0x16ECC04`), ingaggi, costi.

### Cosa offrono i menu

`Gestione squadra → Trattative`: `La mia squadra` (giocatori propri, offerte ricevute, rinnovo, `Politica trasferimenti`, `Svincola`), `Altre squadre` (trattative in corso), `Ricerca avanzata` (filtro per club → giocatore). Menu del giocatore di un club IA: `Avvia trattative per trasferimento`, `Richiesta prestito 1 anno`, `Richiesta prestito 6 mesi`.

- **Trasferimento**: `Costo di trasferimento`, `Solidarietà`, `Gioc. da scambiare` (casella: si sceglie un proprio giocatore), `Ingaggio annuale`, `Anni di contratto` (scadenza = 31/8 + anni), `Costo di rescissione`, `Bonus presenze`, `Bonus vittoria`, `Zero gol subiti`.
- **Prestito (6 mesi → 31/12/2026, 1 anno → 30/6/2027)**: `Costo di trasferimento` (costo del prestito), `Opzione di riscatto` (casella), `Costo trasfer. (riscatto)`, `Ingaggio annuale (acquistando un gioc.)`. **Niente obbligo di riscatto, niente quota d'ingaggio**: "Il club a cui è stato ceduto in prestito pagherà il suo ingaggio".
- **Scambio**: un giocatore come contropartita, sulla schermata del trasferimento; il costo scende (Sugawara da ¥ 2.407.687.500 a ¥ 1.116.812.500 con Vásquez).
- Svolgimento: offerta (2 ore) → risposta (messaggio + voce in `Altre squadre`: accettata, rilancio "Riproponi gli stessi termini" con costo più alto, o fallita) → `Accetta termini` (2 ore) → fatto. Un prestito è stato rifiutato dal giocatore ("temeva che non gli offrissimo occasioni").
- Offerte ricevute: in `La mia squadra` (Pellegrini: Al Ahli ¥ 2.338.937.500). `Accetta termini` chiede "Lorenzo Pellegrini sarà svincolato" (traduzione sbagliata: è la cessione).
- `Politica trasferimenti`: `Club offerenti` (`Aperto a offerte` / `Rifiuta tutte`), `Inserisci nella Lista dei trasferimenti`, `Aperto a offerte ragionevoli`, `Inserisci nella Lista dei prestiti`.

### Affari fatti

| Affare | Giocatore | Dump | Valori |
|---|---|---|---|
| acquisto | Yerry Mina (61468, slot 734) Cagliari → Roma | `A1_pre`, `A1_info`, `A1_post` | rilancio accettato: ¥ 2.804.825.000, ingaggio ¥ 297.475.000, 2 anni |
| cessione | Lorenzo Pellegrini (108096, slot 1193) Roma → Al Ahli (`0x015141CB`) | `B1_*` | ¥ 2.338.937.500 |
| prestito in entrata con opzione | Zé Pedro (126063, slot 733) Cagliari → Roma, 1 anno | `C1_pre`, `C1_info`, `R_0909` | ¥ 818.387.500 (rilancio), opzione ¥ 1.689.937.500, ingaggio se riscattato ¥ 243.787.500 |
| scambio | Sugawara (124124, slot 739) entra, Devis Vásquez (120137, slot 1175) esce | `E1_*` | ¥ 1.116.812.500, ingaggio ¥ 248.437.500, 4 anni |
| svincolo | Giorgio De Marzi (174258) il 09/09 | `F1_*` | liquidazione ¥ 7.025.000 |
| prestito in uscita | Antonio Arena (177174, slot 1198) Roma → Cagliari, 1 anno; carriera del giorno zero (slot 1), Arena e Paratici in lista prestiti, `Avanti` 01/08 → 04/08 → 18/08: offerta del Cagliari | `L0_load`, `D1_pre`, `D1_info`, `D1_post`, `D1_0819` | ¥ 25.600.000, fine 30/6/2027, senza opzione; "Continueremo noi a pagare il suo ingaggio". Nell'ultimo giorno di mercato (Rensch, Lulli, 5 ore) nessuna offerta |

**Prestito in uscita: due tempi, esiste uno stato intermedio.** Fuori dall'ultimo giorno di mercato la conferma ("Hai ceduto Antonio Arena", + ¥ 25.600.000) scrive solo budget, una riga dei conti (`0x16EF2E4`: + 2.048, tipo 2 = prestito, come per il prestito in entrata) e una voce di evento (`0x1819980`, tipo `0x6F`, 18/08). `Altre squadre` mostra "Accetta termini: Prestito — Il trasferimento avverrà il 8/19". **Il giocatore si sposta al cambio di giorno (19/08)**: scheda `+0xFC` Cagliari, `+0x130` Roma (proprietario), `+0x13C` 30/06/2027, `+0x10C |= 0x30`, `+0x117`/`+0x11A` cambiati, coppia `0002:C002` dello storico tolta; ingaggio e contratto invariati. Lista della Roma chiusa (33 → 32), Cagliari in coda (30 → 31, maglia 11), foglio del Cagliari aggiornato, **formazione dell'utente: indice 27 tolto** (stessa regola della cessione). **Tabelle dell'utente: le righe delle 8 tabelle "a riempimento" restano** (il giocatore è ancora della Roma), le tre copie `0x6C` della lista lo tolgono, la tabella di stato `0x17B5AB4` sposta la sua riga in fondo con stato **C2** (lo stesso codice del prestito in entrata; le altre righe salgono). La voce di evento viene cancellata allo spostamento. Nell'ultimo giorno di mercato invece lo spostamento è immediato (dedotto dall'acquisto). Per analogia anche gli altri affari in un giorno normale sono probabilmente "accordo subito, spostamento al cambio di giorno" (dedotto). Slot 18 (`ML00000011`) = questa carriera al 19/08.

### Scheda del giocatore

| Campo | Acquisto | Cessione | Prestito in entrata | Scambio (entra / esce) | Svincolo |
|---|---|---|---|---|---|
| `+0xFC` club | club utente | acquirente | club utente | utente / altro club | `0xFFFFFFFF` |
| `+0x130` | club venditore | club utente | **club proprietario** | venditore / utente | club utente |
| `+0x108` scadenza | dall'offerta | nuova (dell'acquirente) | invariata | offerta / invariata | `0x0000FFFF` |
| `+0x12C` **ingaggio annuale** (× 12.500 yen) | dall'offerta | nuovo | invariato | offerta / nuovo | – |
| `+0x138` data | data dell'affare | data | **invariata** | data | – |
| `+0x13C` fine prestito | `0x0000FFFF` | – | **30/06/2027** | – | – |
| `+0x10C` bit bassi | `\|= 0x30` | `\|= 0x30` | `\|= 0x30` | `\|= 0x30` | – |
| `+0x11A` | – | – | 0 → 1 | – | – |
| `+0xC0..+0xFB` storico | coppia `0003:02C0` aggiunta | ultime coppie riscritte | `0003:02C0` aggiunta | aggiunta / tolta | 3 coppie cancellate |

- `+0x12C` è l'ingaggio annuale (verificato su 4 giocatori). Lista prestiti = bit `0x04` di `+0x11A` (Rensch 00 → 04).
- **Opzione di riscatto: non memorizzata** né nella scheda né nel blocco. Ricerca in tutto il processo del costo (135.195, 13.519.500, 1.351.950, il valore in yen): nessun risultato. Unica traccia: un nodo fuori dal blocco `(slot, id, 31/08/2028, 19.503)` = scadenza e ingaggio del contratto dopo il riscatto. Nessuna scadenza dell'opzione, nessuna voce nell'agenda.
- **Fine del prestito**: solo `+0x13C` (+ proprietario `+0x130`, `+0x11A` = 1). Nessuna voce nell'agenda `0x182157C`, nessuna copia nella coda. Il rientro a fine prestito non è stato osservato (il più corto finisce il 31/12/2026).

### Record dei club

- Lista rosa `+0x14C` (chi parte viene tolto e la lista si chiude, chi arriva va in coda) e conteggio `+0x426`.
- **Correzione (fasi 3 e 4): i numeri di maglia sono u16 × 40 a `+0x29A`, paralleli alla lista**, non a `+0x294`. `+0x294` è un u16 (Roma 6, Cagliari 29), `+0x296` un u32 `0xFFFFFFFF`. Chi arriva prende il numero libero più basso (dedotto: Mina 6, Zé Pedro 7 lasciato da Pellegrini, Sugawara 6). `trtransfer.py` spostava l'array sbagliato di 3 voci; `tmclubb.py` copia `+0x294..+0x2EB` intero ed è giusto.
- **Denaro dei club IA: nessun campo cambia** nell'acquisto (il record del Cagliari cambia solo in lista, numeri, conteggio).
- **Foglio squadra del club IA** (zona `0x0C36000`-`0x0CB7000`; Cagliari: intestazione a `0x0C4FFB8`, lista a `0x0C4FFCC`): stessa forma della formazione dell'utente (sotto). Il gioco lo aggiorna nell'affare. La schermata `Database → Informazioni squadra → Rosa squadra` di un club IA legge questa lista (provato nella parte 2: risolve il mistero della fase 3).

### Formazione dell'utente

- `0x0CB7D84`: **40 × u8 indice nella lista rosa**, i primi 11 = titolari, poi panchina e riserve, segnaposto (indici ≥ conteggio) o `0xFF`. Byte dei ruoli (capitano, rigoristi, dedotto) a `0x0CB7DAC`-`0x0CB7DB1` e `0x0CB7DB5`, anch'essi indici.
- Quando parte il giocatore di indice k: k tolto, gli indici > k diminuiti di 1, `0xFF` in coda, ruoli diminuiti allo stesso modo. Quando arriva: l'indice nuovo c'era già come segnaposto (Roma aveva 0..39); nel foglio di un club IA il nuovo ha preso il primo `0xFF` e l'IA ha messo subito il nuovo portiere tra i titolari. Un titolare che parte da un club IA viene sostituito da uno della panchina.

### Tabelle "solo club utente"

Righe con chiave `(u32 slot, u32 id)`. Righe 0 della carriera della Roma (la disposizione del blocco è fissa):

| Tabella | Passo × righe | Contenuto (dedotto) | Chi arriva | Chi parte |
|---|---|---|---|---|
| `0x1674E38` | `0x18` × 40 | riga corta | prima riga libera (la rosa iniziale è scritta al contrario) | azzerata (`0xFFFF, 0, 0…`) |
| `0x1675168` | `0x2C` × 69 | impostazioni di allenamento | prima riga libera | azzerata |
| `0x16BF720` | `0x170` × 72 | valori di abilità/allenamento; righe 33-64 = 32 giocatori della Primavera | prima riga libera (65 per Mina) | azzerata |
| `0x16E8E58` | `0xC0` × 72 | curva di crescita, anche Primavera | prima riga libera | azzerata |
| `0x16EE864` | `0x34` × 40 | punti allenamento (fase 4) | prima riga libera | azzerata |
| `0x1719B94` | `0x15FC` × 40 | periodi nei club: (data, club, tipo); la riga vuota usa `0xFFFF`/`0xFFFFFFFF` | prima riga libera, con "da Cagliari tipo 5" + "Roma tipo 1 (acquisto) / 2 (prestito)" | riportata alla riga vuota |
| `0x17B5AB4` | `0x10` × 40 | **stato a `+0xC`**: C0 originale, C1 acquistato, C2 in prestito, C3 partito, C4 svincolato, C7 vuota | prima riga libera | **riga tenuta**, `+0xC` = C3/C4 |
| `0x181C1C0` | `0x18` × 40 | (slot, id, 8 byte opachi, data di arrivo, 0): **non la scadenza** | prima riga libera (chiave `(0,0)`) | azzerata |
| `0x1872FB0`, `0x187458C`, `0x1875B68` | `0x6C` × 40 | copie della lista rosa (`0x1872FB0` ricostruita al cambio di giorno) | in coda | **la lista si chiude** |

- Nello scambio chi parte viene tolto prima, quindi chi arriva prende la sua riga.
- Liste: **storia degli acquisti** `0x1837754` (`0x14`: slot, id, data, costo / 12.500, tipo 1 acquisto / 3 prestito; la più recente in testa); **conti del club** attorno a `0x16EF2E4` (righe `0x34`: chiave, importo con segno / 12.500, tipo 1 acquisto, 5 cessione, 2 prestito, 8 scambio; svincolo = − liquidazione); liste `0x181EC58` e `0x1836AF4` (`0xC`: slot, id, n); voci di eventi di mercato a `0x1819900…` (`0x38` byte, tipi `0x6E`, `0x41`, `0x1C`, `0x36`, `0x1F` svincolo); messaggi attorno a `0x181F1xx` (rilancio con la differenza: `0x1D6C` = ¥ 94.150.000).
- Budget `0x16ECC04`: − costo (acquisto, prestito, scambio), + costo (cessione), − liquidazione (svincolo), tutto esatto. Il budget ingaggi a schermo è calcolato (nessun campo cambia).

### Fuori dal blocco

- **Scadenza mostrata da `La mia squadra`**: nodo nell'heap `(u32 slot, u32 id, u16 anno u8 mese u8 giorno, u32 ingaggio)` con etichetta di dimensione `0x23`, puntato da una tabella hash (Svilar: nodo `0x546F9980`, puntatore a `0x51B29950` in questa sessione). Prova: scrivere `+0x108` della scheda non cambia niente; scrivere la stessa data in un record della regione `0x780000` non cambia niente; scrivere la data del nodo cambia la schermata (31/8/2028; poi rimesso com'era). Spiega la fase 4. **Per un giocatore senza nodo** (scritto da fuori) la schermata ha mostrato `+0x108` della scheda, e dopo salvataggio e ricaricamento il gioco **aveva creato il nodo** dalla scheda (Sugawara: 31/08/2030, 19.875). Un giocatore che ha già un nodo lo tiene (fase 4).
- **Lista di `La mia squadra` e flag "Rifiuta tutte"**: tabella fuori dal blocco, 40 righe da `0x10` `(slot, id, u32, u32)`, solo giocatori dell'utente, in ordine di slot, **solo quelli di proprietà** (Zé Pedro in prestito non c'è: 33 righe per 34 giocatori). **`Rifiuta tutte` = byte `+0xD` = 1** (il blocco non cambia; trovato con istantanee delle regioni, `stage5\regsnap.py`). Il gioco ha pubblicato "Mile Svilar è davvero un giocatore insostituibile per Luis Figo".
- Nell'heap anche un record del prestito `(token del proprietario, slot, id, costo, costo, fine prestito)` e record della trattativa con la differenza del rilancio.

### Prove di scrittura (parte 2)

Slot 3 ricaricato (stato = `dumps5\W1_pre`). Scritti con `dealwrite.py` (ognuno con il suo `--pre`): (1) `buy 61468` (Mina, definitivo; righe delle tabelle copiate da Mancini come modello), (2) `sell 108096 0x015141cb` (Pellegrini), (3) `buy 126063 --loan-end 30/06/2027` (Zé Pedro in prestito; opzione non scritta: non c'è dove), (4) `swap 124124 120137 --number 6` (scambio), (5) riparazione: `form-remove 0x13 1` (formazione dell'utente) e la stessa regola sul foglio del Cagliari (rimossi 6, 5, 9, aggiunto 27).

- **Formazione**: dopo 1-4 `Schema di gioco` mostrava giocatori sbagliati nei ruoli (5-2-3 con Arena punta, França difensore centrale): la formazione contiene indici della lista rosa, che si era chiusa. Dopo la riparazione: titolari giusti (valutazione 79).
- **Rosa del Cagliari** (`Database`): prima due "---" e Vásquez; dopo la riparazione 27 giocatori senza buchi.
- **`La mia squadra`**: Mina (31/8/2028) e Sugawara (31/8/2030) elencati; Pellegrini e Vásquez spariti; Zé Pedro assente come nel prestito vero. **Allenamento**: i tre nuovi elencati, con lo stile del modello ("Frontale extra").
- **Budget**: ¥ 10.745.162.500, giusto.
- **Salvato nello slot 17 (`ML00000010`), uscito, ricaricato**: blocco = scritto salvo `+0x113` di Pellegrini e il puntatore.
- **Avanzamento**: `Avanti` (chiusura del mercato) → 09/09, tutti al loro posto. Mina messo titolare scrivendo la lista della formazione (scambio con Ndicka) → `Schema di gioco` lo mostra (80) → `Salta l'incontro`: Sturm Graz 0-1 Roma, **Mina nella scheda partita (90 minuti), presenze 991 → 992**. Nessun blocco.
- **Differenze rispetto all'affare fatto dal gioco** (`dealmap.py cmpdeal`, `stage5\cmp_W*.txt`): schede dei giocatori **uguali** per acquisto, prestito e scambio (cessione: coppie dello storico e `+0x117` 0x12 → 0x52 non riprodotti); record dei club uguali; diversi i corpi delle righe nuove (abilità, crescita, allenamento, periodi nei club), gli 8 byte opachi della riga dei contratti (scritti a zero, nessun effetto visto); non scritti storia degli acquisti, conti, liste `0x181EC58`/`0x1836AF4`, eventi di mercato, messaggi, il ruolo che il gioco ha riscelto, notizie fuori dal blocco. Contano (dedotto): **formazione e foglio squadra sì** (senza, formazioni sbagliate); i corpi delle righe probabilmente per allenamento e crescita (non misurato); liste e conti solo per le schermate di storia.

### Mani dell'IA sul club B (parte 3)

- Per giocatore: **sì, fuori dal blocco** (`Rifiuta tutte`, sopra), solo per i giocatori del club utente. Lista trasferimenti e prestiti stanno nella scheda (`+0x11A`).
- Per club: **nessun flag trovato**; il record del club utente differisce dagli altri solo per `+0x28C`, `+0x290`, `+0x41D` (fase 3).
- Conseguenza (dedotta): nella master il club B è un club IA e non ha la tabella di `La mia squadra`, quindi nessun flag del gioco impedisce all'IA di trattare i suoi giocatori.

### Imprevisti

- Una sequenza di tasti alla cieca (lista prestiti su tre giocatori) ha preso voci sbagliate perché il menu del giocatore ha lunghezze diverse (con o senza `Effetto: Ruolo squadra`); controllato col dump: nessuno svincolato. Da lì solo passi controllati con la schermata.
- `dealwrite.py form-remove --sheet` nella prima versione sovrascriveva la variabile della base del blocco: due scritture sono andate all'indirizzo assoluto `0x189FF9A`, riservato e non impegnato, quindi fallite (verificato con VirtualQueryEx). Corretto.

### Stato finale

Slot 1, 2, 4, 5: giorno zero (sha256 uguali a `save_giorno0\`). Slot 3, 6-14: non toccati. Nuovi: slot 15 `ML0000000E` Roma 31/08 ore 20:00 dopo acquisto (Mina) e cessione (Pellegrini) fatti dal gioco; slot 16 `ML0000000F` Roma 09/09 dopo acquisto, cessione e prestito con opzione (Zé Pedro), mercato chiuso; slot 17 `ML00000010` Roma 31/08 ore 12:00 con i quattro affari scritti da fuori e la riparazione di formazione e foglio squadra. Slot 18 `ML00000011` Roma (carriera del giorno zero dello slot 1) al 19/08 dopo il prestito di Arena al Cagliari. Copie in `save_prove5\`, elenco in `save_fine_stage5.txt`. Gioco chiuso con `WM_CLOSE` dal menu principale, aiutanti fermati.

### Domande aperte

- Prova di scrittura di un prestito in uscita (la regola è nota dal prestito di Arena).
- Rientro a fine prestito e opzione di riscatto alla scadenza (il gioco non sembra memorizzare l'opzione).
- Valori iniziali delle righe di un giocatore nuovo (abilità, crescita, allenamento): copiati da un modello.
- Ingaggio di uno svincolato.
- Come trovare il foglio squadra di un club IA senza confronto (qui trovato dal diff).

## Esplorazione sincronizzazione — coppe e cambio stagione (30/11/2026)

Spike, fase 6a (ramo `esplorazione-sync`), 30/11 01:58-04:10. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash, nessun blocco. Una sola carriera: la master della coppia C (AS Roma) del giorno zero, copiata da `save_giorno0\ML00000000` nello slot 19 (`ML00000012`) e portata dal 01/08/2026 all'08/09/2027: stagione intera, cambio di stagione, giornate 1 e 2 della stagione 2027-28. Strumenti nuovi, tutti in sola lettura:
- `tools\sealog.py`: registratore; fa un dump di tutto il blocco a ogni data scritta dal gioco e a ogni menu fermo;
- `tools\seacal.py`: sorteggi, turni, agenda, riepilogo delle competizioni;
- `tools\seaseason.py`: liste delle competizioni, giocatori, club, coda.

Dove sta il materiale (tutto dentro `.superpowers\spike\2026-11-29-esplorazione-sync\`, fuori da git):
- dump: `dumps6\` (349 dump, indice `dumps6\index.txt`, date `dumps6\dates.txt`);
- schermate: `shots6\`;
- tabelle e appunti: `stage6\` (`rounds.txt`, `draws_all.txt`, `summary_*.txt`, `drive_log.txt`);
- copie dei salvataggi: `save_prove6\` (`list.txt`);
- rapporto: `stage-6a-report.md`.

Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali.

Avanzamento: programma `stage6\drive.ps1` (Windows PowerShell 5.1). A ogni passo fa una schermata, la legge con l'OCR di Windows e preme un tasto solo su schermate già note. Prima di ogni tasto di conferma controlla a pixel che la voce giusta sia evidenziata (testo rosso). Ogni schermata sconosciuta che resta 30-60 secondi lo ferma. Ogni partita dell'utente è stata saltata con `Salta l'incontro`.

### Come passa il tempo in una stagione

- Durante la stagione la data scritta salta i giorni vuoti, come nella fase 4.
- **Dal 01/07 al 31/08 la data viene scritta ogni giorno** (un dump per giorno). Dopo torna a saltare (01/09 → 08/09/2027).
- Le fermate senza partita sono nell'agenda (`0x182157C`): voci di tipo `0x0E`, dove il campo "extra" dice cosa succede:

  | Extra | Significato | Date |
  |---|---|---|
  | `0x16` | convocazioni in nazionale | 21/08, 22/09, 30/10, 16/03, 26/05, 23/06 |
  | `0x1C` | giorno del sorteggio della fase a campionato | 27/08 |
  | `0x05`, `0x08` | ultimi giorni di mercato | 31/08, 31/01 |
  | `0x06` | apertura del mercato | 01/01 |
  | `0x1B` | non chiarito | 02/12 |
  | `0x1E`, `0x1D` | premi "Calciatore dell'anno" Asia e Sud America, classifica dei club (dedotto dai messaggi) | 29/12, 30/12 |
  | `0x03` | nuova stagione | 01/07 |

- Altre fermate senza partita a fine stagione: 26/05, 13/06, 23/06, 26/06 (invito al torneo estivo), 28/06.
- **L'agenda è divisa per mesi**: 12 blocchi da 16 voci di `0x20` byte, agosto per primo (agosto `0x182157C`, settembre `0x182177C`, …). Al cambio di stagione non viene azzerata: all'08/09/2027 conteneva ancora le voci dell'agosto 2026, più la nuova voce del 01/07/2027.

### Sorteggi durante la stagione

| Competizione | Turno | Accoppiamenti in memoria | Si gioca | Note |
|---|---|---|---|---|
| Coppe nazionali (tutte e 13) | 1° turno | alla creazione della carriera (01/08) | 12/09 | sorte del giorno zero, diversa tra due mondi (fase 1) |
| | 2° turno | 15/09 (primo giorno scritto dopo il 12/09) | 17/10 | **non è un sorteggio**: il tabellone è fisso dalla creazione, i vincitori entrano nei posti collegati |
| | 3° turno, quarti, semifinali, finale | 20/10, 11/01, 15/02, 07/04 | 10/01, 14/02, 28/03, 16/05 | come sopra: tabellone fisso, posti riempiti il giorno dopo il turno precedente |
| Supercoppe nazionali | unica | alla creazione; il 02/07 per la stagione dopo | 16/08 | squadre per regola (campione e vincitrice della coppa), dedotto |
| Supercoppa UEFA | unica | alla creazione; il 02/07 | 11/08 | come sopra |
| Preliminari di Champions (8 doppi confronti) | unico | alla creazione; il 02/07 | 19/08 e 26/08 | sorte (diversi tra due mondi al giorno zero) |
| Torneo estivo (2 gironi da 4, competizioni `0x69`/`0x6B`) | gironi | alla creazione; **il 26/06/2027** per la stagione dopo | 02, 05, 08/08 | sorte (diversi tra due mondi al giorno zero) |
| Champions League, fase a campionato (`0x403`) | 8 giornate (16 "giornate" da 9 nel vettore) | **27/08**, in entrambe le stagioni (il giorno dopo il ritorno dei preliminari) | dall'08/09 al 09/12 | sorte; 144 schede partita nuove (n. 5760-5903) |
| Europa League, fase a campionato (`0x405`) | 8 giornate | 27/08 | dal 09/09 al 10/12 | sorte; n. 5904-6047 |
| Champions League, eliminazione diretta (`0x04`) | spareggi e ottavi | **10/12** (il giorno dopo l'ultima giornata, 09/12) | dal 10/02 al 30/05 | un solo sorteggio: spareggi e incroci degli ottavi (con le teste di serie già messe); quarti, semifinali e finale seguono un tabellone fisso (collegamenti nei 16 byte finali dei record) |
| Europa League, eliminazione diretta (`0x06`) | spareggi e ottavi | **12/12** (ultima giornata il 10/12) | dal 18/02 al 20/05 | come sopra |
| Coppa del mondo per club (`0x01`: PSG, Al Sadd, Flamengo, Wydad) | semifinali e finale | 01/12 | 16/12 e 19/12 | squadre per regola (dedotto) |
| Torneo invernale sudamericano (`0x6A`) | girone | 28/12 | dal 02 all'08/01 | |
| Campionati ad anno solare (Brasile `0x1D`, Argentina `0x1E`, MLS `0xA6`/`0xA7`, …) | calendario intero | **01/01** | da febbraio | primo accoppiamento in ordine alfabetico, come i campionati IA al giorno zero |
| Tornei per nazionali (gironi `0x42C` … `0x1829`, eliminazione `0x2E`) | gironi | 05/08/2027 | luglio 2028 | sorte (dedotto) |

- **Regola osservata**: dopo il primo turno a eliminazione non c'è nessun sorteggio nuovo. Il tabellone è fissato alla creazione (coppe nazionali) o al primo sorteggio (coppe europee). I posti si riempiono al primo giorno scritto dopo la fine del turno precedente.
- I sorteggi veri sono:
  - alla creazione, e poi il 02/07 (o il 26/06) per la stagione dopo: 1° turno delle coppe nazionali, preliminari UEFA, supercoppe, torneo estivo;
  - il 27/08: fasi a campionato europee;
  - il giorno dopo l'ultima giornata (10/12 e 12/12): spareggi e ottavi europei.
- **Partecipazione dell'utente**: nessuna differenza vista nei sorteggi. Non c'è "utente per primo" fuori dal campionato dell'utente. La Roma, eliminata ai preliminari, è finita in Europa League.
- Tutti i sorteggi cadono in un giorno fisso, uguale per tutto il mondo. Nessuno dipende da una schermata dell'utente, tranne quelli che seguono il passaggio `Stagione successiva` (sotto).

### Altri fatti casuali datati (non studiati a fondo)

- **Offerte di lavoro al manager dell'utente**:
  - messaggio "Un posto in casa Como 1907" il 30/12/2026, con risposta entro il 31/12;
  - "Un posto in casa Bologna FC" (maggio) e "Un posto in casa Real Madrid CF" (fine giugno);
  - "Proposta come allenatore di nazionale" (luglio 2027).

  Con un'offerta aperta, `Avanti` chiede "Rifiuterai il trasferimento e continuerai ad allenare questa squadra. Confermi?" oppure "Devi ancora scegliere una squadra nazionale… Confermi?". Risposto `Sì`: l'allenatore resta.
- **Cambi di allenatore tra club IA** (campi `+0x28C`-`+0x293` del record del club, uno scambio a tre ogni volta):
  - 10/01/2027: Genoa, Gil Vicente, Panetolikos;
  - 06/07/2027: Zulte Waregem, Krylya Sovetov, Panetolikos.
- **Premi**: "Calciatore dell'anno" Asia (29/12), Sud America (30/12), Europa (estate); "Miglior giocatore di Serie A"; "Gli 11 del mese" (mensile); "Migliore squadra della stagione" (schermata dopo l'ultima giornata, 23/05). Classifica mondiale dei club aggiornata il 29/12 e in altre date.
- **Convocazioni in nazionale** alle date dell'agenda (sopra); messaggio "Affaticamento per partite internazionali".
- **Giocatori in scadenza contattati da club IA**: dal 21/02/2027 la schermata "Uno dei tuoi giocatori sta per partire a titolo gratuito…" (`Indietro` / `Accetta offerta`) è comparsa a ogni `Salta l'incontro`, finché la questione è rimasta aperta. Risposto `Accetta offerta`.
- **Rinnovi chiesti dai giocatori**: il 31/01 `Avanti` ha chiesto "Ci sono delle trattative per la proroga del contratto in attesa di risposta… accettate automaticamente. Vuoi davvero continuare?". Risposto `Sì`.
- Il byte `+0x168` della scheda giocatore cresce di 1 per 26.474 giocatori su 26.475 al passaggio 31/12 → 01/01: è un passo annuale al 01/01. Non è l'età mostrata: i valori vanno da 17 a 234 (dedotto).

### Fine stagione e nuova stagione (sequenza)

| Data | Cosa succede | Come |
|---|---|---|
| 23/05/2027 | ultima giornata (Roma campione con 77 punti); schermate "Sono stati annunciati i migliori undici" e "Migliore squadra della stagione" (solo `Conferma`) | data fissa |
| 26/05-28/06 | fermate senza partita (convocazioni, premi, invito al torneo estivo); finali delle coppe europee il 20/05 e il 30/05; il 26/06 sorteggio del torneo estivo della stagione dopo | date fisse |
| 29/06 | amichevole già in calendario (Roma - The Old Boys, competizione `0x67`, n. 10277) | |
| 30/06 | il sottomenu offre solo **`Stagione successiva`** | il gioco resta qui finché l'utente non lo sceglie |
| 30/06 → 01/07 | passaggio dopo `Stagione successiva` (schermate e cambi del blocco subito sotto) | passaggio dell'utente |
| 01/07 → 02/07 | primo `Avanti` dopo il passaggio (cambi subito sotto) | primo giorno elaborato dopo il passaggio |
| luglio-agosto | mercato estivo, un giorno alla volta, con trasferimenti IA ogni giorno | |
| 05/08 | sorteggio dei tornei per nazionali di luglio 2028 | |
| 16/08 | supercoppe | |
| 22/08 | giornata 1 della Serie A 2027-28 (n. 932, Roma - Pisa) | |
| 27/08 | sorteggio della fase a campionato di Champions ed Europa League | |
| 31/08 → 01/09 | chiusura del mercato (l'ultimo giorno ha di nuovo `Salta 1 ora`) e **scadenza dei contratti al 31/08**: i 72 giocatori ancora sotto contratto con scadenza 31/08/2027 diventano svincolati | data fissa |

Passaggio 30/06 → 01/07, schermate in ordine:
1. la domanda sull'offerta di lavoro aperta;
2. "2027 Promozioni/Retrocessioni" (Serie A: salgono Ascoli, Pisa, Hellas Verona; scendono Sassuolo, Frosinone, Monza);
3. "È ora in corso la stagione 2027 - 2028";
4. un filmato con il direttore sportivo e la domanda sugli obiettivi ("dovremmo puntare a vincere il campionato. Tu che ne pensi?"), risposta con la prima opzione, "Sono d'accordo…";
5. il menu al 01/07.

Nel blocco, con questo passaggio: fine dei prestiti, 295 giocatori svincolati, rose e fogli squadra aggiornati, piccola variazione del budget. **Calendari, liste e classifiche dei club non cambiano ancora.**

Primo `Avanti` dopo il passaggio (01/07 → 02/07):
- sorteggiati insieme: **tutti i calendari dei campionati europei, i primi turni delle coppe nazionali, le supercoppe, i preliminari UEFA**;
- liste dei campionati aggiornate (promozioni e retrocessioni);
- righe di classifica dei club azzerate;
- 3.617 rinnovi IA e 209 svincolati firmati;
- i giocatori in scadenza che avevano già un accordo vengono trasferiti (data di arrivo 01/07).

Dettagli:

- **Prestiti** (30/06 → 01/07): 180 giocatori in prestito con fine 30/06/2027 tornano al proprietario.
  - `+0xFC` diventa il proprietario e `+0x130` il club che li aveva in prestito: i due valori si scambiano.
  - `+0x13C` diventa `0x0000FFFF`.
  - Nessun prestito con fine diversa dal 30/06 è stato seguito.
- **Opzione di riscatto dell'utente** (Zé Pedro, prestito fino al 30/06/2027, riscatto ¥ 1.689.575.000): **nessuna domanda e nessun riscatto**. Il giocatore è tornato al Cagliari il 01/07 come gli altri. Il 02/07 il Cagliari gli ha rinnovato il contratto (fino al 2029, ingaggio 10.210). L'opzione non ha avuto effetto (dedotto: il gioco non la usa, oppure serve un'azione dell'utente prima del 30/06 che non è stata cercata).
- **Prestito chiesto il 01/08**: dal 04/08 la risposta del club era già "I termini sono stati finalizzati". Però `Altre squadre` mostrava "In attesa di risposta: Prestito" finché l'utente non ha scelto `Accetta termini`. Era il gioco ad aspettare l'utente, senza nessun promemoria.
- **Svincolati il 01/07**: 295 giocatori.
  - Nella scheda: club `0xFFFFFFFF`, `+0x130` = il club di prima, scadenza `0x0000FFFF`, bit `0x04` acceso nel byte basso di `+0x10C`, storico dei club aggiornato.
  - Le scadenze di prima andavano dal 2027 al 2031: non sono scadenze di contratto.
  - Il 02/07, 207 di loro sono stati rifirmati dallo stesso club (contratto nuovo, ingaggio più basso); 82 erano ancora svincolati il 02/08.
  - Non sono ritiri veri (dedotto). Nessuna scheda di giocatore sparisce.
- **Giocatori nuovi: nessuno.** Dal 01/08/2026 all'08/09/2027 le 26.475 schede hanno sempre gli stessi id negli stessi posti: nessuna scheda riusata, nessun id nuovo. Le giovanili della Primavera dell'utente non sono state seguite.
- **Contratti in scadenza della Roma** (31/08/2027): tutti e 7 i giocatori (Balerdi, Ghilardi, Rensch, Lulli, Arena, Marcaccini, Panico) sono stati firmati da club IA a parametro zero, con data di arrivo 01/07/2027. Sono stati spostati il 02/07 (Panico a fine luglio). La Roma non ne ha rinnovato nessuno: l'utente non ha fatto nulla. Gli altri 72 giocatori con scadenza 31/08/2027 sono diventati svincolati il 01/09.
- **Passo annuale del 02/07**:
  - scadenza cambiata per 3.617 giocatori rimasti nello stesso club (rinnovi IA);
  - ingaggio `+0x12C` cambiato per 4.041 giocatori;
  - byte `+0x14F`-`+0x168` cambiati per circa il 30% dei giocatori (crescita e valori annuali, dedotto);
  - `+0x120` e `+0x125` cambiati per circa 1.100 giocatori;
  - messaggi "Cambio di ruolo per …" per i giocatori dell'utente.
- **Club**:
  - al 01/07 cambiano solo rose (`+0x14C`…), fogli squadra e conteggio `+0x426`;
  - al 02/07 le righe di classifica (`+0x2EC` campionato, `+0x300` coppa, `+0x314` continentale) vengono azzerate e tengono solo il codice della competizione. La riga continentale della Roma passa da `0x403` a `0x59`, la Supercoppa.
  - La classifica del menu era già a zero dal 01/07 (righe esterne al blocco).
- **Liste delle competizioni** (da `0x0C1301C`, posti da `0x314` byte, gettoni dei club fino a `0xFFFFFFFF`): sono **la tabella che dice chi gioca in quale campionato**. Il 02/07:
  - la lista della Serie A (`0x0C15820`) perde Monza, Frosinone e Sassuolo e prende Pisa, Hellas Verona e Ascoli; quella della Serie B (`0x0C1D968`) fa il contrario;
  - le liste dei playoff di promozione (`0x0C1DC7C`…) vengono svuotate;
  - le liste delle coppe europee e delle supercoppe vengono riempite con i qualificati.
- **Nuovo ordine delle liste**:

  | Lista | Ordine |
  |---|---|
  | campionato dell'utente | a caso, con l'utente per primo |
  | Eredivisie | classifica finale (dal 1° al 18°) |
  | Premier League | classifica finale al contrario (dal 17° al 1°), poi le tre promosse |
  | Serie B | retrocesse per prime (20°, 19°, 18°) |

  Per i campionati IA l'ordine dipende quindi dalla classifica (dedotto: senza sorte).
- **Calendari della nuova stagione** (02/07):
  - il vettore delle giornate viene ricostruito con un **ordine diverso**: Premier League, Championship, Serie A, Serie B, LaLiga, LaLiga 2, Ligue 1, Ligue 2, Eredivisie, …;
  - **i numeri delle partite dei campionati cambiano**: Serie A n. 932-1311 (prima 380-759), Championship n. 380-931;
  - coppe nazionali, supercoppe e preliminari tengono gli stessi numeri (5428-5759);
  - le schede partita vengono riscritte sugli stessi numeri (squadre, date);
  - ogni calendario è lo stesso modello applicato all'ordine della lista: il primo club della lista sta nel posto 0 di ogni giornata. **Nella Serie A 2027-28 la partita dell'utente è la prima in tutte le 38 giornate**, come al giorno zero;
  - le coppe europee della stagione finita vengono liberate (posti `0xFFFF`); le nuove fasi a campionato prendono altri posti (dal 27/08).
- **Budget dell'utente** (`0x16ECC04`): nessun nuovo budget a inizio stagione, solo piccole variazioni (incassi). Nessuna schermata di budget o di sponsor.
- **Coda dell'utente**: al 01/07 cambiano 268 intervalli (tabelle dei giocatori, liste, messaggi, e `0x1789487`, `0x17894C8`, `0x1872AB7`, `0x1787B6C`: date e stato del tempo, dedotto). Il contatore delle stagioni non è stato isolato.

### Cosa deciderebbe da solo un secondo mondo (la slave non deve deciderlo)

| Cosa | La master lo ha dal | La slave non deve superare da sola |
|---|---|---|
| 1° turno di tutte le coppe nazionali, supercoppe, preliminari UEFA della stagione dopo | 02/07 (primo giorno dopo `Stagione successiva`) | il 01/07: non deve premere da sola `Stagione successiva` e poi `Avanti` |
| Calendario del campionato dell'utente (ordine a caso, utente primo) | 02/07 | 01/07 |
| Calendari dei campionati IA | 02/07 (senza sorte, dedotto, ma dipendono dai risultati) | 01/07 |
| Torneo estivo | 26/06 | 25/06 |
| Fase a campionato di Champions ed Europa League | 27/08 | 26/08 |
| Spareggi e ottavi europei | 10/12 (CL), 12/12 (EL) | 09/12, 11/12 |
| Turni successivi delle coppe (tabellone) | il giorno dopo il turno | il giorno del turno (dipendono dai risultati, non dalla sorte) |
| Campionati ad anno solare | 01/01 | 31/12 |
| Svincoli del 01/07, rinnovi e firme IA del 02/07, trasferimenti IA estivi | 01/07, 02/07, ogni giorno di luglio-agosto | il giorno prima |
| Scadenze dei contratti | 01/09 | 31/08 |
| Accordi a parametro zero con giocatori dell'utente o del club B | fino al 02/07 | — (dipende dall'utente: vedi fase 5) |
| Cambi di allenatore IA, premi, convocazioni, tornei per nazionali | 10/01, 06/07, date dell'agenda, 05/08 | il giorno prima |

Valgono anche le differenze del giorno zero: anni di contratto casuali alla creazione (12.050 giocatori), primo turno delle coppe, calendario della lega dell'utente.

### Stato finale

- Slot 1, 2, 4, 5: giorno zero (sha256 uguali a `save_giorno0\`); slot 3 e 6-18 non toccati.
- Slot 19 (`ML00000012`, nuovo): Roma all'08/09/2027. Slot 20 non usato.
- Copie datate in `save_prove6\`: 31/08/2026 ore 15:00, 01/10, 04/11, 02/12/2026, 01/01, 01/02, 07/03, 11/04, 02/05, 23/05, 30/06 (prima del cambio), 01/07 (dopo il cambio), 22/08, 08/09/2027.
- Gioco chiuso con `WM_CLOSE` dal menu principale, aiutanti fermati.

### Domande aperte

- Il riscatto di un prestito da parte dell'utente: serve un'azione prima del 30/06? Non cercata.
- Significato del bit `0x04` di `+0x10C` e dei 295 svincoli del 01/07: ritiri o rinegoziazioni?
- Giovanili: promozioni dalla Primavera dell'utente e giocatori rigenerati non visti in 13 mesi.
- I calendari dei campionati IA della stagione 2 sono identici in due mondi con la stessa classifica? Dedotto, non provato.
- Stato del tempo nella coda a luglio (data scritta ogni giorno): quali byte copiare in un trapianto estivo.

## Esplorazione sincronizzazione — cambio stagione lato slave (30/11/2026)

Spike, fase 6b (ramo `esplorazione-sync`), 30/11 03:55-06:00. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash, nessun blocco; chiuso con `WM_CLOSE` dal menu principale. Domanda: come passa la slave il cambio di stagione (30/06 → 01/07 → primi giorni) e l'estate, dato che i sorteggi della stagione nuova si fanno nella master. Strumenti nuovi:
- `tools\ssntransplant.py`: trapianto per il cambio di stagione (scrive solo con `--write`, dopo aver salvato tutto il blocco); in più `cand` (candidati "stato del tempo") e `daycal` (controllo del calendario per giorni dell'utente), in sola lettura;
- `tools\ssncheck.py`: sola lettura; budget, rosa e contratti dell'utente, ricerca del contatore di stagione, riassunto della lega dell'utente;
- `tools\ssnext.py`: righe di classifica fuori dal blocco; trova la serie anche quando contiene ancora i club della stagione prima e la riscrive (solo con `--write`, righe vecchie salvate prima).

Dove sta il materiale (dentro `.superpowers\spike\2026-11-29-esplorazione-sync\`, fuori da git): dump `dumps6b\` (523 dump, `index.txt`, `dates.txt`; dump prima di ogni scrittura `S0_0523_pre`, `T1_pre`, `T1_written`, `T2_pre`, `T2_written`, `T2n_pre`, `T3_pre`); schermate `shots6b\`; programmi e registri `stage6b\`; copie dei salvataggi `save_prove6b\` (`list.txt`); copia della cartella dei salvataggi all'inizio `save_inizio_stage6b\`; rapporto `stage-6b-report.md`. Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali.

Materiale: slave = slot 6 (Cagliari al 31/08/2026, la slave sincronizzata delle fasi 1-2) copiata nello slot 20 (`ML00000013`). Master = i dump della fase 6a (`dumps6\0245` 23/05/2027, `0279` 03/07/2027 scritto durante l'avanzamento, `0281` 05/07/2027, fermata vera del menu); nessuna nuova corsa della master. Un dump `t` preso alla data di una fermata è uguale al blocco del menu fermo (nella master al 05/07 e nella slave al 03/07 il registratore non ha accodato un dump `s` diverso).

### La slave da sola fino al 30/06

- Avanzamento con il programma della fase 6a (copiato in `stage6b\drive.ps1`), `Salta l'incontro` per tutte le partite dell'utente: circa 45 minuti per la stagione.
- **La slave da sola è finita 19ª e retrocessa** (27 punti; il Cagliari della master guidato dall'IA è 15° con 43). Dopo l'avanti 26/06 → 28/06: filmato della dirigenza "Avevamo l'occasione di raggiungere i nostri obiettivi, ma devo constatare che non sei stato all'altezza…", poi "Hai lasciato la tua posizione di allenatore. Vai a «Ufficio allenatore» → «Carriera di allenatore» → «Offerte allenatore»…"; `Gestione squadra` e `Info sulla mia squadra` grigie. **Esonero.** Conseguenza per il prodotto: una slave senza risultati sincronizzati può perdere il posto a fine stagione mentre la master lo tiene; la lega della slave deve avere i risultati sincronizzati prima della valutazione di fine stagione.
- Ripresa (non fa parte delle prove): uscito senza salvare, ricaricato il 23/05 (prima dell'ultima giornata), `tmtransplant.py dumps6\0245 --user-results --no-daycal --write` (mondo della master al 23/05, risultati del Cagliari compresi), `reswrite.py ext 0x12 --write`, salvato e ricaricato: Cagliari 15° con 43 punti. Poi giornata 38 saltata, filmato del 26/06 "Riprendersi dopo la spirale discendente… Prepariamoci per l'anno prossimo", **nessun esonero**. Difetto collaterale: la scheda dell'amichevole del 29/06 (n. 10277) è quella della master (Roma - The Old Boys), la slave ha perso la sua e non si è fermata il 29/06.
- Schermata nuova del 13/06: "Abbiamo ricevuto un'offerta da un club disposto a pagare l'intero costo di rescissione…" (`Indietro` / `Accetta offerta`, cursore su `Indietro`); il programma insisteva con `Avanti` riaprendola. Aggiunta come accettazione (`Accetta offerta`), come l'avviso di partenza a parametro zero. Rivista in tutte le prove successive (26/07, 27/08, 04/08, 03/08).
- **Nessuna fermata il 02/07**: dal 01/07 il primo `Avanti` porta al 03/07 nella slave (al 05/07 nella master). Il 02/07 c'è solo come dump `t` (`dumps6b\0260`). Le prove usano quindi la prima fermata dopo il 01/07.
- Cambio di stagione della slave da sola: offerta di lavoro in sospeso ("Rifiuterai il trasferimento…", `Sì`), "Avanzerai… periodo di trasferimento terminerà" (`Sì`), "2027 Promozioni/Retrocessioni", "È ora in corso la stagione 2027 - 2028", filmato del direttore sportivo "Che ne dici di tentare di arrivare in 6ª posizione in campionato?" (prima risposta "Sono d'accordo.").
- **Budget** (trovato qui): `0x16ECC04` u32 budget trasferimenti, `0x16ECC20` u32 budget ingaggi, unità ¥ 12.500. Al cambio 30/06 → 01/07: trasferimenti ¥ 4.952M → 4.955M, **ingaggi ¥ 870M → 1.510M**. La zona `0x17B59F4` (date 01/08/2026 - 30/06/2027 + token del club utente) non cambia a nessun cambio di stagione, neanche nella master.
- Copie in `save_prove6b\`: 17/01, 23/05 (stagione della slave da sola, porta all'esonero), 23/05 sincronizzata (base di T3), 30/06 prima di `Stagione successiva` (base di T2), 01/07, 03/07 (base di T1), 17/07.

### T1: cambio di stagione fatto da entrambi, poi trapianto

`ssntransplant.py dumps6\0279 --timestate --write` sulla slave al suo 03/07 (slot 8). Tutto dalla master salvo: coda `0x1642A30-0x1880000`, formazione `0x0CB7000-0x0CB8000`, segni dell'utente nei record dei due club utente (`+0x28C`-`+0x293`, `+0x41C`-`+0x41F`), puntatore `0x1877070`. Diversamente da `tmtransplant.py` la Serie A **non** resta della slave: è quella nuova della master, riordinata con il Cagliari primo (36 giornate; i numeri partita restano, quindi sono gli stessi del sorteggio della slave: n. 932 + 10k); lista d'ordine `0x0C15820` della master con Roma e Cagliari scambiati; data e i 9 intervalli `TIMESTATE` dalla master; calendario per giorni ricostruito (1 voce cambiata). 60.653 intervalli, 906.403 byte. `reswrite.py ext` non trova righe fuori dal blocco ("0 runs found").

- Salvato e ricaricato: **menu normale**; striscia = sorteggio della master (Juventus - Cagliari 22/08, Cagliari - Inter 29/08, Ascoli - Cagliari 19/09, Cagliari - Roma 23/09; prima c'era il sorteggio della slave: Cagliari - Juventus, Atalanta - Cagliari…). `Programma`: 22/08 "Serie A TIM Giornata 1 Juventus FC - Cagliari Calcio". Partecipanti della Serie A = lista della master, Cagliari primo (Pisa, Hellas Verona, Ascoli dentro; Sassuolo, Frosinone, Monza fuori). `Rapporto budget`: "Bonus da parte del proprietario… Guadagni di Giugno 2027", ¥ 4.954.612.500 / ¥ 1.509.787.500 (della slave).
- `La mia squadra`: **31 giocatori = il Cagliari dell'IA della master** (la slave ne aveva 24). 7 sono del Cagliari solo nella master (Kofler, Fazzini, Akarakiri, Ciervo, Trepy, Rensch arrivato dalla Roma, Radunović svincolato nella slave); 12 giocatori comuni hanno scadenza o ingaggio diversi (rinnovi della master del 02/07). Caprile: **31/8/2032, cioè la scheda della master** (nella slave 31/08/2029); diversamente dalla fase 4, qui la schermata ha seguito la scheda. I 7 nuovi **non hanno voce nella tabella contratti dell'utente** (`0x181C000`…), che è della slave.
- **Avanzamento senza blocchi**: 03/07 → 17/07 → 26/07 (offerta per la clausola, accettata) → 31/07 → 04/08 → 14/08 → 21/08 → 22/08 **giornata 1 Juventus 5-0 Cagliari** giocata come partita dell'utente → 27/08 → 28/08 → 29/08 **giornata 2 Cagliari 1-5 Inter** → 31/08. La data viene scritta ogni giorno, ma il menu si ferma solo in questi giorni: un avanzamento giorno per giorno non c'è neanche a luglio. Classifica nei record dei club = classifica dalle schede, 20 su 20. Salvataggi al 17/07 e al 27/08 regolari.
- **Sbagliato: righe di classifica fuori dal blocco** (classifica del menu e `Info Competizione → Classifica`): club giusti ma **tutti i valori a 0** dopo la giornata 1 e dopo la 2; il gioco ha cambiato solo la colonna della posizione (1 / 11, poi 11 / 16 / 17). Controllo: la master al 08/09/2027 (copiata nello slot 13) mostra i punti giusti. Non riparato in T1 (la riparazione di T2 vale anche qui, dedotto).
- Restano della slave (coda, per costruzione): budget (visto), obiettivo chiesto nel suo cambio (non visto a schermo), formazione e tabelle di allenamento (non aperte), messaggi e notizie. L'agenda (coda) è quella della slave: fermate senza partita diverse dalla master (17/07, 31/07, 14/08 contro 05/07, 19/07, 26/07, 02/08).
- Giudizio T1: **funziona, con due difetti** (righe esterne; rosa della master con tabelle dell'utente senza le voci dei nuovi).

### T2: la slave salta il cambio di stagione

`ssntransplant.py dumps6\0281 --timestate --write` sulla slave al 30/06 prima di `Stagione successiva` (slot 9), master al 05/07. 79.688 intervalli, 3.442.875 byte; calendario per giorni: 40 voci cambiate.

- Salvato e ricaricato: elenco "5/7/2027", **menu normale**, striscia della stagione nuova; **il sottomenu offre il solito `Avanti`** (non `Stagione successiva`).
- **Nessun blocco**: 05/07 → 10/07 → 24/07 → 26/07 → 04/08 → 07/08 (salvato e ricaricato) → 16/08 → 21/08 → 22/08 **giornata 1 Juventus 4-2 Cagliari** → 27/08 → (righe riparate, salvato, ricaricato) → 29/08 **giornata 2 Cagliari 0-1 Inter** → 30/08. Classifica nei record = dalle schede, 20 su 20.
- **Nessuna schermata del cambio**: niente promozioni, niente "È ora in corso la stagione…", **nessuna domanda sull'obiettivo** della stagione 2027-28 (dove stia l'obiettivo valutato dalla dirigenza non è stato trovato).
- **Righe fuori dal blocco ancora della stagione prima**: club vecchi (Sassuolo, Frosinone, Monza) e punti vecchi (Roma 79, Venezia 47…); dopo la giornata 1 il gioco ha cambiato solo la posizione. `reswrite.py ext` non le trova (cerca una serie con i club di adesso). **Riparazione che funziona**: `ssnext.py find 0x12` (trova la serie a `+0x61F4` della regione esterna anche con i club vecchi) e `ssnext.py write 0x12 INDIRIZZO --write` (righe calcolate dalle schede, club nuovi). `Classifica` giusta subito; dopo salvataggio, ricaricamento e giornata 2 è rimasta giusta (Lazio 3, Parma 3, Como 2…).
- **Budget ingaggi della stagione nuova all'inizio assente**: ¥ 870M al 05/07 (il cambio fatto dalla slave lo porta a 1.510M il 01/07); al 07/08 era ¥ 1.472M (impostato in luglio anche senza cambio; giorno non isolato).
- Rosa = Cagliari della master (31 al 05/07; 26 al 07/08 dopo cessioni). Zé Pedro (rientrato dal prestito alla Roma) e Rensch senza voci nelle tabelle dell'utente. I giocatori in scadenza della slave (Radunović, Sulev, Zé Pedro al 31/08/2027) hanno i contratti rinnovati della master (2029-2030): i passi del 01/07 e del 02/07 della slave non sono mai stati fatti.
- Contatore di stagione: non trovato (`ssncheck.py inc` sui due mondi 30/06 → 01/07: solo byte di data, byte di tabelle per giocatore `0x16C6D1C`… e campi di periodo `0x1837xxx`, `0x1872ABA`, `0x1874096`, nessuno confermato).
- Giudizio T2: **funziona, con i difetti detti** (righe esterne riparabili con `ssnext.py`). Nessun intervallo in più è servito.

### T3: salto dal 23/05 al 05/07

`ssntransplant.py dumps6\0281 --timestate --write` sulla slave sincronizzata al 23/05 (slot 11). Salvato, ricaricato ("5/7/2027"), menu normale, **nessun blocco**: 05/07 → 06/07 → 20/07 → 26/07 → 03/08 → 04/08 → 17/08 → 21/08 → 22/08 giornata 1 (Juventus 4-2 Cagliari) → 27/08. Sbagliati: righe esterne (classifica dopo la giornata 37: Sassuolo 35, Como 60…); **budget fermo al 23/05** (trasferimenti ¥ 3.429M, ingaggi ¥ 838M al 05/07), cioè persi gli incassi di fine stagione della slave (circa ¥ 1,5 miliardi tra il 23/05 e il 30/06); giornata 38 della slave mai giocata; nessuna schermata del cambio, nessun obiettivo. Giudizio: **funziona, con i difetti di T2 più gli incassi persi**.

Visto anche: stesso risultato della giornata 1 (Juventus 4-2 Cagliari) in T2, T2 senza stato del tempo e T3, partendo dallo stesso mondo della master: la simulazione sembra deterministica a parità di stato (dedotto da 3 corse).

### Stato del tempo d'estate

- **T2 senza `--timestate`** (slot 10): **nessun blocco** fino alla giornata 1 (05/07 → 10/07 → 24/07 → 26/07 → 04/08 → 07/08 → 21/08 → 22/08 → 25/08). Quindi a luglio **nessuno dei 9 intervalli serve** (visto una volta). Differenza: fermate un po' diverse (niente fermata il 16/08, una il 25/08 invece del 27/08); causa non trovata (dedotto: le copie della data rimaste vecchie).
- I 9 intervalli d'estate:

  | Intervallo | slave 30/06 | slave 03/07 | master 30/06 | master 03/07 | master 05/07 | Nota |
  |---|---|---|---|---|---|---|
  | `0x1674DA4` | 2027-06 | 2027-07 | 2027-06 | **2028**-07 | 2027-07 | copia della data (anno, mese); il 03/07 della master è preso durante l'avanzamento |
  | `0x178948A` | 30/06 | 02/07 | 30/06 | 02/07 | 04/07 | copia della data (mese, giorno) = giorno prima |
  | `0x182447D` | `080a` | `090b` | `0b0a` | `0c0b` | `0c0b` | **diverso tra i due mondi alla stessa data**: non solo tempo (dedotto) |
  | `0x1872AB7` | periodo 01/05-23/05/2027 | vuoto `ffffff…` | uguale | vuoto | vuoto | periodo di fine stagione, azzerato al cambio |
  | `0x17894A8`, `0x17894C2`, `0x1789518`, `0x1795D50`, `0x1795DCC` | 0 / 0 / 1 / 1 / 0 | uguale | uguale | uguale | uguale | stato dell'ultimo giorno di mercato: fisso d'estate |

- `ssntransplant.py cand` (metodo della fase 4: byte della coda cambiati dal cambio della slave 30/06 → 03/07 e uguali alla master al 03/07): **126.821 byte in 1.488 intervalli** (`stage6b\cand_0630_0703.txt`): il cambio di stagione riscrive grandi parti della coda allo stesso modo nei due mondi (tabelle dei giocatori `0x168xxxx`-`0x16Bxxxx`…). Il metodo non isola uno "stato del tempo estivo"; T2 e T2 senza stato del tempo mostrano che per caricare e avanzare non ne serve nessuno.
- Risposta: non sono gli stessi 9 della fase 4 nei fatti. A luglio dalla master serve solo la data; il blocco della fase 4 veniva dallo stato dell'ultimo giorno di mercato, che d'estate è uguale nei due mondi.

### Prestito di 6 mesi al 31/12 (solo dai dump della master)

Nessun prestito dell'utente in scadenza il 31/12 trovato negli slot 15-18 (Zé Pedro e Arena scadono il 30/06/2027). Dai dump della fase 6a (`dumps6\0123` 31/12/2026, `0125` 01/01/2027): 70 giocatori in prestito fino al 31/12/2026; il 01/01 **67 sono tornati al proprietario** (`+0xFC` = proprietario, `+0x130` = club del prestito, `+0x13C` = `ffff0000`, come i rientri del 01/07), 3 sono andati altrove. Una slave farebbe lo stesso nel suo mondo (dedotto, non provato in una slave).

### Procedura consigliata per la slave

1. Fino al 23/05 e per tutto giugno la lega della slave resta sincronizzata (risultati del club B dalla slave, gli altri dalla master: fase 2), altrimenti la valutazione di fine stagione può esonerare l'utente della slave (visto).
2. La slave gioca da sola la sua fine stagione fino al 30/06 e **preme lei `Stagione successiva`** (strada di T1): ha così gli incassi di fine stagione, il nuovo budget ingaggi, le schermate e la domanda sull'obiettivo, tutto nella sua coda.
3. Poi, **alla prima fermata della master dopo il suo cambio** (stessa data della fermata della slave, oppure più avanti con salto di data), trapianto con `ssntransplant.py DUMP_MASTER --write` (lega dell'utente dalla master riordinata, lista d'ordine scambiata, data, calendario per giorni ricostruito; `--timestate` facoltativo a luglio), salvataggio e ricaricamento.
4. **Riscrivere le righe di classifica fuori dal blocco** della lega dell'utente (`ssnext.py find` + `write`) dopo il trapianto e dopo la prima giornata (per T1 dedotto: stesso difetto, stessa riparazione).
5. Rosa del club B: il trapianto porta la versione dell'IA della master. Il prodotto deve aver tenuto il club B sincronizzato slave → master prima del 30/06 (fase 4, più i passi dei contratti del 01/07 e del 02/07), altrimenti rosa e tabelle dell'utente non coincidono (qui 7 giocatori senza voci).

T2 (saltare il cambio) funziona anch'esso ed è la strada di riserva se la slave non può premere `Stagione successiva` in tempo; perde i passi del cambio lato utente (obiettivo, budget ingaggi subito, schermate) e richiede di scrivere le righe esterne. T3 perde anche gli incassi di fine stagione.

### Imprevisti

- Nessun blocco, nessun crash. Esonero della slave da sola (sopra), gestito uscendo senza salvare e ricaricando il 23/05.
- Programma di avanzamento: un giro a vuoto sulla schermata nuova del 13/06 (circa 2 minuti di `Avanti` che riaprivano solo la finestra, `Indietro` di partenza); due volte l'OCR non ha letto il sottomenu `Avanti` su uno sfondo (Invio a mano dopo una schermata).
- `Get-FileHash` manca nel Windows PowerShell 5.1 lanciato da pwsh: `save_prove6b\list.txt` rifatto alla fine.

### Stato finale

- Slot 1, 2, 4, 5: giorno zero (sha256 uguali a `save_giorno0\`). Slot 19 non toccato (Roma 08/09/2027).
- Slot 8 (`ML00000007`): T1 al 27/08/2027. Slot 9 (`ML00000008`): T2 al 27/08/2027 con righe riparate. Slot 10 (`ML00000009`): T2 senza stato del tempo, appena scritto (05/07). Slot 11 (`ML0000000A`): T3 appena scritto (05/07). Slot 13 (`ML0000000C`): copia della master al 08/09/2027 (controllo). Slot 20 (`ML00000013`): la slave con il suo cambio di stagione, al 17/07/2027. Slot 7, 12, 14 non scritti; i file vecchi degli slot 7-14 in `save_prove6b\old_slots\`. Elenco: `save_fine_stage6b.txt`.
- Gioco chiuso con `WM_CLOSE` dal menu principale, aiutanti fermati.

### Domande aperte

- Perché dopo un trapianto le righe esterne non vengono riempite alla giornata 1 (T1: club giusti, valori a 0; nella master vera sono giuste); se riscriverle una volta basta per tutta la stagione (visto solo per la giornata 2).
- Dove sta l'obiettivo della stagione nuova e contro quale obiettivo vengono valutate le slave di T2 e T3.
- Il contatore di stagione.
- Quando compare il nuovo budget ingaggi in una slave che ha saltato il cambio (tra il 05/07 e il 07/08).
- Se i segnaposto delle coppe nel calendario per giorni sono giusti dopo T2/T3 (giornate di coppa non raggiunte; prima partita di coppa del Cagliari il 17/10).
- Da dove la schermata dei contratti prenda la scadenza: dopo T1 ha mostrato la scheda della master (Caprile 2032), nella fase 4 no.

## Esplorazione sincronizzazione — nascita della coppia e ciclo completo (30/11/2026)

Spike, fase 7 (ramo `esplorazione-sync`), 30/11 05:47-07:45. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash, nessun blocco, nessuna chiusura forzata; chiuso con `WM_CLOSE` dal menu principale. Domande: far nascere una coppia con lo stesso mondo, provare tutto il ciclo dell'architettura B su più giornate, il caso di due nazioni diverse, la classifica a zero dopo il trapianto del cambio di stagione. Strumento nuovo `tools\lpsync.py` (scrive solo con `--write`, dopo aver salvato tutto il blocco):
- `dump`: salva il blocco vivo;
- `birth-slave DUMP_MASTER`: trapianto del giorno zero master → slave;
- `birth-master DUMP_SLAVE`: calendario della lega della slave, lista d'ordine, giocatori e parti della rosa del club B nella master;
- `clubb DUMP_SLAVE`: partite giocate dal club B (qualsiasi competizione, stesso numero partita), righe di classifica nei record dei club, giocatori e rosa del club B nella master;
- `loop-slave DUMP_MASTER`: trapianto del ciclo master → slave (solo in avanti nel tempo; le partite del club B restano della slave se la master le ha diverse; calendario per giorni ricostruito);
- `diff`: differenze per zona (per competizione, per club, per tabella della coda);
- `squad`: giocatori di un club.
Le righe di classifica fuori dal blocco sono scritte con `reswrite.py ext` e `ssnext.py write`.

Dove sta il materiale (dentro `.superpowers\spike\2026-11-29-esplorazione-sync\`, fuori da git): dump `dumps7\` (nominati, più quelli del registratore con `index.txt` e `dates.txt`); schermate `shots7\`; programmi e registri `stage7\` (copie dei programmi della fase 6b, mappe delle differenze `diff_*.txt`); copie dei salvataggi `save_prove7\` (`list.txt`, file vecchi degli slot usati in `old_slots\`); copia della cartella dei salvataggi all'inizio `save_inizio_stage7\`; rapporto `stage-7-report.md`. Offset relativi alla base del blocco. Le cose dedotte sono scritte come tali.

Slot usati: 10 = copia dello slot 4 (master della coppia B, Roma), 11 = copia dello slot 5 (slave, Benevento), 7 = copia dello slot 4 (master del punto 3), 12 = carriera nuova (Brentford), 8 = punto 4. Dopo ogni primo caricamento di un file del giorno zero si è salvato prima di fare il dump (il primo caricamento cambia 165.107 byte). **Nuovo**: due primi caricamenti dello stesso file (slot 10 e slot 7, entrambi copie dello slot 4) danno lo stesso blocco salvo il puntatore: il cambiamento del primo caricamento non è casuale (visto una volta).

### Nascita della coppia (coppia B, giorno zero)

Nella slave (`birth-slave`): tutto il blocco della master salvo, tenuti dalla slave:
- coda `0x1642A30-0x1880000` (puntatore `0x1877070` mai scritto) e formazione `0x0CB7000-0x0CB8000`;
- segni dell'utente nei record dei due club utente (`+0x28C`-`+0x293`, `+0x41C`-`+0x41F`);
- **la lega della slave**: Serie BKT (`0x52`), giornate e schede n. 3684-4063;
- **la sua lista d'ordine**: Serie BKT a `0x0C1D968` (trovata cercando l'insieme dei club in `0x0C13000-0x0C36000`; Serie A `0x0C15820`, Premier League `0x0C1550C`);
- **le 33 schede intere dei giocatori del club B e le parti della rosa** nel suo record (`+0x14C`-`+0x28B`, `+0x294`-`+0x2EB`, numero `+0x426`), così le schede coincidono con la tabella contratti dell'utente della slave;
- calendario per giorni ricostruito: 1 voce cambiata (12/09 Coppa Italia: sorteggio della slave n. 5477 → sorteggio della master n. 5473 Mantova - Benevento).

18.659 intervalli, 82.985 byte (31.651 diversi). Nella master (`birth-master`): giornate e schede della Serie BKT della slave (sorteggio mescolato, Benevento primo), lista d'ordine, schede e rosa del Benevento: 793 intervalli, 7.599 byte (5.364 diversi). Entrambe salvate e ricaricate: blocco = scritto salvo il puntatore.

**Differenza tra i due mondi nati**: 18.513 byte, **tutti della parte utente**: tabelle per giocatore della coda (`0x167xxxx`, `0x168xxxx`, `0x16Bxxxx`, `0x16Cxxxx`, `0x16Exxxx`: circa 16.400), calendario per giorni 623, tabella contratti dell'utente 414, `0x187xxxx` 306, formazione 265, zona dell'allenatore `0x17B5xxx` 157, agenda 64, altre tabelle della coda 245, segni dell'utente nei due record dei club 14, puntatore 4. Nessuna scheda di giocatore, calendario, scheda partita, lista d'ordine o foglio squadra diverso.

A schermo: menu della slave con la Serie BKT e il Benevento primo, striscia con la Coppa Italia della master (12/09 Mantova - Benevento, ma con lo stadio "Stadio Olimpico": causa non trovata); `Database → Informazioni squadra → Benevento` nella master: 33 giocatori = la rosa della slave. Le classifiche delle leghe non dell'utente a 0 punti sono **in ordine alfabetico in tutti e due i mondi** (Serie BKT nella master, Serie A nella slave): la lista d'ordine conta solo per la lega dell'utente (dedotto). Il calendario completo di un'altra lega non si vede a schermo (solo il `Programma` dell'utente): verificato dal confronto dei blocchi.

Giudizio: **funziona**; dopo la nascita i mondi differiscono solo nella parte dell'utente.

### Ciclo completo, coppia B, 3 giornate di campionato più una di coppa

Per ogni giro: (1) slave: `Salta l'incontro` fino alla prima fermata dopo la partita del club B; (2) dump, salvataggio, caricamento della master; (3) master: `lpsync.py clubb` (partita, righe nei record dei club, giocatori, rosa) e `reswrite.py ext 0x52` se esiste la serie esterna della Serie BKT; (4) master avanti finché la sua data è >= quella della slave, senza passare la prossima partita del club B; dump, salvataggio; (5) slave: `lpsync.py loop-slave` + `reswrite.py ext 0x52` e `ext 0x12`, salvataggio, ricaricamento, confronto, schermate.

| Giro | Partita del club B (slave) | Fermate slave | Scritto nella master (data) | Fermate master (Roma) | Trapianto | Byte nella slave | Differenza dopo |
|---|---|---|---|---|---|---|---|
| 1 | SB g1 22/08 Benevento 1-0 Catanzaro | 01/08, 04/08, 16/08, 21/08, 22/08, **27/08** | n. 3684 + 2 righe + 33 giocatori (359 byte), al 01/08 | 01/08, 04/08, 13/08, 19/08, 21/08, 22/08 (Roma 0-4 Milan), 26/08, **27/08** | 27/08 → 27/08 | 86.605 | 20.002 |
| 2 | Coppa Italia 12/09 Mantova 4-2 Benevento | 27/08, 30/08, 31/08 (ultimo giorno di mercato), 12/09, **19/09** | n. 5473 + 33 giocatori (329 byte), al 27/08 | 27/08, 29/08, 31/08, 09/09, 15/09, **19/09** | 19/09 → 19/09 | 67.717 | 20.435 |
| 3 | SB g2 19/09 Entella 1-0 Benevento | 19/09, **22/09** | n. 3694 + 2 righe + 33 giocatori (246 byte) + righe esterne SB, al 19/09 | 19/09 (Roma 3-1 Torino), **22/09** | 22/09 → 22/09 | 19.092 | 20.432 |
| 4 | SB g3 26/09 Benevento 2-0 Juve Stabia | 22/09, 26/09, **03/10** | n. 3704 + 2 righe + 33 giocatori (319 byte) + righe esterne, al 22/09 | 22/09, 23/09, 26/09, 30/09, **03/10** | 03/10 → 03/10 | 54.182 | 20.679 |

"Differenza dopo" = master contro slave ricaricata: solo parte utente, più i byte `+0x113` che ogni caricamento cambia (198 e 109) e un elemento dei fogli squadra riscritto dal gioco al caricamento della slave (17 byte a `0x0C7D404` nel giro 2, 21 byte a `0x0C7AC2D` nel giro 4; liste di indici, probabilmente la formazione del club B ricostruita dalla formazione dell'utente: dedotto).

- **Ordine di gioco**: in ogni giro la slave ha giocato per prima e **ha aspettato** mentre la master recuperava con 1-6 fermate. La master ha sempre avuto una fermata proprio alla data della slave: **nessun salto di data**, 0 giorni saltati, 0 byte persi dalla slave per un salto.
- **La partita del club B è entrata nella master prima che la master arrivasse a quella data** (da 1 a 21 giorni prima); la master non l'ha rigiocata (scheda giocata → saltata; visto 4 volte su 4). Niente da annullare.
- **Cosa ha fatto l'IA della master al club B nel frattempo**: nessun risultato suo, nessun trasferimento (33 giocatori nei due mondi dopo ogni giro, parti della rosa uguali; mercato chiuso il 31/08 in tutti e due).
- **A schermo dopo ogni giro**: classifiche di Serie BKT e di Serie A, risultati del club B e del club A uguali nei due mondi (stessi punti, partite, gol).
- **Differenze rimaste**: (1) ordine delle squadre a pari punti, differenza reti e gol fatti (la slave usa l'ordinamento di `reswrite.py`, il gioco un'altra regola, non trovata); (2) classifica marcatori della slave: è la sua finché la giornata dopo non la ricostruisce, e allora mescola le partite vecchie della master con la sua simulazione dell'ultima giornata (sta fuori dal blocco, nessuno strumento la scrive); (3) frecce (serie "classifica precedente" fuori dal blocco) della slave; (4) stadio della partita di coppa nella striscia.
- **Righe esterne**: la regione esterna ha una serie per lega a posizioni fisse: Premier League `+0x4978`, Serie A `+0x61F4`, Serie BKT `+0x13E50` (base `0x7ff4e5240000` per tutti i caricamenti dei punti 1-3, `0x7ff4e4de0000` col caricamento dello slot 8: la base può cambiare). Esiste anche per una lega non dell'utente (la slave del Benevento ha quella di Serie A, la master quella di Serie BKT, creata alla prima giornata della lega: dedotto, al 01/08 non c'era). Dopo ogni trapianto vanno riscritte tutte e due nella slave.

Giudizio: **funziona**. Regola usata: la slave gioca per prima la partita del club B; la partita entra nella master prima che la master arrivi a quella data; la master recupera fino alla data della slave; trapianto alla stessa data. Non provati: un salto di data vero, un trasferimento del club B fatto dall'IA della master.

### Due nazioni diverse (Brentford, Premier League)

- Club: Brentford FC (`0x04150003`), il primo della Premier League (in ordine alfabetico) senza coppe europee nel mondo della master. Creazione: `Campionato Master → Nuovo → Formazione club → OK → Premier League (2 giù da Jupiler Pro League) → Brentford (3 giù) → aspetto 1 → OK → Impostazioni allenatore → Impostazioni generali` (predefinite, come nella fase 1). Nei filmati **tre** domande, tutte con la prima risposta: obiettivo ("…arrivare in 6ª posizione…" → "Sono d'accordo."), conferenza stampa ("Quali sono i suoi piani?" → "Ho le mie idee."; "Che stile di gioco…?" → "Voglio vedere un calcio pulito e sportivo."). Salvata nello slot 12. Master: slot 7 = file dello slot 4.
- Nascita: `birth-slave` 26.034 intervalli, 91.985 byte (39.045 diversi); calendario per giorni: 17/10 Coppa di Lega (`0x17`) n. 5449 Ipswich - Brentford della slave → n. 5445 "- - Brentford" della master (nel sorteggio della master il Brentford aspetta la vincente di un turno prima). `birth-master` 791 intervalli, 7.016 byte. Mondi nati: 19.471 byte di differenza, solo parte utente.
- Un giro: slave 01/08, 04/08, 13/08, 21/08, 22/08 (**Brentford 3-0 Tottenham**), 27/08; nella master al 01/08: n. 0 + 2 righe + 32 giocatori (368 byte); master fino al 27/08 (Roma 4-0 Milan); trapianto 27/08 → 27/08 (85.477 byte), righe esterne di Premier League e Serie A riscritte; differenza dopo 20.751 byte (parte utente + 197 byte di caricamento). A schermo Premier League e Serie A uguali.
- **Differenze rispetto alla stessa nazione**: differenza del giorno zero più grande (63.163 byte contro 55.511) con un **campo nuovo: giocatore `+0x17A` diverso per 7.083 giocatori** (dagli slot 19.500 circa in su), che nella coppia B (due carriere create il 29/11) non c'era; causa non trovata (giorno di creazione o file di modifica, dedotto); il trapianto prende quello della master. La lega dell'utente della slave è la Premier League (lista `0x0C1550C`, serie esterna `+0x4978`); le due leghe italiane nella slave vengono tutte dalla master. Le date di agosto-settembre della Premier League sono le stesse della Serie A, quindi stesse fermate. Nient'altro di diverso.

Giudizio: **funziona come nella stessa nazione**. Non fatti: un secondo giro, una partita di coppa inglese, una nazione con date diverse dalla Serie A.

### Classifica a zero dopo il trapianto del cambio di stagione (slot 8)

- **Causa (vista)**: dopo il cambio di stagione fatto dalla slave, la classifica di Serie A mostrata (menu e `Classifica`) **non** è la serie a `+0x61F4`. Lì (e a `+0x65B8`, la precedente) lo slot 8 ha ancora la **classifica finale 2026-27** (Roma 79…, con Sassuolo, Frosinone, Monza). Quella mostrata è una serie nuova a `+0xC8778` della regione esterna: 20 righe costruite dal cambio di stagione della slave **con i club della sua Serie A 2027-28** (Benevento dentro, Hellas Verona fuori), seguite da 5 righe vuote (club e posizione `0xFFFFFFFF`). Dopo il trapianto la lega ha il Verona e non il Benevento; alla giornata 1 e 2 il gioco ha solo riordinato le righe, con tutti i valori a 0 (dedotto: se i club della serie non coincidono con la lega, i valori non vengono riempiti).
- `ssnext.py find 0x12` elenca questa serie ("19 of 20 are current members") tra 26 candidate; la riparazione della fase 6b scrive la serie vecchia a `+0x61F4`, che è quella mostrata solo se la slave ha saltato il cambio (T2, T3).
- **Riparazione (vista)**: una prima scrittura alla riga sbagliata (`+0xC87DC`, prima riga con i club giusti) ha dato a schermo una classifica di 25 righe; annullata con i 400 byte salvati. Poi `ssnext.py write 0x12 <base+0xC8778> --write`: `Classifica` giusta subito (Juventus 5-0 in testa, Verona presente, Benevento sparito); salvato nello slot 8 e ricaricato: menu giusto; una giornata (29/08/2027, Cagliari 0-1 Inter): il gioco ha aggiornato da solo la serie, righe = classifica dalle schede 20 su 20.
- Giudizio: **trovato e riparato**. Il prodotto deve riscrivere la serie **corrente** della lega dell'utente, che dopo un cambio di stagione fatto dalla slave è una serie nuova (qui `+0xC8778`), non `+0x61F4`. Come trovarla in generale (oltre a "la serie con i club della stagione nuova della slave") resta aperto.

### Cartellini, squalifiche, infortuni

Non fatto: nessun giocatore del Benevento era infortunato, squalificato o ammonito (`Info sulla mia squadra → Stato giocatore` al 03/10: "Nessun giocatore è assente"; pagine "Squadre nazionali", "Assenti dalla competizione", "Squadra"). Nessuna posizione trovata.

### Imprevisti

- Nessun blocco, nessun crash. Il programma di avanzamento si è fermato una volta sul lungo video della Champions League (09/09, "schermata sconosciuta" dopo 40 s); ripartito con un'attesa più lunga.
- Scivolate di navigazione (tutte lette dalle schermate prima di un tasto di conferma): un Invio ha aperto `Diventa un Mito` invece di `Campionato Master`; due volte il menu `Database` ha aperto la lega sbagliata. Una scrittura esterna sbagliata nel punto 4, annullata prima del salvataggio.

### Stato finale

- Slot 1, 2, 4, 5, 19: non toccati (sha256 uguali a `save_inizio_stage7\`).
- Slot 7 (`ML00000006`): master del punto 3, Roma 27/08/2026 sincronizzata col Brentford. Slot 8 (`ML00000007`): slave T1 Cagliari 27/08/2027 con le righe esterne riparate. Slot 10 (`ML00000009`): master della coppia B, Roma 03/10/2026 dopo il giro 4. Slot 11 (`ML0000000A`): slave della coppia B, Benevento 03/10/2026 sincronizzata. Slot 12 (`ML0000000B`): slave del punto 3, Brentford 27/08/2026 sincronizzata. Slot 14-18 non usati. Elenco: `save_fine_stage7.txt`.
- Gioco chiuso con `WM_CLOSE` dal menu principale; `sealog.py` e `awake.py` fermati.

### Domande aperte

- Un salto di data vero nel ciclo e i dati dell'utente che la slave perderebbe (misurati nella fase 4 per 19 giorni).
- Trasferimenti del club B fatti dall'IA della master (non successi).
- Regola del gioco per l'ordine a pari merito; classifiche marcatori e assist e serie "precedente" fuori dal blocco (non scritte).
- Gli elementi dei fogli squadra riscritti al caricamento della slave (di chi sono, se la master deve riceverli).
- Campo `+0x17A` del giocatore (differenza del giorno zero nella carriera nuova).
- Stadio "Stadio Olimpico" per una partita di Coppa Italia nella striscia della slave.
- Come trovare in generale la serie esterna corrente di una lega.
- Cartellini, squalifiche, infortuni.

## Esplorazione sincronizzazione — affari tra i due club (30/11/2026)

Spike, fase 8 (ramo `esplorazione-sync`), 30/11 07:48-09:45. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`; nessun crash, nessun blocco, nessuna chiusura forzata; chiuso con `WM_CLOSE` dal menu principale. Domande: scrivere da fuori, nei due mondi, gli affari tra il club A (utente della master) e il club B (utente della slave): cessione A → B, acquisto B → A, scambio, prestito A → B con opzione di riscatto (fine prestito senza riscatto e riscatto esercitato da fuori), prestito B → A; se l'IA della master tocca i giocatori del club B col mercato aperto e come annullarlo. Strumenti nuovi:
- `tools\dlwrite.py` (scrive solo con `--write`, dopo aver salvato tutto il blocco): `sell` (cessione o prestito in uscita con `--loan-end`), `buy` (acquisto o prestito in entrata), `swap` (scambio), `exercise` (riscatto esercitato da fuori, lato proprietario o lato club in prestito), `slave` (trapianto del ciclo master → slave più la parte utente del club B ricavata dalle due liste rosa), `undo` (annulla nella master le mosse dell'IA sul club B), `restore` (rimette il blocco vivo com'era in un dump), `sheets` (liste dei fogli squadra);
- `tools\dlwatch.py` (sola lettura): `moves` e `series`, cosa è cambiato a un club e a dei giocatori tra due dump o lungo tutti i dump del registratore;
- `tools\dlrank.py`: `save`, `write`, `calc`, righe di marcatori e assist fuori dal blocco.

Dove sta il materiale (dentro `.superpowers\spike\2026-11-29-esplorazione-sync\`, fuori da git): dump `dumps8\`; schermate `shots8\`; programmi e registri `stage8\` (copie dei programmi della fase 7, `diff_*.txt`); copie dei salvataggi `save_prove8\` (`list.txt`, file vecchi degli slot usati in `old_slots\`); copia della cartella dei salvataggi all'inizio `save_inizio_stage8\`; rapporto `stage-8-report.md`. Offset relativi alla base del blocco; denaro in yen come a schermo (valore × 12.500). Le cose dedotte sono scritte come tali.

Slot usati: 13 = `save_prove7\m10_born_ML00000009` (master della coppia B nata al giorno zero, Roma, 01/08/2026), 14 = `save_prove7\s11_born_ML0000000A` (slave, Benevento, 01/08/2026): mercato estivo aperto; 15 e 16 = copie degli slot 10 e 11 (coppia B al 03/10/2026) per la fine del prestito.

### Fogli squadra: come trovarli senza confronto (nuovo)

Servono a ogni affare (la `Rosa squadra` dei club IA e la formazione IA li leggono, fase 5).
- Elementi di `0x258` byte da `0x0C4CA1C`; **indice = token del club & 0x3FFF** (= indice del record del club); `+0` u32 l'indice stesso, `+4` u32 id dell'allenatore (= `+0x290` del record di un club IA), `+8` nome dell'allenatore, poi i moduli salvati, a `+0x20C` l'intestazione, **a `+0x220` la lista di 40 u8 (indici della lista rosa, titolari per primi)**, a `+0x248..+0x24D` e `+0x251` i ruoli.
- Controllato su Cagliari (22), Como (23), Torino (37) nei dump della fase 5 e su Roma (35) e Benevento (315) qui.
- **L'elemento 731 (uno dopo l'ultimo club) è la formazione dell'utente**: `0x0C4CA1C + 731 × 0x258 + 0x220 = 0x0CB7D84`. L'elemento del club utente ha la stessa lista (Roma 35 nella master = elemento 731; Benevento 315 nella slave = elemento 731 della slave).
- `dlwrite.py sheets SRC TOKEN…` le stampa. Ogni affare rimappa le liste dei club coinvolti come fa il gioco (indice uscito tolto, indici più alti − 1, un titolare uscito sostituito dal primo della panchina, ruoli spostati; l'indice di chi arriva c'era già come segnaposto, quindi all'arrivo la lista non cambia).

### I cinque affari della coppia nata (01/08/2026)

| | Affare | Giocatori | Condizioni scritte |
|---|---|---|---|
| D1 | cessione A → B | Devyne Rensch (139830) | ¥ 600.000.000, contratto 31/08/2029, ingaggio ¥ 75.000.000 |
| D2 | acquisto B → A | Simone Verdi (41011) | ¥ 250.000.000, 31/08/2028, ¥ 150.000.000 |
| D3 | scambio | Davide Lamesta (184019) B → A, Emanuele Lulli (179091) A → B | la Roma paga ¥ 100.000.000; Lamesta 31/08/2030 ¥ 60.000.000, Lulli 31/08/2029 ¥ 50.000.000 |
| D4 | prestito A → B, 1 anno | Niccolò Pisilli (160615) | ¥ 50.000.000, fine 30/06/2027; opzione ¥ 900.000.000 (+ ingaggio ¥ 100.000.000) solo nei dati di DualML |
| D5 | prestito B → A | David Okereke (112461) | ¥ 30.000.000, fine 30/06/2027 |

**Nella master** (`dlwrite.py sell/buy/swap`, un `--pre` per affare; 80/43/83/73/43 intervalli, 766/386/914/596/359 byte):
- scheda: definitivo → `+0xFC` nuovo club, `+0x130` vecchio club, `+0x138` data, `+0x108` scadenza, `+0x12C` ingaggio, `+0x10C |= 0x30`; verso l'utente coppia `0003:02C0` aggiunta allo storico, dall'utente coppia tolta e `+0x117 |= 0x40` (come la cessione del gioco); prestito → `+0xFC` chi lo prende, `+0x130` proprietario, `+0x13C` fine, `+0x11A = 1`, `+0x10C |= 0x30`, in uscita anche `+0x117 |= 0x41` (come il prestito in uscita del gioco); contratto e ingaggio invariati;
- record dei due club: lista rosa `+0x14C`, numeri di maglia `+0x29A` (il più basso libero), numero `+0x426`;
- fogli squadra: formazione dell'utente (elemento 731), elemento 35 della Roma, elemento 315 del Benevento, rimappati;
- tabelle dell'utente A: cessione → righe azzerate, copie `0x6C` chiuse, stato C3; acquisto → prima riga libera (corpi copiati da Mancini), stato C1; prestito in entrata → stato C2; **prestito in uscita → righe "fill" tenute, copie `0x6C` chiuse, riga di stato spostata in fondo alle righe usate con C2** (regola del gioco, fase 5 (d));
- budget `0x16ECC04`: ¥ 13.146.250.000 → **¥ 13.416.250.000**.

**Nella slave** (`dlwrite.py slave dumps8\M_deals_reload --budget -270000000 --template 131142`, una scrittura, 87 intervalli, 1.874 byte): il trapianto del ciclo (regole di `lpsync loop-slave`) porta le sei schede, le parti delle rose e i fogli; la parte utente del club B si ricava dalla lista rosa prima (slave) e dopo (master): uscita definitiva (Verdi, Lamesta) → righe azzerate, C3; uscita con `+0x13C` e proprietario Benevento (Okereke) → regola del prestito in uscita; entrata senza fine prestito (Rensch, Lulli) → prima riga libera (corpi da Maita), C1, riga contratti con la data; entrata in prestito (Pisilli) → C2; formazione rimappata; budget − ¥ 270.000.000 → **¥ 1.932.912.500**.

**A schermo** (01/08): master — `Schema di gioco` con Okereke, Lamesta, Verdi titolari (scritti nelle posizioni 8-10); `Trattative` ¥ 13.416.250.000; `La mia squadra` 32 giocatori su 33 (Okereke in prestito non c'è, come col prestito del gioco), Verdi 31/8/2028, Lamesta 31/8/2030; `Database → Benevento`: Rensch, Lulli, "Altri 1", nessun buco. Slave — `Schema di gioco` con Pisilli, Lulli, Rensch (valore di squadra 45: il valore di prima non è stato guardato); `La mia squadra` ¥ 1.932.912.500, Rensch e Lulli 31/8/2029, Pisilli assente; `Database → Roma`: Verdi, Lamesta, Okereke nell'ordine dei titolari; pagina di Okereke con la maglia della Roma. Le 9 pagine del giocatore non hanno contratto né storia. `Notizie di calciomercato` e `Titoli vinti` sono spenti al 01/08: la storia dei trasferimenti non si è potuta vedere. **Storia degli acquisti, conti e notizie esterne non scritti.**

**Salvataggio, ricaricamento, partite**: master ricaricata = scritto salvo `+0x113` dei 6 giocatori e il puntatore; slave ricaricata = scritto salvo il puntatore. **Mondi dopo gli affari: 18.730 byte, solo parte utente** (più 6 byte della formazione del Benevento scelta nella slave); nessuna scheda e nessuna parte di rosa diversa. Slave 22/08 Serie BKT g1 (`Salta l'incontro`): Benevento 0-3 Catanzaro, **Rensch, Lulli, Pisilli nella scheda partita, 90 minuti**. Master 22/08 Serie A g1: Roma 1-3 Milan, **Verdi, Lamesta, Okereke 90 minuti**. Nessun blocco.

### L'IA della master e il club B (mercato aperto)

Giro del ciclo con gli affari dentro: slave 01/08 → 27/08 (partita del 22/08), `lpsync.py clubb` nella master al 01/08, master 01/08 → 27/08 (8 fermate, mercato aperto). Cosa ha fatto l'IA della master (`dlwatch.py series`, tutti i dump giornalieri):
- **07/08: ha comprato per il Benevento Michał Perchel** (90722) dallo Jagiellonia: `+0xFC`, `+0x130`, contratto 31/01/2028 → 31/08/2027, ingaggio 622 → 706, data 06/08, `+0x11A` 4 → 0; rosa del Benevento 33 → 34;
- **07/08: ha messo in lista trasferimenti** Romano, Del Gaudio, Donatiello, Giugliano (`+0x11A` 0 → 2);
- nessuna cessione, prestito, rinnovo o svincolo; **niente sui sei giocatori degli affari**; la partita del club B non è stata rigiocata.
- Nella slave l'IA (la Roma è IA lì) ha messo in lista trasferimenti Lamesta (07/08) e Verdi (22/08) e ha mandato Perchel allo Strasburgo: roba della slave, il trapianto la cancella.

Cosa deve riscrivere la sincronizzazione dalla slave: le schede del club B (bandierine comprese; `clubb` già le copia); **per un arrivo deciso dall'IA**, la scheda del giocatore com'era **nella master** prima della mossa (la copia della slave è un giocatore di un altro club: qui dello Strasburgo), fuori dalla lista del club B e **di nuovo nella lista, nei numeri e nel conteggio del suo vecchio club** (fase 3: una scheda che la lista del suo club non contiene diventa svincolato al caricamento), fogli squadra dei due club rimappati; le parti della rosa del club B dalla slave; per simmetria (non visto) una partenza decisa dall'IA → di nuovo nel club B e fuori dalla lista del compratore.

**Annullamento provato** (`dlwrite.py undo dumps8\S_0827 dumps8\M_0801b`, 39 intervalli, 193 byte, al 27/08): Perchel rimesso com'era al 01/08 e nella lista dello Jagiellonia; schede e rosa del Benevento dalla slave; fogli rimappati. Salvato, ricaricato: blocco = scritto salvo 198 byte `+0x113` e il puntatore; **Perchel allo Jagiellonia, Benevento 33 giocatori, le quattro bandierine a 0**. Non visto a schermo.

Trapianto nella slave al 27/08 (`dlwrite.py slave`, 230.043 byte, 83.713 diversi; rosa del club B uguale, quindi nessuna parte utente) + `reswrite.py ext 0x52` e `0x12`: salvato, ricaricato; **mondi diversi per 20.107 byte, solo parte utente** (come il giro 1 della fase 7).

Giudizio: **sì, l'IA della master tocca il club B a mercato aperto** (un acquisto per il club B, bandierine di lista, e nel gennaio della coppia B 19 rinnovi di contratto del Benevento al 01/01 e due giocatori anche in lista prestiti al 03/01), ma in questa prova mai i giocatori degli affari e mai una cessione. `clubb` (schede e rosa del club B dalla slave, alla stessa data) annulla bandierine e rinnovi; un arrivo o una partenza decisi dall'IA vogliono anche il club di provenienza (`dlwrite.py undo`), provato una volta, regge al ricaricamento. Non visti: una cessione o un prestito di un giocatore del club B decisi dall'IA.

### Prestito con opzione: fine senza riscatto e riscatto da fuori

**Scostamento dichiarato**: il prestito di 1 anno (Pisilli, D4, fine 30/06/2027) è stato scritto e controllato come gli altri affari, ma la sua fine **non** è stata raggiunta. La fine del prestito è stata provata con **prestiti di 6 mesi (fine 31/12/2026)** su una copia della coppia B al 03/10/2026 (slot 15/16), e i due rami (a) e (b) **nella stessa coppia di mondi con due giocatori** invece che su due copie.

| Giocatore | Prestito | Opzione (dati di DualML) | Ramo |
|---|---|---|---|
| Rodrigo Mora (170711) | Roma → Benevento, ¥ 20.000.000, fine 31/12/2026 | ¥ 500.000.000 | (a) non usata |
| Edoardo Morucci (182082) | Roma → Benevento, ¥ 20.000.000, fine 31/12/2026 | ¥ 400.000.000, ingaggio ¥ 40.000.000, contratto 31/08/2029 | (b) esercitata da fuori il 18/11 |

Passi: master al 03/10 `dlwrite.py sell … --loan-end 31/12/2026` (due volte), salvata, ricaricata; slave al 03/10 `dlwrite.py slave` (due arrivi in prestito, C2, − ¥ 40.000.000) + righe esterne; slave fino al 18/11 (6 fermate); master: `clubb` e fino al 18/11 (10 fermate; nessuna mossa dell'IA sul Benevento in ottobre-novembre); master al 18/11 **`dlwrite.py exercise 182082 --fee 400000000 --wage 40000000 --end 31/08/2029`** (scheda: `+0x13C` tolto, data, scadenza, ingaggio; righe della Roma azzerate, stato C2 → C3; budget + ¥ 400.000.000); slave al 18/11 `dlwrite.py slave` (stato C2 → C1, budget − ¥ 400.000.000); slave fino al 03/01/2027 (11 fermate); master fino al 03/01.

- **Slave**: **il 01/01/2027 Mora è tornato alla Roma da solo** (`+0xFC` ← proprietario, `+0x130` ← Benevento, `+0x13C` tolto, `+0x11A` 1 → 0); poi la Roma (IA nella slave) lo ha rinnovato al 2030. Tabelle dell'utente del Benevento (fatto dal gioco): righe "fill", riga contratti e copie `0x6C` **tolte**, riga di stato **spostata in fondo e lasciata a C2**. **Morucci è rimasto al Benevento**: niente è tornato indietro al 31/12 → 01/01.
- **Master**: il 01/01 Mora alla Roma; righe della Roma tenute, copie `0x6C` rimesse dal gioco, stato C2; `La mia squadra` della Roma lo elenca (31/8/2027). Morucci al Benevento.
- **Ordine della sincronizzazione (errore mio, annullato)**: un primo `clubb` con la master al 18/11 e il dump della slave al 03/01 ha copiato la scheda di Mora **già tornato** alla Roma e la rosa del Benevento senza di lui in una master al 18/11, la cui lista della Roma non lo contiene (al caricamento sarebbe diventato svincolato, fase 3). Annullato subito con `dlwrite.py restore`; rifatto con `clubb --no-players` al 18/11 e `clubb` completo al 03/01. **Regola: le partite del club B possono entrare prima; schede e rosa del club B solo alla stessa data.**
- Trapianto al 03/01 (403.087 byte diversi dopo 2 mesi e mezzo): mondi diversi per 24.540 byte, solo parte utente (+ 29 byte di un foglio squadra riscritto al caricamento).
- **Trovato: `+0x11A = 1` segna "in prestito" e `La mia squadra` ne dipende.** Dopo il riscatto, nella slave `La mia squadra` elencava 33 giocatori su 34, **senza Morucci** (al 18/11 e al 03/01, dopo ricaricamento). Aggiungere la sua riga alle due tabelle esterne di `La mia squadra` (40 × 0x10, solo giocatori di proprietà; due copie in questa sessione) non ha cambiato niente (righe rimesse com'erano). **Portare `+0x11A` da 1 a 0** sì: 34/34, Morucci 31/8/2029, budget ingaggi − ¥ 40.000.000. Anche il rientro del gioco lo azzera. `dlwrite.py exercise` ora scrive `+0x11A = 0` (nella prova scritto a mano con `dealwrite.py poke 0x6F816 01 00` nei due mondi al 03/01).

Giudizio: **(a)** il gioco riporta da solo un prestito scritto da fuori alla sua scadenza nei due mondi (visto per il 31/12); **(b)** un riscatto scritto da fuori (scheda + righe + denaro nei due mondi, più `+0x11A = 0`) regge al 31/12 → 01/01 e al ricaricamento. Non visti: la fine al 30/06 con il cambio di stagione; se lo stato C2 rimasto sui prestiti rientrati conti più avanti.

### Avanzi: cartellini e classifica marcatori

- **Cartellini, squalifiche, infortuni (parziale)**: nelle 3.118 partite giocate della master al 03/01 ogni giocatore ha 90 minuti e i due byte "sempre 0" sono 0: **le partite simulate non registrano cartellini, cambi o infortuni nella scheda partita**. Nessun giocatore dell'utente assente (`Stato giocatore` della Roma al 03/01). Candidato (dedotto, non confermato a schermo): **giocatore `+0x10F`**, 0/1: dal 07/11 al 18/11 passa a 1 per 64 giocatori, tutti scesi in campo, e torna a 0 per 20 giocatori, nessuno sceso in campo; 515 giocatori a 1 al 18/11. Sembra "ammonito una volta / squalifica da scontare". Nessuna durata di infortunio trovata.
- **Classifica marcatori della slave (fatto)**: sta nella regione esterna (dimensione `resmap.EXT_REGION_SIZE`), **marcatori della Serie BKT a `+0x14610`, assist a `+0x1493C`**, 40 righe da 0x14 (slot, id, club, posizione, numero), stesse posizioni nei due mondi. Dopo il trapianto del 03/01 la slave mostrava la sua lista vecchia; `dlrank.py write` con le righe della master: `Classifica gol` subito uguale alla master, ed è uguale ai gol contati dalle schede partita della slave (20 su 20). Salvato e ricaricato: righe uguali (stanno nel salvataggio). Dopo una giornata (03/01, `Salta l'incontro`): lista aggiornata e ancora uguale alle schede partita (20 su 20). **La copia della master regge.** Con la fase 7 (dedotto): il gioco ricostruisce la lista dalle schede partita a ogni giornata; la scrittura serve solo tra il trapianto e la giornata dopo.

### Ricetta minima per affare e per mondo

Offset: scheda `P = 0x40 + slot × 0x17C`; club `C = 0xADF4CC + (token & 0x3FFF) × 0x690`; lista del foglio `S(t) = 0x0C4CA1C + (token & 0x3FFF) × 0x258 + 0x220`; formazione dell'utente `U = 0x0CB7D84`; tabelle dell'utente come `dealwrite.TABLES`; stato `0x17B5AB4` (`+0xC`); budget `0x16ECC04`. Prima la master (da fuori), poi la slave col trapianto del ciclo e la sua parte utente, alla stessa data.
- **Definitivo A → B** — master: `+0xFC` B, `+0x130` A, `+0x138`, `+0x108`, `+0x12C`, `+0x10C |= 0x30`, `+0x117 |= 0x40`, coppia dello storico di A tolta; liste, numeri e conteggi dei due club; rimappa U, S(A), S(B); righe di A azzerate, copie `0x6C` chiuse, stato C3; budget + prezzo. Slave: righe nuove (corpi da un modello), riga contratti, stato C1; rimappa U; budget − prezzo.
- **Definitivo B → A** — lo specchio (coppia `0003:02C0` aggiunta; righe di A nuove, C1; nella slave righe azzerate, C3).
- **Scambio** — cessione poi acquisto (così chi arriva prende le righe liberate), più il conguaglio nei due budget.
- **Prestito A → B** — master: `+0xFC` B, `+0x130` A, `+0x13C` fine, `+0x11A = 1`, `+0x10C |= 0x30`, `+0x117 |= 0x41`; liste; rimappa; righe di A **tenute**, copie `0x6C` chiuse, riga di stato in fondo con C2; budget + costo; opzione solo nei dati di DualML. Slave: righe nuove con stato C2; rimappa U; budget − costo.
- **Prestito B → A** — master come un acquisto con `+0x13C`, `+0x11A = 1`, proprietario B; stato C2. Slave: regola del prestito in uscita; budget + costo.
- **Riscatto** — scheda: `+0x13C = 0x0000FFFF`, **`+0x11A = 0`**, data, scadenza, ingaggio; lato proprietario righe azzerate e C3, budget + prezzo; lato club in prestito stato C2 → C1, budget − prezzo.
- **Fine del prestito** — niente: il gioco riporta il giocatore nei due mondi.
- **Mossa dell'IA sul club B nella master** — `clubb` alla stessa data; per un arrivo o una partenza anche il club di provenienza, i fogli e la scheda della master di prima (`dlwrite.py undo`).
- Dopo ogni trapianto: `reswrite.py ext` per le due leghe; righe di marcatori e assist (`dlrank.py write`) se lo schermo deve essere giusto prima della giornata successiva.
- Non serve per niente di visto: storia degli acquisti, conti, eventi di mercato, messaggi, notizie esterne, nodi esterni dei contratti, tabelle esterne di `La mia squadra`.

### Imprevisti

Nessun blocco, nessun crash, nessuna chiusura forzata, mai dentro una partita. Due filmati di conferenza stampa con `Salta` sono andati avanti da soli. Scivolate di navigazione lette dalle schermate prima di ogni conferma (`Diario` aperto dal tab, sottomenu del Database che ricorda l'ultima voce). Una scrittura sbagliata (il `clubb` anticipato), annullata subito.

### Stato finale

- Slot 1, 2, 4, 5, 10, 11, 19: non toccati (sha256 uguali a `save_inizio_stage8\`).
- Slot 13 (`ML0000000C`): master della coppia nata, Roma 27/08/2026 con i cinque affari, un giro e l'acquisto dell'IA annullato. Slot 14 (`ML0000000D`): slave, Benevento 27/08/2026 sincronizzata. Slot 15 (`ML0000000E`): copia della master della coppia B, Roma 03/01/2027 (Mora rientrato, Morucci riscattato, `+0x11A` corretto). Slot 16 (`ML0000000F`): copia della slave, Benevento 03/01/2027 sincronizzata, con `+0x11A` corretto e le righe dei marcatori della master. Elenco: `save_fine_stage8.txt`.
- Gioco chiuso con `WM_CLOSE` dal menu principale; `sealog.py` e `awake.py` fermati.

### Domande aperte

- La fine di un prestito al 30/06 con il cambio di stagione, nei due versi; lo stato C2 lasciato sui prestiti rientrati.
- Il valore di squadra 45 nella slave dopo gli affari (non confrontato).
- Una cessione o un prestito di un giocatore del club B decisi dall'IA della master; rinnovi a schermo.
- Cartellini, squalifiche, infortuni: `+0x10F` solo candidato; infortuni non trovati.
- Storia degli acquisti, conti, eventi, messaggi e notizie per gli affari scritti (mai scritti; nessuna schermata vista ne ha sentito la mancanza).

## Esplorazione sincronizzazione — stessa lega, scontro diretto e salto di data (30/11/2026)

Spike, fase 9 (ramo `esplorazione-sync`), 30/11 09:37-11:25. Un avvio del gioco con `FL 2027 start.exe` e clic vero su `Ignora`, nessun crash, nessun blocco, nessuna chiusura forzata; chiuso con `WM_CLOSE` dal menu principale. Domande: far nascere una coppia con i due club nella stessa lega (un solo calendario, partita dell'utente prima in ogni mondo), il ciclo su più giornate con i due club che giocano negli stessi giorni, lo scontro diretto giocato una volta sola, un salto di data vero dentro il ciclo. Strumento nuovo `tools\slsync.py` (scrive solo con `--write`, dopo aver salvato tutto il blocco, e rilegge):
- `order`: posizione dei club in ogni giornata della lega comune;
- `birth-slave DUMP_MASTER [--whole]`: trapianto del giorno zero per la stessa lega;
- `birth-master DUMP_SLAVE`: giocatori e rosa del club B nella master;
- `clubb DUMP_SLAVE [--no-players]`: partite giocate dal club B (numeri della slave riportati a quelli della master), righe nei record dei club, giocatori;
- `loop-slave DUMP_MASTER [--keep-b] [--timestate]`: trapianto del ciclo, stessa data o salto di data;
- `cupfix DUMP_SLAVE`: vincitore di una partita di coppa del club B scritta da fuori, messo nel turno dopo della master (problema nuovo, sotto);
- `cmp MASTER SLAVE`: differenze che restano tolto l'ordine documentato dentro le giornate.

Dove sta il materiale (dentro `.superpowers\spike\2026-11-29-esplorazione-sync\`, fuori da git): dump `dumps9\`, schermate `shots9\`, programmi e registri `stage9\` (copie dei programmi della fase 8, più `progscan.ps1` e `pgcheck.py` per leggere `Programma` con l'OCR, `jumpcmp.py`, `notes.txt`, mappe `cmp_*.txt`), copie dei salvataggi `save_prove9\` (file vecchi degli slot usati in `old_slots\`), copia della cartella all'inizio `save_inizio_stage9\`, rapporto `stage-9-report.md`.

Slot usati: 6 = copia dello slot 1 (master della coppia C, Roma, giorno zero), 7 = copia dello slot 2 (slave, Cagliari), 9 = slave prima dello scontro diretto (prova di controllo), 12 = copia dello slot 2 (prova dell'altra numerazione), 8 = copia dello slot 1 non usata.

### Nascita della coppia nella stessa lega (Serie A)

Sorteggio della master: Roma prima in tutte le 38 giornate, Cagliari dalla posizione 0 alla 6; **scontro diretto alla giornata 6, 03/10/2026, n. 430** (e giornata 25, 01/02/2027, n. 620), con la partita in posizione 0 in tutti e due i mondi. Numeri di partita 380 + 10 × giornata + posizione.

Due modi per mettere prima la partita del club B nella slave:
- **(P) il numero resta con la posizione** (usato per la coppia): in ogni giornata si scambiano le *coppie di squadre* del record 0 e del record del club B; numero e campo `(slot << 6 | giornata)` restano al loro posto; nelle schede partita si scambia tutto il corpo da `+0x07` (giocata, data, `+0x0C`, ora, casa, ospite, risultato, giocatori) tra i due numeri, la testa (`+0x00` numero, `+0x04` competizione, `+0x06` turno) resta. È la forma che il gioco usa nei suoi sorteggi (la partita dell'utente ha sempre il primo numero della giornata). La stessa partita del club B ha **numeri diversi nei due mondi** (giornata 1 Monza - Cagliari: n. 385 nella master, n. 380 nella slave), salvo negli scontri diretti. Si riconosce in tutti e due i mondi da (giornata, casa, ospite); `slsync.reorder` porta un mondo sull'altro ed è l'inverso di se stesso.
- **(W) il numero va con la coppia** (`--whole`, solo prova, slot 12): i due record da 0x20 si scambiano interi, le schede partita restano quelle della master.

Nella slave (`birth-slave`): tutto il blocco della master con la Serie A nell'ordine (P), salvo, tenuti dalla slave: coda `0x1642A30-0x1880000`, formazione, puntatore, segni dell'utente nei record dei due club, **lista d'ordine della Serie A `0x0C15820`** (Cagliari primo), le 30 schede del Cagliari e le parti della rosa. 36 giornate riordinate; calendario per giorni: 1 voce cambiata (17/10 Coppa Italia, n. 5493 → n. 5480 Venezia - Cagliari); agenda: nessuna. 19.018 intervalli, 83.821 byte (31.453 diversi). Nella master (`birth-master`): schede e rosa del Cagliari, 30 intervalli, 119 byte (40 diversi). Entrambe salvate e ricaricate: blocco = scritto salvo il puntatore.

**Differenza tra i mondi nati**: senza togliere l'ordine, giornate della Serie A 448 byte e schede partita 550 byte; dopo `reorder` **0 e 0**. Il resto, 19.585 byte, è tutto parte utente (tabelle della coda, contratti, calendario per giorni, formazione, agenda, lista d'ordine 58 byte, segni dell'utente 14). Nessuna scheda di giocatore, rosa, scheda partita o foglio squadra diverso.

A schermo: menu della slave con il Cagliari primo e la striscia del sorteggio della master (22/08 Monza - Cagliari, 29/08 Cagliari - Bologna, 19/09 Napoli - Cagliari, 23/09 Cagliari - Udinese); menu della master invariato. `Programma` di tutta la stagione letto con l'OCR (22 schermate per mondo, 14 giorni per schermata) e confrontato con il blocco **dell'altro mondo**: Roma 41 partite su 41, Cagliari 39 su 39 (38 di campionato e la Coppa Italia), avversari e date giusti (un errore di lettura: "aotogna" per Bologna).

**L'altra numerazione (W), prova sullo slot 12**: calendario per giorni **37 voci cambiate** (le voci di gennaio-marzo 2027 della slave tengono la partita dell'utente come primo numero della giornata) e la voce dell'agenda del 22/08 n. 380 → 385; striscia giusta; una giornata: partita del Cagliari giocata come partita dell'utente con `Salta l'incontro` (Monza 2-0 Cagliari nella scheda n. 385), 10 partite giocate e nelle schede giuste, classifica = calcolata 20 su 20. Quindi **il numero non deve per forza restare con la posizione** (visto per una giornata): vanno bene tutte e due. (P) tiene la forma nativa e i numeri del calendario per giorni e dell'agenda della slave (0 voci cambiate); (W) tiene uguali le schede partita nei due mondi ma vuole rinumerati calendario per giorni e agenda.

Agenda (vista, non corretta): la slave ha la voce `tipo 1, 22/08, n. 380, avversario Monza` del suo sorteggio, dove il Cagliari giocava in casa; nel calendario comune gioca fuori. Numero e avversario coincidono per caso; il significato casa/fuori del tipo 1 non è provato. Nessun effetto visto.

Giudizio: **funziona**. Un solo calendario di Serie A, Roma prima nella master, Cagliari prima nella slave, lo scontro diretto primo in tutte e due; dopo la nascita i mondi differiscono solo nella parte utente e nell'ordine dentro le giornate.

### Ciclo sulla stessa lega (sei giri)

Per ogni giro: (1) slave: `Salta l'incontro` fino alla prima fermata dopo la partita del club B; dump, salvataggio; (2) master: `slsync.py clubb --no-players` (solo partite, a qualsiasi data) e `reswrite.py ext 0x12`; (3) master avanti finché la sua data è >= quella della slave; alla stessa data `slsync.py clubb` con i giocatori; righe marcatori e assist della master salvate (`dlrank.py save 69b4` e `6ce0`); dump, salvataggio; (4) slave: `slsync.py loop-slave` (con `--keep-b` se c'è un salto), `reswrite.py ext 0x12`, righe marcatori e assist della master, salvataggio, ricaricamento, confronto, schermate.

| Giro | Partita del club B (slave) | Fermate slave | Fermate master (Roma) | Trapianto | Byte nella slave | Differenza dopo |
|---|---|---|---|---|---|---|
| 1 | g1 22/08 Monza 1-0 Cagliari | 01/08, 04/08, 16/08, 21/08, 22/08, **23/08** | 01/08, 04/08, 16/08, 19/08 (CL), 21/08, 22/08 (Roma 1-1 Venezia), **26/08** | **23/08 → 26/08**, `--keep-b` | 216.455 | 20.920 |
| 2 | g2 29/08 Cagliari 2-2 Bologna | 26/08, 27/08, 29/08, **31/08** | 26/08 (CL, Roma fuori → Europa League), 27/08, 28/08, 29/08 (Como 4-0 Roma), **31/08** | 31/08 → 31/08 | 129.015 | 20.965 |
| 3 | g3 19/09 Napoli 0-0 Cagliari | 31/08, 19/09, **22/09** | 31/08, 09/09 (EL), 16/09 (EL), 19/09 (Roma 0-1 Atalanta), **22/09** | 22/09 → 22/09 | 179.553 | 21.359 |
| 4+5 | g4 23/09 Cagliari 0-0 Udinese, g5 26/09 Frosinone 1-0 Cagliari | 22/09, 23/09, 26/09, **03/10** (scontro, non giocato) | 22/09, 23/09, 26/09, 01/10 (EL), **03/10** | (scontro diretto, sotto) | | |
| scontro | — | — | 03/10 **Cagliari 2-0 Roma** → **15/10** | **03/10 → 15/10** | 259.638 | 21.685 |
| 6 | Coppa Italia 17/10 Venezia 4-0 Cagliari (fuori) | 15/10, 17/10, **24/10** | 15/10 (EL), 17/10 (Avellino 0-0 Roma), 22/10 (EL), **24/10** | 24/10 → 24/10 | 106.204 | 21.721 |

"Differenza dopo" = master contro slave ricaricata, tolto l'ordine: in ogni giro giornate 0 byte e schede partita 0 byte; il resto è parte utente, più i byte `+0x113` del caricamento (176, 96, poi 0), le 30 schede del Cagliari tenute dalla slave nel giro 1 (`--keep-b`) e 20 byte di un foglio squadra (`0x0C527A5`, elemento 39) riscritti dal gioco al caricamento nel giro 6 (noto dalla fase 7).

- **Ordine (visto in ogni giro)**: prima la slave, poi le partite del club B nella master prima che la master arrivi a quella data (da 1 a 23 giorni prima), la master recupera, i giocatori del club B solo alla stessa data, trapianto. **Nessuna partita del club B è stata rigiocata** dalla master (n. 385, 395, 404, 414, 423, 5480: risultato e giocatori della slave). Nella master classifica salvata = calcolata 20 su 20 e righe esterne = calcolate 20 su 20 dopo ogni giro: le righe del club B sono giuste.
- **La simulazione della slave sparisce senza tracce (visto)**: nel giro 3 la slave aveva simulato da sola la giornata 3; dopo il trapianto 7 partite di quella giornata hanno un altro risultato (quello della master) e il confronto con la master dà schede partita 0 byte, schede dei giocatori 0 byte, record dei club solo i segni dell'utente. Lo stesso negli altri giri. Le frecce (serie "classifica precedente" fuori dal blocco) restano quelle della slave.
- **A schermo**: `Database → Serie A → Classifica` della slave dopo il giro 3 = classifica calcolata dalle schede della master (Sassuolo 9, Fiorentina 7, Atalanta 7, Genoa 7 … Cagliari 2); nei menu dei due mondi stessi punti per ogni club. **I numeri di posizione dei club a pari punti sono diversi**: nella slave, dopo `reswrite.py ext`, la posizione per soli punti (tutti i club a 2 punti "14"), nella master quella del gioco (Parma 14, Lecce 14, Cagliari 16). Regola del gioco ancora sconosciuta.
- **Marcatori**: in Serie A le classifiche stanno nella regione esterna a **`+0x69B4` (gol) e `+0x6CE0` (assist)**, stesse posizioni nei due mondi. Dal giro 2 in poi le righe della master sono state scritte nella slave (`dlrank.py write`); `Classifica gol` della slave dopo il giro 3 = lista della master (Da Cunha 4, Ghion 3, Berardi 2 …). Nel giro 1 non scritte (righe della master non salvate prima di lasciarla).

**Problema nuovo (visto, giro 6): il vincitore di una partita di coppa scritta da fuori non passa al turno dopo.** Scritto Venezia 4-0 Cagliari (n. 5480) nella master con `clubb`, la master ha passato il 17/10 e la partita del turno dopo n. 5495 è rimasta **"AC Milan - (vuoto)"**; nella slave, che l'aveva giocata, il gioco aveva messo il Venezia (n. 5495 Carrarese - Venezia; la squadra di casa diversa perché la slave aveva un altro risultato di Milan - Carrarese). La master salta una partita già giocata e non fa per lei il passaggio del vincitore. `slsync.py cupfix` copia la posizione della slave dove la master ha il lato vuoto: matrice `+0x04` e scheda `+0x18` del n. 5495 = Venezia (8 byte); dopo, il record è uguale a quello della slave salvo la squadra di casa. Non controllati: altri campi del passaggio (riga di coppa `+0x300` dei club, collegamenti) e cosa avrebbe fatto il gioco con il lato vuoto. La master della coppia B della fase 7 (Mantova 4-2 Benevento scritto da fuori) ha probabilmente lo stesso buco (dedotto, non controllato).

Giudizio: **funziona**, con `cupfix` per le coppe. Sei giri, nessun blocco.

### Scontro diretto Roma - Cagliari (giornata 6, 03/10, n. 430)

Calendario naturale (la giornata 6 è vicina): nessun calendario scritto, nessuna seconda coppia.
1. La slave ha giocato le giornate 4 e 5 e si è fermata il **03/10 prima della partita** (il programma di avanzamento si ferma sulla riga delle schede quando la data arriva al 03/10, senza aprire il sottomenu della partita). Salvata negli slot 7 e 9.
2. Master: partite 4 e 5 del Cagliari al 22/09 (`clubb --no-players`), poi 23/09, 26/09, 01/10, 03/10; giocatori del Cagliari al 03/10.
3. Master: la Roma con `Salta l'incontro`, il Cagliari con l'IA della master: **Cagliari 2-0 Roma**, partita giocata una volta sola; l'avanzamento è andato fino al **15/10** (Europa League). Prossima partita del Cagliari: Coppa Italia 17/10, quindi nessuna partita del club B nel salto.
4. Slave (03/10, prima dello scontro): `loop-slave` dal dump della master al 15/10 (senza `--keep-b`: le schede del Cagliari della master contengono già quelle della slave al 03/10 più lo scontro; senza `--timestate`), righe esterne e marcatori. 14.998 intervalli, 259.638 byte (96.281 diversi); salvata e ricaricata = scritto salvo il puntatore; differenza con la master 21.685 byte, solo parte utente.

Controlli nella slave (visti):
- **Non chiede di giocare lo scontro**: data 15/10, riga normale; l'avanzamento successivo è andato al 17/10 (Coppa Italia, giocata), poi al 24/10.
- Striscia: **03/10 Cagliari 2-0 Roma**, poi 17/10 Venezia - Cagliari in Coppa Italia (stadio "Allianz Stadium": stadio sbagliato anche qui, come lo "Stadio Olimpico" della fase 7), 24/10, 28/10. Classifica: Cagliari 6, Roma 5 = master. `Programma`: "3 ottobre, Serie A TIM Giornata 6, Cagliari Calcio 2-0 AS Roma".
- **Presenze contate una volta**: per gli 11 giocatori del Cagliari nella scheda n. 430 il contatore delle presenze (`+0x10C` >> 6, parte bassa) cresce di 1 dalla slave al 03/10 alla master dopo la partita, ed è lo stesso nella slave dopo il salto (Sherri 176908 → 176909 → 176909).

**Cosa perde il club B nel salto (visto).** Controllo: lo slot 9 (la stessa slave al 03/10) ha giocato lo scontro da sola (Cagliari 2-4 Roma, simulazione sua) ed è arrivato alla fermata dopo, il **17/10**; la slave col salto è andata 15/10 → 17/10. Al 17/10: **3.078 byte diversi nella parte utente** (`0x16Cxxxx` 2.256, `0x16Bxxxx` 257, `0x167xxxx` 164, lista trasferimenti 117, messaggi 76, `0x17Bxxxx` 65, `0x16Exxxx` 35, `0x183xxxx` 32, formazione 31, contratti 11, altro); per confronto il controllo ha cambiato 3.158 byte della parte utente dal 03/10 al 17/10, la slave col salto 1.842 (quasi tutti nei 2 giorni vissuti dopo). Nessuna trattativa aperta, quindi nulla di sospeso da perdere; lista trasferimenti e messaggi sono le notizie dei 12 giorni che la slave col salto non ha avuto (dedotto).

**Stato del tempo (gli intervalli della fase 4): qui non servono (visto).** Alla stessa data master e slave hanno **gli stessi byte** in tutti e 9 gli intervalli di `TIMESTATE` (controllato al 03/10): sono stato del mondo. Dopo il salto quelli della master sono diversi (`0x1674DA4` mese, `0x178948A` seconda data, `0x17894C2`, `0x1789518`). Non copiati, la slave è andata avanti normalmente (15/10 → 17/10 con la partita di coppa → 24/10). Il blocco della fase 4 veniva da un salto partito dall'ultimo giorno di mercato (modo a ore); questo salto (ottobre) e quello del giro 1 (agosto, mercato aperto) non ne hanno avuto bisogno (dedotto da 2 casi). Copiarli resta la regola più sicura, perché alla stessa data sono uguali nei due mondi.

Giudizio: **funziona**. Lo scontro si gioca una volta, nella master; la slave ferma prima della partita riceve la master dopo la partita (salto di 12 giorni); niente richiesta di giocarla, risultato della master in striscia, classifica e `Programma`, presenze contate una volta, avanzamento normale fino alla partita successiva.

### Salto di data causato dalle fermate della master (giro 1)

- Dopo la giornata 1 (22/08) la slave si è fermata il **23/08** (fermata solo della slave, nessun evento visto; la slave della prova (W) non si è fermata il 23/08 e si è fermata il 14/08 invece del 16/08: fermate casuali, dedotto). La master non aveva fermate il 23/08: 22/08 → **26/08** (ritorno del preliminare di Champions League della Roma). Prossima partita del Cagliari 29/08: nessuna partita del club B nel salto.
- Trapianto con salto 23/08 → 26/08 (**3 giorni**) con `--keep-b`: le schede e la rosa del Cagliari restano quelle della slave, perché le copie della master non avevano ancora gli effetti della giornata 1 (i giocatori vanno nella master solo alla stessa data; 160 byte diversi). Senza `--timestate`. Poi il giro 2 e gli altri, nessun blocco.
- **Cosa ha perso** (controllo: la stessa slave al 23/08 fatta avanzare normalmente fino alla sua fermata dopo, il **27/08**; la slave col salto 26/08 → 27/08): **1.809 byte diversi nella parte utente** (`0x16Cxxxx` 1.580, `0x16Bxxxx` 172, `0x16Exxxx` 34, `0x182xxxx` 14, lista trasferimenti 4, `0x178xxxx` 1); il controllo ha cambiato 2.326 byte della parte utente dal 23/08 al 27/08. Schede del Cagliari: 65 byte (`+0x116` condizione di 11 giocatori, `+0x121`-`+0x124` e pochi altri): le schede tenute dalla slave non hanno i 3 giorni di recupero del mondo della master, e `--keep-b` non può darglieli.
- Calendario per giorni e agenda: nessun cambiamento. `reswrite.py ext` non ha trovato nulla da scrivere (il menu dopo il ricaricamento mostrava la classifica della master; perché le righe coincidessero già non è spiegato).

Giudizio: **fatto**. Salto naturale di 3 giorni dovuto alle fermate della master, nessuna partita del club B dentro, il ciclo è andato avanti per altri cinque giri.

### Coppa Italia in date diverse dello stesso turno

Non fatto: Roma e Cagliari hanno giocato lo stesso turno ("Turno 2") **nello stesso giorno**, il 17/10 (Avellino 0-0 Roma, Venezia 4-0 Cagliari), e sono uscite tutte e due (la Roma ai rigori, dedotto: nel turno dopo c'è l'Avellino).

### Ricetta: nascita nella stessa lega

1. Caricare il file della master, salvare (cambiamento del primo caricamento), dump; lo stesso per la slave.
2. Slave: `slsync.py birth-slave`: blocco della master, lega comune con la partita del club B per prima (si scambiano le coppie di squadre nella matrice e i corpi delle schede da `+0x07`; numeri e slot restano al loro posto); tenuti dalla slave coda, formazione, puntatore, segni dell'utente, **lista d'ordine della lega**, schede e rosa del club B; calendario per giorni ricostruito; agenda controllata. Salvare, ricaricare, confrontare.
3. Master: `slsync.py birth-master`: schede e rosa del club B. Salvare, ricaricare.
4. `slsync.py cmp`: dopo il riordino giornate 0 e schede partita 0; il resto solo parte utente.
5. Nel ciclo ogni copia di dati della lega tra i due mondi passa per `reorder`; la partita del club B si riconosce da (giornata, casa, ospite) e ha un numero diverso nei due mondi salvo negli scontri diretti.

### Ricetta: scontro diretto

1. La slave si ferma alla data dello scontro prima della partita (non premere `Salta l'incontro`); salvare.
2. Master: partite precedenti del club B, recupero fino alla data dello scontro, giocatori del club B a quella data.
3. Master: lo scontro si gioca una volta (il club B con l'IA della master); l'avanzamento si ferma alla fermata successiva della master. La partita dopo del club B deve venire in quella data o dopo (altrimenti prima la slave).
4. Slave: `loop-slave` con salto di data (schede del club B dalla master, che contengono lo scontro), righe esterne, marcatori; salvare, ricaricare, controllare.

### Imprevisti

- Nessun blocco, nessun crash, mai trovato il gioco dentro una partita.
- Un caricamento fermato da `reload.ps1` perché l'elenco mostrava "31/8/2026 12:00" (ora dell'ultimo giorno di mercato) invece del testo atteso: schermata letta, Invio dato a mano.
- Domande dei filmati con la prima risposta: "Come si sente alla prospettiva della prima partita?" (tutti e due i mondi), "…prima partita della fase a gironi?" e "Avete perso anche schierando sempre i giocatori migliori…" (master).
- La navigazione verso `Classifica gol` è finita una volta nella Serie BKT (Esc ha fatto due livelli); letto a schermo, nessun danno. Lo slot 12 è stato riempito copiando il file a gioco aperto (elencato e caricato normalmente).

### Stato finale

- Slot 1, 2, 4, 5, 10, 11, 13-16, 19: non toccati (sha256 uguali a `save_inizio_stage9\`). Slot 3, 17, 18, 20: non usati.
- Slot 6 (`ML00000005`): master Roma 24/10/2026 dopo il giro 6 (vincitore di coppa sistemato). Slot 7 (`ML00000006`): slave Cagliari 24/10/2026 sincronizzata. Slot 8 (`ML00000007`): copia dello slot 1, non usata. Slot 9 (`ML00000008`): slave al 03/10 prima dello scontro. Slot 12 (`ML0000000B`): prova (W) nata al 01/08. Elenco: `save_fine_stage9.txt`.
- Gioco chiuso con `WM_CLOSE` dal menu principale; `sealog.py` e `awake.py` fermati.

### Domande aperte

- Voce di tipo 1 dell'agenda della slave al 22/08 (partita in casa che nel calendario comune è fuori): nessun effetto visto.
- Stadio della partita di coppa nella striscia della slave ("Allianz Stadium" per Venezia - Cagliari).
- Regola del gioco per le posizioni a pari punti.
- Passaggio del vincitore in coppa: altri campi (righe di coppa dei club, collegamenti); se la master della coppia B della fase 7 ha lo stesso buco.
- La fermata del 23/08 solo nella slave (caso o qualcosa della slave).
- Coppa nelle date diverse dello stesso turno; trattative aperte attraverso un salto.
- La numerazione (W) provata per una sola giornata.

## Esplorazione sincronizzazione — analisi a tavolino dei dump (01/12/2026)

Analisi senza il gioco (30/11 pomeriggio, ramo `esplorazione-sync`, base `01e2adc`): nessun avvio, nessun tasto, nessuno strumento attaccato a un processo. Letti solo i dump già su disco e l'istantanea delle regioni della fase 5. Strumenti nuovi, tutti in sola lettura e solo su file:
- `tools\ofcommon.py`: funzioni comuni (dump, indice del registratore, schede, schede partita, voci giocatore);
- `tools\ofplayer.py`: `scan` (ogni coppia di dump consecutivi: byte cambiati della scheda giocatore per contesto), `report`, `deltas`, `timeline`, `cross` (due mondi alla stessa data, per gruppi di giocatori), `values`;
- `tools\ofcards.py`: `field`, `episodes`, `who` (un byte della scheda lungo la stagione, contro le partite del club);
- `tools\ofext.py`: `extract` (regione esterna da `stage5\rs_open.pkz`), `runs`;
- `tools\oftie.py`: ipotesi sull'ordine a pari punti contro tutte le classifiche ordinate dal gioco;
- `tools\ofstop.py`: `stops` (fermate vere dal registro del programma di avanzamento e dagli intervalli di `dates.txt`), `predict` (previsione della prossima fermata con il punteggio);
- `tools\ofrelease.py`: svincoli del 01/07 e rinnovi del 02/07.

Rapporto: `.superpowers\spike\2026-11-29-esplorazione-sync\offline-1-report.md` (fuori da git). Offset relativi alla base del blocco salvo dove detto. "Misurato" = contato nei dump; "dedotto" = lettura dei numeri, non vista a schermo.

### Campi della scheda giocatore: tempo, partite, affari, utente

Materiale: i 349 dump della fase 6a (master AS Roma dal 01/08/2026 all'08/09/2027, 348 coppie consecutive) e otto coppie master/slave alla stessa data delle fasi 7 e 9 (nate dallo stesso mondo), più le due coppie controllo/salto della fase 9. Ogni byte cambiato è contato in un contesto: affare (nella stessa coppia cambiano club, proprietario, fine prestito, contratto o ingaggio), partita giocata (il giocatore ha una voce in una partita diventata giocata), club in campo senza di lui, club utente, nessuno di questi.

| Zona | Classe (misurata) | Come cambia | Diversa tra i mondi (B / A / IA in campo / IA ferma) |
|---|---|---|---|
| `+0x00`-`+0xBF` (id, nome, il blocco che si credeva delle abilità) | mai | 0 cambi in 13 mesi, cambio di stagione compreso | 0 |
| `+0xC0`-`+0xFB` storico dei club | affari + passi annuali | trasferimenti, 01/01, 01/07, 02/07, 27/08; `+0xE8`-`+0xFB` mai | ≤ 0,5 % |
| `+0xFC`, `+0x108`, `+0x12C`, `+0x130`, `+0x138`, `+0x13C` | affari | solo con trasferimenti, prestiti, rinnovi, rientri (01/01, 01/07), scadenze (01/09) | 0 |
| `+0x100`-`+0x103` | date fisse | ≈1.000 giocatori alle convocazioni (16/03, 21/08): nazionale (dedotto) | 0 |
| `+0x10C`-`+0x10D` | partita + date fisse | presenze nei bit 6 e oltre (+64 per 209.693 presenze su 209.729); presenze in nazionale (≈3.280 giocatori a ogni finestra: 21/08, 22/09, 30/10, 16/03, 26/05, 23/06); bit bassi = segni | 17,5 % / 50,6 % / 42,4 % / 0,8 % |
| `+0x10E` | partita + mensile | +4/+8 a chi gioca, −4 a chi resta fuori; +4/+12 per ≈17.500 giocatori il primo del mese | 57,9 % / 76,2 % / 47,2 % / 0,9 % |
| `+0x10F` | partita + mensile + date | bit 0, bit 2, bit 5: sotto | 2,8 % / 1,9 % / 0,4 % / 0 |
| `+0x113` | bit che cambiano da soli | bit 6-7 di pochi giocatori quasi in ogni coppia e a ogni caricamento | 0,4-1,5 % ovunque |
| `+0x116` condizione | giornaliero, mondo dell'utente | IA: solo attorno alle convocazioni; club utente: −16…−34 a partita, +5/+6 al giorno fino a 100 | **19 % / 37 % / 0,1 % / 0** |
| `+0x117` | giornaliero a caso | ±1…±4 in 177 coppie su 343, 314.444 cambi | 55 % / 53 % / 53 % / 2,5 % |
| `+0x118` | solo utente | 12 cambi in 13 mesi, nessuno a giocatori IA fermi | 0 (1,7 % controllo/salto) |
| `+0x119` | date fisse | +1/+2 (a volte +12) per ≈3.200 giocatori due-tre giorni dopo le finestre delle nazionali | 0 |
| `+0x11A` | affari + decisioni IA | liste trasferimenti (+2) e prestiti (+4) dell'IA; 1 = in prestito | 3 % / 2 % / 0,6 % / 0,2 % |
| `+0x120` | quasi fisso | valori 0-22, pochi cambi | 0,3-0,5 % |
| `+0x121`-`+0x124` | IA: un evento all'anno; utente: giornaliero | IA: −1/+1/−1/−1 con `+0x125` +3, ≈130 giocatori al giorno, uguale nei due mondi; utente: per esempio Svilar `+0x123` −1 ogni giorno dal 01 al 12/01 | **25 % / 34 % / 0 / 0** |
| `+0x125` | partita + evento | +1 a partita per l'utente, +3 nell'evento IA | 12 % / 36 % / 8 % / 9 % |
| `+0x14F`-`+0x167` valori a 7 bit (abilità attuali, dedotto) | circa settimanale + annuale | ≈100 giocatori in 117 coppie, 17.746 il 02/07, 6.829 il 01/01; per il club utente 2,3-3,8 volte più spesso (allenamento, dedotto) | **1-3,6 % / 3-7 % / 0,1 % / 0,1 %** |
| `+0x168` | annuale | +1 per 26.474 giocatori su 26.475 il 01/01; il 02/07 1.043 giocatori tornano a 16 (Leno 36 → 16, stesso id e nome: rigenerati, dedotto) | 0 |
| `+0x110`-`+0x112`, `+0x114`-`+0x115`, `+0x11B`-`+0x11F`, `+0x126`-`+0x12B`, `+0x134`-`+0x137`, `+0x140`-`+0x14E`, `+0x169`-`+0x17B` | mai (salvo 6 cambi in tutto) | | 0 |

- **Decise dall'utente o vissute solo nel mondo dell'utente**: `+0x116`, `+0x118`, `+0x121`-`+0x124`, `+0x14F`-`+0x167` (diversi solo per i giocatori dei club utente). Numero di maglia, ruolo e formazione **non stanno nella scheda** (record del club `+0x29A`, formazione `0x0CB7D84`, fogli squadra).
- **Controllo contro salto** (fase 9): le schede del club B differiscono proprio in questi campi e in quelli delle partite.

**Regola proposta per le schede del club B in un trapianto con salto di data** (slave a Ds, master a Dm): base la scheda della **slave**; dalla slave proprietà e contratto (`+0xC0`-`+0xFB`, `+0xFC`, `+0x108`, `+0x11A`, `+0x12C`, `+0x130`, `+0x138`, `+0x13C`), campi delle partite (`+0x10C`-`+0x10F`, `+0x117`, `+0x125`: le partite del club B si giocano solo nella slave) e campi del mondo dell'utente (`+0x116`, `+0x118`, `+0x120`-`+0x124`, `+0x14F`-`+0x167`); `+0x113` indifferente. Dalla master solo gli eventi a data fissa caduti tra Ds e Dm, come differenza rispetto all'ultima sincronizzazione: finestra delle nazionali (`+0x100`-`+0x103`, conteggio di `+0x10C`, `+0x116`, `+0x119`), primo del mese (`+0x10E`, bit 0 di `+0x10F`), 31/12 e 30/06 (bit 2 di `+0x10F`), 01/01 (`+0x168`), 02/07 (`+0x14F`-`+0x168`). Rientri dai prestiti e scadenze nel salto: regola del gioco applicata alla scheda della slave. Prima versione più semplice: niente salti attraverso 31/12-01/01, 30/06-02/07 e 31/08-01/09; condizione `+0x116` avanzata di +5 per giorno saltato (dedotto).

### Cartellini, squalifiche, infortuni

- Ogni scheda partita ha esattamente 11 voci per parte (16.926 parti contate): niente panchina, cambi, cartellini. Chi gioca una partita gioca la successiva della stessa competizione nel 47,0 % dei casi (171.666 casi).
- **`+0x10F` bit 0 non è un cartellino** (misurato): messo da una presenza (7.395 volte) o il primo del mese (≈1.000 giocatori), tolto solo quando il club gioca senza di lui (4.535); con il bit messo in partita il giocatore gioca la successiva della stessa competizione nel 17 % dei casi; ce l'hanno 15.923 giocatori all'01/09/2027 e **tutti i titolari della Roma utente** per mesi mentre giocano. Dedotto: segno di "in squadra" usato dalla rotazione dell'IA.
- `+0x10F` bit 2: messo il 31/12 (1.066) e il 30/06 (794), tolto 182 giorni dopo: segno di fine contratto (sotto). Bit 5: messo il 02/07 per 40 giocatori, significato non noto.
- **Nessun campo con il comportamento di un contatore di gialli, di una squalifica di 1-3 partite o di un infortunio in giorni** per i giocatori IA. Condizione bassa solo attorno alle convocazioni (IA) o dopo le partite (club utente). Dedotto: le partite simulate non producono cartellini, squalifiche né infortuni. Coda dell'utente non cercata.
- Da vedere a schermo: `save_prove6\20270101_ML00000012` (Roma 01/01/2027), `Stato giocatore` per Dybala (`+0x116` = 49, bit 0 spento); una partita vera con un cartellino, dump prima e dopo.

### Classifica fuori dal blocco: come trovare la serie giusta

Unica istantanea completa della regione esterna: `stage5\rs_open.pkz` (master Roma, 31/08/2026), con il blocco `dumps5\P_open`. La regione da `0x3B0000` (riconoscibile: u32 `0x003AFFE0` a `+0x08`) è **un indice seguito da blocchi fissi** (misurato):
- da `+0x10` voci da `0xB4`: u32 id, u32 id, u32 **anno della stagione**, u32 **numeri di blocco** fino a `0xFFFFFFFF` (45 voci; l'id non è il codice di competizione: Premier League `0x09`, Serie A `0x0A`, Serie BKT `0x45`);
- blocco k a **`+0x4660 + k × 0x187C`**: `+0x000` u16 **codice di competizione** (`0x11`, `0x12`, `0x52`…) e u16 **anno**; `+0x014` 40 club da 16 byte (club utente per primo nella sua lega); **`+0x318` classifica corrente**; `+0x6DC` classifica precedente (frecce); **`+0xAD8` marcatori**, **`+0xE04` assist** (40 righe ciascuno);
- blocco 0 Premier League, 1 Serie A, 2 LaLiga … 10 Serie BKT, 15-18 Scozia, 19-23 Danimarca, 60-61 i gironi del torneo estivo. Tutti gli offset noti cadono qui (Serie A `+0x61F4`/`+0x65B8`/`+0x69B4`/`+0x6CE0`, Premier League `+0x4978`, Serie BKT `+0x13E50`/`+0x14610`/`+0x1493C`), e così i 34 indirizzi salvati nelle fasi 2-9 (cinque sessioni, base diversa ogni volta). La serie della stagione 2027-28 della fase 7 (`+0xC8778`) è il blocco 128.

**Regola** (dedotta; la parte del cambio di stagione non è vista): anno della stagione Y = anno della data se il mese è da luglio in poi, altrimenti anno − 1; il blocco giusto è quello con intestazione (codice di competizione, Y), il più alto se sono due. Vale anche per una lega che non è dell'utente e non richiede di confrontare i club. Spiega la fase 7: il cambio di stagione della slave ha creato un blocco nuovo (anno 2027) con i club della sua Serie A. Proposta da provare: riscrivere anche l'elenco dei club a `+0x014`, oltre alle righe.

Dump che servono: la sola regione da `0x3B0000` (3,8 MB) con il blocco, nella master al 30/06, 01/07, 02/07 e dopo la prima giornata 2027-28; in una slave dopo il suo cambio di stagione e dopo il trapianto (caso T1) e in una che lo ha saltato (caso T2); nei due mondi di una coppia alla stessa data.

### Ordine a pari punti

Fonti (misurato): 22 classifiche dell'istantanea della fase 5, 34 serie salvate prima delle scritture (fasi 2-9; alcune scritte prima da `reswrite.py`), 14 classifiche finali 2026-27 lette dall'ordine delle liste riscritte il 02/07 (`dumps6\0278` contro i risultati di `dumps6\0275`). Per ogni gruppo a pari punti: ipotesi non contraddetta / gruppi.

| Lega | `diff. reti, gol fatti` | scontri diretti (mini-classifica ripetuta sui sottogruppi), poi diff. reti, gol |
|---|---|---|
| Inghilterra (Premier, Championship), Francia, Olanda, Portogallo, Belgio, Scozia, Danimarca | **tutti** (per esempio Premier 7/7 + 4/4, posizione a pari merito 7/7) | spesso contraddetta (Premier 4/7, Eredivisie finale 0/2) |
| Spagna (LaLiga 5/5 + 1/1; LaLiga 2 finale 6/6 con la differenza reti degli scontri), Grecia (5/5, 3/3), Turchia (4/4, 3/3), Serie BKT finale (2/2) | LaLiga 3/5, LaLiga 2 3/6, Grecia finale 2/3, Turchia finale 1/3, Serie BKT finale 0/2 | **tutti** |
| Germania, Russia | 4/5 + 2/2 | 5/5 + 2/2 (debole) |
| Serie A e Serie BKT durante la stagione | 55/108, 10/35 | 50/108, 13/35 |

- Esempio (LaLiga, 31/08/2026): a 4 punti l'unico scontro tra i club è Siviglia-Espanyol 2-2, quindi quei due vengono prima degli altri sei, poi diff. reti; Deportivo e Betis, uguali in tutto, hanno la **stessa posizione** (6) nelle righe del gioco.
- Italia durante la stagione: posizione per soli punti (tutti i club a pari punti con lo stesso numero, 81 gruppi su 108 in Serie A) e ordine interno che non segue nessuna delle regole provate in circa metà dei gruppi (campione in parte scritto dagli strumenti: dato debole).
- Dedotto: il gioco usa la regola di ogni nazione. Per il prodotto: **non ordinare**, ma copiare nella slave il blocco della master byte per byte (righe, posizioni, classifica precedente, marcatori, assist); calcolare solo nella master tra l'arrivo di un risultato del club B e la giornata successiva, con la regola della nazione (Italia: posizioni per soli punti, come fa già `reswrite.py`).

### Prossima fermata di "avanti"

Fermate vere: registro del programma di avanzamento (`stage6\drive_log.txt`: 88 fermate) e intervalli di almeno 3 s in `dumps6\dates.txt`: **le due liste coincidono**. Previsione dal blocco fermo a una fermata = la data più vicina dopo oggi tra: partite non giocate del club utente in tutte le schede partita (anche oltre la n. 5759); voci di tipo `0x0E` dell'agenda; date fisse 30/06, 01/07, 27/08, 31/08, 31/12, 01/01. "Sicura" = la fermata vera viene prima della prevista; "non sicura" = viene dopo (la master andrebbe oltre).

| Corsa | Passaggi | Esatte | Sicure | Non sicure |
|---|---|---|---|---|
| fase 6a, master, 01/08/2026 → 08/09/2027 | 87 | 74 | 13 | **0** |
| fase 6b, slave da sola, 31/08/2026 → 23/05/2027 | 44 | 43 | 1 | **0** |

- Sicure (fase 6a): 04/08, 16/08, 18/08/2026; 13/06, 23/06, 26/06, 28/06/2027 (le voci di giugno dell'agenda non sono ancora scritte all'inizio di giugno: quella del 23/06 c'è al 26/06, non al 13/06); 05/07, 19/07, 26/07, 04/08, 21/08, 30/08/2027 (fermate del mercato estivo, diverse tra i mondi). Fase 6b: 22/09/2026.
- **Il calendario per giorni `0x1642A40` non va usato** come fonte: i suoi segnaposto di coppa (partita `0xFFFF`, turni di Coppa Italia senza la Roma) danno 3 previsioni non sicure (al 10/09/2026 prevista 12/09, vera 16/09; al 21/03 prevista 28/03, vera 11/04; al 09/05 prevista 16/05, vera 23/05).
- L'agenda è scritta mese per mese durante il mese (agosto già alla creazione) e nella seconda stagione il blocco di agosto resta quello del 2026: aggiunge fermate, non ne toglie.

### Svincoli del 01/07 e rinnovi del 02/07

- **I 295 svincolati del 01/07 sono esattamente i giocatori con un club che hanno il bit 2 di `+0x10F` dal 31/12** (295 su 295; gli altri 771 segnati il 31/12 erano già svincolati). Tutti con data di arrivo `+0x138` = 01/07/2026, nessuno in prestito, scadenza in `+0x108` dal 2027 al 2031 (31/08). Altri 9.058 giocatori con la stessa data di arrivo non sono segnati né svincolati: cosa li sceglie non sta nella scheda (dedotto: un contratto di un anno nascosto). Nessuno della Roma utente. In tutte le 17 leghe.
- Lo svincolo scrive: `+0xFC` = `0xFFFFFFFF`, `+0x130` = vecchio club, `+0x108` = `0x0000FFFF`, `+0x10C |= 0x04`, `+0x10E` +4, bit 2 di `+0x10F` tolto, voce corrente dello storico chiusa (`+0xCC`-`+0xD3`), `+0x119` = 0 (103), `+0x11A` = 0 (46).
- Il 02/07: **207 rifirmati dallo stesso club** (nuovo contratto 2028-2030, **ingaggio sempre più basso**, per esempio 6.081 → 1.181; arrivo 01/07/2027; `+0x10C` riscritto), 88 no (82 ancora svincolati il 02/08, 6 in altri club).
- Il 30/06/2027 il bit 2 è stato messo a 794 giocatori con contratto in scadenza il **31/01** (dedotto: lo stesso meccanismo sei mesi prima, per i contratti di gennaio).
- Per il prodotto: club che diventa nessuno il 01/07 con il bit 2 dal 31/12 e di nuovo lo stesso club il 02/07 = **formalità** (70 %), da non trattare come trasferimento; svincolato vero = senza club dal 02/07 in poi, o per scadenza al 31/08 → 01/09.

### Domande aperte

- Regione esterna al cambio di stagione della master e della slave (dump elencati sopra); effetto di riscrivere l'elenco dei club a `+0x014` del blocco.
- Dove stanno cartellini e infortuni del club utente, se esistono (partita vera con un cartellino a schermo, dump prima e dopo; coda dell'utente).
- Regola a pari punti in Germania, Russia e in Italia durante la stagione; classifiche marcatori a pari gol (non analizzate).
- Significato di `+0x100`-`+0x103`, `+0x119`, `+0x121`-`+0x124`, `+0x14F`-`+0x167`, `+0x168` (rigenerati?) e del bit 5 di `+0x10F`.
- Cosa sceglie i 295 svincolati tra i 9.353 giocatori arrivati il 01/07/2026.

## Esplorazione sincronizzazione — sessione A interrotta: sessione di Windows scollegata (30/11/2026)

Stadio 10 dello spike (rapporto `.superpowers\spike\2026-11-29-esplorazione-sync\stage-10-report.md`). Nessuna prova sul gioco: la sessione di Windows dell'utente era **scollegata** e il gioco non è partito. Tutti gli slot sono rimasti identici (sha256).

### Cosa si è visto

- `query user`: sessione 1 dell'utente nello stato **`Disc`** (scollegata), con `LogonUI.exe` attivo dalle 17:59.
- `FL 2027 start.exe` ha avviato `FL_2027.exe`, ma la sola finestra del gioco era una finestra standard (`#32770`) con il testo **"Accesso in remoto non disponibile"** e un pulsante `OK`, senza la finestra della VRAM. Lo stesso messaggio si vede in una sessione RDP (sezione "Ambiente").
- Con `OK` premuto da `helpers\dlg.py` (`BM_CLICK`) il gioco si è chiuso da solo, senza crash.
- Nella sessione scollegata non si può né vedere né guidare il gioco. La copia dello schermo (`CopyFromScreen`) fallisce con "Handle non valido" e `OpenInputDesktop` fallisce con l'errore 5. I comandi che toccano finestre o schermo (`EnumWindows` con `GetWindowText`, `CopyFromScreen`) hanno impiegato 60-120 s a tornare; `Get-Process` e il lavoro sui file erano normali.
- Prima della prima schermata del gioco il campo di controllo di c1 (base + `0x36F95F0`) vale 0 e `menustate` dà tutto sconosciuto, come previsto dalla ricetta ("Segnale del menu").

### Regola per le prove sul gioco vero

Prima delle copie di sicurezza e dell'avvio del gioco:
1. Controllare che la sessione dell'utente sia attiva: `query user` deve dire `Attivo` / `Active`, non `Disc`.
2. Fare una schermata di prova con `helpers\shot.ps1` e controllare che mostri il desktop.

Se uno dei due controlli fallisce, la prova non si può fare. Solo l'utente può ricollegare la sessione: allo schermo fisico o con AnyDesk, non con RDP.

### Strumento nuovo

`tools\pmmenu.py` (sola lettura) usa il lettore del prodotto `dualml.menustate.MenuReader` su `dualml.process.GameProcess`, senza modificarli. Comandi:
- `state`: letture con c1, c2, selettori tenuti e data del gioco;
- `log OUT`: una riga a ogni cambio, più un battito ogni 10 s, con l'ora al millesimo, da confrontare con le schermate a orario noto;
- `sample OUT`: campione nel formato di `tests\data\menu\README.md`.

Serve all'elemento 1 della sessione A (segnale del menu lungo la stagione), che resta da fare.

## Esplorazione sincronizzazione — sessione A: segnale del menu, partite giocate, coppe, trattative, Europa League (30/11-01/12/2026)

Stadio 10 dello spike, seconda prova (30/11 21:34 → 01/12 00:05), rapporto `.superpowers\spike\2026-11-29-esplorazione-sync\stage-10-report.md`. Controllo preliminare superato (sessione `Attivo`, schermata di prova con il desktop). Un avvio con `FL 2027 start.exe` e clic vero su `Ignora`, chiusura con `WM_CLOSE` dal menu principale; nessun blocco, nessun crash. Slot protetti identici alla fine (sha256). Strumenti nuovi: `tools\pmcup.py`, `tools\pmdeal.py`, `tools\pmext.py`; `tools\pmmenu.py` corretto (data letta anche quando due regioni superano il controllo della testa: `GameProcess.find_block()` dà `None` in quel caso).

### Segnale del menu lungo la stagione

(130, 57) più un solo selettore sulla riga delle schede in tutte le date provate: giorno zero (master e slave), precampionato, mercato aperto, ultimo giorno di mercato a ogni ora (15-23, `Salta 1 ora`), autunno, gennaio (master e slave), fine stagione, 30/06 (solo `Stagione successiva`), cambio di stagione, 01/07, luglio (slave). Mai "pronto" su altre schermate. Valori nuovi: schermata dell'ora del mercato 68/18, scene animate (offerta, consiglio, presentazione di un acquisto) 39/17, finestra "Avanzerai alla prossima giornata… il periodo di trasferimento terminerà" sopra il sottomenu 161/69, schermate del cambio di stagione 58/20 e 59/51, partita vera 94/32 e 90/31 (replay 105/33), intervallo 141/38 e 161/49, `Schema di gioco` in partita 271/380. Nell'elenco `Carica` l'indice del selettore è la **riga visibile** (0-2), non lo slot. Nell'ultimo giorno di mercato `Avanti` chiude subito il mercato (finestra "periodo di trasferimento terminerà" → `Sì`) e salta alla fermata successiva; per le fermate orarie serve `Salta 1 ora`.

### Partita giocata davvero

Sottomenu del giorno di partita: `Prossima partita`, `Procedi alla partita in Modalità allenatore`, `Impostazioni partecipanti`, `Salta l'incontro`. La modalità allenatore fa giocare la partita intera al motore (circa 20 minuti reali con intervallo e replay); all'intervallo `Schema di gioco → Schieramento/Modifica posizione` permette le sostituzioni (Invio sul titolare, destra fino alla panchina, Invio). Esc durante il gioco non apre nulla. Dopo la partita: statistiche, momenti salienti (`Avanti` uno per uno), pagelle, risultati del turno, tabellone; poi l'avanzamento prosegue da solo fino alla fermata successiva, come con `Salta l'incontro`. Il record partita viene scritto solo dopo queste schermate.

Record di una partita giocata: panchina e sostituti salvati (14 e 12 voci), minuti veri nei bit 0-6 di `+0x0C` (45/45 per un cambio all'intervallo, 0 per chi resta in panchina). Il cartellino non sta nella voce (`+0x0A`/`+0x0B` restano 0) ma nel record del giocatore: `+0xC0`-`+0xFB` sono 15 coppie (u16 competizione, u16 valore) e il valore della Coppa Italia (`0x18`) è salito di 1 (dedotto: contatori disciplinari per competizione).

### Supplementari e rigori

Per lato tre byte: home `+0x1C..+0x1E`, away `+0x1F..+0x21` = gol nei tempi regolamentari, gol nei supplementari, rigori segnati. A schermo il punteggio è regolamentari + supplementari, con "TS" sopra e "Rig 7 6" sotto. Flag `0x60` invariato. I gol delle voci giocatore includono i supplementari. Chi passa = più gol, poi più rigori (8 casi su 8 uguali al posizionamento del gioco).

Il gioco mette il vincitore nel turno successivo alla prima data scritta dopo il giorno del turno (17/10 → 20/10 nella master con le fermate di Europa League), mai per una partita già giocata (scritta da fuori). Posizionamento scritto dallo strumento: resta dopo salvataggio, ricaricamento e avanzamenti successivi. La simulazione **non è deterministica**: lo stesso file ha dato risultati diversi (Venezia 4-0 Cagliari nella fase 9, 0-1 ora).

### Trattative in corso a un passaggio

Offerta a un club IA, rinnovo e offerta ricevuta non stanno nel blocco (rinnovo: 0 byte; offerta: 1 byte in coda a `0x1795D3D`). Restano tutte e tre dopo salvataggio, caricamento dell'altro mondo, ricaricamento e trapianto, sia alla stessa data sia con un salto di 11 giorni, e il gioco le porta avanti normalmente ("I termini … sono stati finalizzati").

### Acquisto del club B da un club IA

Accettato un acquisto in un giorno normale, il blocco cambia solo budget, conti ed eventi; giocatore, liste e foglio squadra cambiano al cambio di giorno successivo. Nella master, dopo la copia dei giocatori del club B, il giocatore resta anche nella lista del club venditore: `pmdeal.py aiside` lo toglie (lista chiusa, numero di maglia tolto, conteggio − 1, foglio squadra rimappato); lista, maglie e conteggio diventano uguali a quelli della slave. Vista per la prima volta anche una cessione dell'IA della master di un giocatore del club B (Morucci all'Espanyol): prima cambia la scheda, le liste dopo.

### Europa League, fase campionato

Solo 24 dei 36 club hanno uno slot `0x405` (un club ha al massimo 3 slot: la Roma ha campionato, coppa nazionale e il preliminare di Champions perso). La classifica a schermo (`Database → Info Competizione → Competizioni int. (Club) → UEFA Europa League → Fase a gironi`) è il blocco fuori dal blocco k 64 (codice `0x405`). Il gioco lo ricostruisce a ogni giornata dalle statistiche per club (lo slot `0x405` dove c'è; per i club senza slot non trovato dove), quindi le partite scritte da fuori non contano: dopo la giornata successiva Roma, AZ e Stella Rossa avevano esattamente le partite scritte in meno. In un mondo nato da trapianto il blocco aveva righe a zero e un elenco di club sbagliato; un blocco intero scritto dall'altro mondo si vede subito e resta dopo salvataggio e ricaricamento.

### Strumenti nuovi

- `tools\pmcup.py`: `show` (decodifica supplementari e rigori), `copy` (risultato di partite qualsiasi da un altro mondo), `place` (vincitore nel turno successivo, come `slsync.py cupfix`).
- `tools\pmdeal.py`: `restore` (blocco intero da un dump, tranne il puntatore), `aiside` (club IA controparte di un affare del club B).
- `tools\pmext.py`: `blocks`, `show CODE`, `calc SRC CODE` (sola lettura), `write` (un blocco della zona fuori dal blocco, solo carriere di prova).

## Sync exploration — session B: growth travels with the player (01/12/2026)

Spike stage 11 (01/12 19:07 → 21:05), report `.superpowers\spike\2026-11-29-esplorazione-sync\stage-11-report.md`. Pre-flight passed (session `Attivo`, desktop screenshot). One start with `FL 2027 start.exe` and a real click on `Ignora`, closed with `WM_CLOSE` from the main menu; no hang, no crash. Protected slots identical at the end (sha256). Written in English as the stage reports.

### Where the player page's values are

- The 25 values of `Rosa squadra` → player panel `Abilità` (pages 2/9 and 3/9) are stored exactly, with no modifier, **in the 0x17C block before the player's own record**: bits 24-30 of u32 `P(s−1)+0x14C`, then the 7-bit fields of u32 `P(s−1)+0x150`…`+0x164` (layout of offline-2). 150 of 150 values on 6 players. The current age ("Età") is `P(s−1)+0x168`. So the bytes `P(s)+0x14F…+0x17B` belong to player s+1; player s owns `P(s)−0x2D … P(s)+0x14E`.
- Index → screen name: 0 Comportamento offensivo, 1 Comportamento difensivo, 2 Comportamento PT, 3 Dribbling, 4 Controllo palla, 5 Possesso stretto, 6 Finalizzazione, 7 Passaggio rasoterra, 8 Passaggio alto, 9 Colpo di testa, 10 Recupero palla, 11 Aggressività, 12 Calci piazzati, 13 Tiro a giro, 14-17 Presa / Respinta / Riflessi / Estensione PT, 18 Velocità, 19 Contatto fisico, 20 Controllo corpo, 21 Potenza di tiro, 22 Accelerazione, 23 Elevazione, 24 Resistenza.
- The overall shown is computed by the game (a template's cached overall `0x16BF720 +0x164` = 75 was not shown: 77, 69, 77).

### What the user rows show

- `0x16E8E58`: the history graph (page 8/9), entry i = overall at age 10 + i/2, the window is age ± 3.
- `0x16BF720 +0x08…+0x15`: the 14 tactical style values of pages 5/9 and 6/9 (`0x32` = 50, `0x14` = 20, `0x43` = 67).
- Position mastery (page 9/9) and the training style of `Gestione squadra → Allenamento` also follow the row (a template shows the template's).
- `0x16BF720 +0x30…+0x69`: 29 counters = the training progress of each ability. Wrap 9999→0 = +1, 0→99xx = −1 (99 of 99 wraps, no ability change without a wrap). They move a little every day and by 400-2,100 on each match the player plays: a player who does not play does not grow.
- Row bound of `0x16BF720` and `0x16E8E58`: 82 (free keys through row 81).

### Club-B return and deals

- `lpsync clubb` (copy unit `P(s)…P(s)+0x17B`) carries the next player's values and leaves the B player's own in the master: seen on screen (club B's growth missing, the next Roma player rolled back). The next transplant would wipe B's growth in the slave. `tools\pggrow.py bfix` fixes it after `clubb`.
- A deal between the two clubs with the player's own user rows (`tools\pggrow.py rows`, after `dlwrite.py slave`) gives the same screens in the club he joins as in the club he left; with a template the history graph, tactics, positions and training style are the template's.
- Newcomers are appended to the bench: to grow they must be put in the line-up (here two bytes of the user formation `0x0CB7D84`).

### Driving

- Squad screen keys: R1 = `e`, L1 = `q` (panel pages, wrapping). `Database → Informazioni squadra`: league list in country order (Serie BKT = 7 × down from the first entry in this save), clubs alphabetical by main name.
- Deadline day: `Salta 1 ora` shows the hour screen (68/18) and goes back to the row by itself; an incoming offer came as a cut-scene "Ultimo giorno finestra mercato Capitolo 2" (26/17, 39/17) at the third hour; `Trattative → La mia squadra → player → Accetta termini` → "sarà svincolato … Questa procedura durerà 2 ora/e. Continuare?" → `Sì` → "Hai ceduto …": in the summer window the player is at the buying club at once.
- `Gestione squadra → Allenamento` and `Allenamento abilità` show a one-time tutorial (`Conferma`).

### New tool

`tools\pggrow.py`: `show` (the 25 values in screen order and the user rows of chosen players), `screen`, `diff` (who grew between two dumps), `wraps` (ability changes against counter wraps and appearances), `rows` (a moved player's own user rows from the world he left; test careers only), `bfix` (corrected club-B unit after `lpsync clubb`; test careers only).

### To an AI club; career statistics

- The game's own sale (deadline day, `Accetta termini`) moved Arena to US Cremonese at once: user rows wiped, the 25 values kept. 4 months unchanged, then on 01/01 +15 (15 values +1), a step added to his current values that fits the AI players of his age (17: mean +13, range +5…+21); not a reset towards day zero.
- `Prestazioni club → Risultati giocatori` and `Database → club → Statistiche giocatori` show the current season only (total + one page per competition). The user club's total is the season block of `0x1675168` (appearances `+0x0A`, goals `+0x0C`, assists `+0x0E`, rating = `+0x12` / `+0x10`); its previous-season (`+0x14`) and total-at-club (`+0x20`) blocks are not shown on any screen found. No career statistics across clubs found.

## Sync exploration — session B, second run: product return unit, season-change snapshots, AI sale of a club-B player (01-02/12/2026)

Spike stage 12 (01/12 22:07 → 02/12 ~01:30), report `.superpowers\spike\2026-11-29-esplorazione-sync\stage-12-report.md`. Pre-flight passed (session `Attivo`, desktop screenshot deleted at once). Five game starts with `FL 2027 start.exe` and a real click on `Ignora` (the first one, then four restarts after four crashes, below); closed with `WM_CLOSE` from the main menu. Protected slots identical at the end (sha256).

### Club-B return with the product unit

- `dualml.sync.overlay.keep_club_players` of branch `sync-integrazione` (unit `clubs.player_ranges`: `P(s−1)+0x14F…+0x17B` and `P(s)…P(s)+0x14E`), fed with a slave and a master dump at the same date and written by the spike writer, gave the master **exactly** the block of `lpsync clubb` + `pggrow bfix` (0 differing bytes, four times). On screen the B players showed the slave's values and the Roma player after a B player (Mora, slot 1192) kept his own grown values. Transplant afterwards: 0 differing bytes in the player-record area between the worlds.

### An empty cup side crashes the game

- A tie whose next-round record has an empty side (`FFFFFFFF` in the array and in detail `+0x14`/`+0x18`) on its own match day makes the game crash while it processes that day (APPCRASH `c0000005`, `FL_2027.exe+0x1333485`). Pair B: Coppa Italia #5497 (10/01/2027) `(empty) - Bologna`, empty since club B's **lost** tie of 17/10 (#5483 Atalanta 5-2 Benevento) was written into the master from outside without the placement; the transplants carried the hole into the slave. 4 crashes out of 4 (slave after a transplant, the same file reloaded, with the day calendar repaired, and the slave's own untransplanted state); writing Atalanta into the empty side (`tools\pxcup.py fill`) removed it. The placement of B's cup ties (`slsync.py cupfix`) is therefore needed for lost ties too, and before the round's day, in both worlds.
- `pxcup.py holes` lists unplayed records with one empty side; future knock-out rounds (European play-offs, South-American cups) also have one side empty until their draw, normally.

### The per-day calendar is per season

- After 01/01 the user club's calendar `0x1642A40` keeps the entries of the first half of the season (August-December of the year before) at their day-of-year index. The rule "matches dated in the season 01/07 Y … 30/06 Y+1, index = day of year of the match's own date" reproduces the game's calendar exactly (0 differences at 26/12 and 03/01; the master differs only in `+0x08` = 0/1 for the two legs of a two-legged tie, 2 otherwise). The years-Y/Y+1 rule of `tmtransplant.py` and of `dualml.sync.overlay.rebuild_daycal` wiped 18 entries (22/08 … 30/12) at a transplant on 03/01; no effect was seen in the five months played afterwards (`tools\pxcal.py`).

### Outside region at the season change

- Block header `+0x00`…`+0x13`: u16 code, u16 season year, u32 code (or `0xFFFF`), **u32 kind** (1 = table: leagues, league phases, groups; 3 = knock-out; 2, 4, 5, 6, 0 other), u32 1 (0 for `0x0403`…), **date4 of the last rebuild** (`FF FF 00 00` = never).
- Directory `+0x10`: 100 entries of `0xB4`, each a directory id and **two season slots** (`0x58`: id, season year, up to 20 block indices).
- `Stagione successiva` (30/06 → 01/07), master and slave alike: the old season's blocks stay (rows, scorers, assists unchanged; date stamp 01/07); one new block per competition is appended (k 126-185 here; Serie A 2027 = k 128, Serie BKT = k 129) with the new members and empty rows (rank `FFFFFFFF`); the directory's second season slot gets the new block. The first matchday fills the new blocks; the new European league phases appear at the draw day (27/08). From 01/07 the screen shows the new season (all 0) and `Classifica gol` / `assist` are greyed until the first matchday.
- In pair B the master and the slave had **the same header at every position** (127 at 30/06, 187 at 01/07 after each world's own change) and an identical directory; the contents differ (each world's own tables).
- `standings._valid` (u32 `+0x08` == 1) is the block **kind**: it rejects displayed tables of other kinds (Danish/Scottish 12-row tables kind 6, `0x33`/`0x77` kind 5, `0x09` kind 2, the new CL league phase kind 0).

### The master's AI sells a club-B player

- At the 17/01 stop the master's AI sold Giugliano (Benevento) to Heart of Midlothian: record and both squad lists changed together, in one batch with other AI moves, a few seconds **after** the date change (the logger's still dump 4 s after the date had none of it). `dlwrite.py undo` (departure branch, first run) put him back in Benevento's list and out of Hearts', at the same date as the slave; Hearts played three matches without him and did not buy him again.

### Driving

- Window shots: `GetWindowRect` includes the invisible border that shows the window behind; the stage-12 scripts keep that geometry (OCR coordinates unchanged) and paint black what lies outside `DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)`.
- After a game start the main-menu cursor is on the first entry: press "down" to `Campionato Master` before loading (`rl.ps1 -FromMain` did not, and entered the friendly's controller screen).
- `Database → Info Competizione`: the cursors of the country list, the competition list and the competition popup are remembered; from 01/07 `Partita di precampionato` disappears from the country list. Reliable path: "up" × 15 (no wrap), country by OCR, popup index checked with the selector (flag 2) of `pmmenu.py`; greyed entries are skipped by the cursor. Esc from a table screen goes back to the competition list.
- Board cut-scenes (01/01, 01/07) last over 30 s; a submenu holding only `Avanti` with the cursor on it was not recognised by `drive.ps1` twice (June): Enter by hand after reading the selector.
- A user club last in its league is sacked on 28/06 (Benevento, 7 points): `Stagione successiva` then asks to choose a new club first (`Ufficio allenatore → Carriera di allenatore → Offerte allenatore → Accetta`, then "In questo modo sarai confermato come allenatore della squadra …" `Sì`).

### New tools

`tools\pxret.py` (product return unit from the worktree, cross-check with clubb + bfix, owners of differing bytes), `tools\pxsnap.py` (block + outside-region snapshots; blocks, cmp, dir), `tools\pxsale.py` (club-B squad watch), `tools\pxcal.py` (per-day calendar rules and repair), `tools\pxcup.py` (cup holes, fill), `tools\pxsheet.py` (team-sheet lists past the squad count; diagnostic, no finding).

## Sync exploration — session B, third run: same-league pair through the season change, a loan ending 30/06 (02/12/2026)

Spike stage 13 (02/12 01:01 → 03:37), report `.superpowers\spike\2026-11-29-esplorazione-sync\stage-13-report.md`. Pre-flight passed (session `Attivo`, desktop screenshot deleted at once). Two game starts with `FL 2027 start.exe` and a real click on `Ignora` (the second after one crash); closed with `WM_CLOSE` from the main menu. Protected slots identical at the end (sha256).

### Same-league pair over a season

- Roma (master) / Cagliari (slave), 24/10/2026 → 23/06/2027: 9 cycles with `slsync.py clubb --no-players`, the master stepped one stop at a time, the product's club-B return unit (`keep_club_players` from the `sync-integrazione` worktree) at every same date, `slsync.py loop-slave`. Player records 0 bytes different between the worlds after every transplant; the product block = `clubb + bfix` (3 of 3, `tools\pqcross.py`, which puts the slave's league back A-first first).
- Head-to-head (md25, 01/02/2027): the slave stopped before it, the master played it and stopped at 04/02, the slave got a 3-day jump.
- Every same-date transplant after 01/01 wiped 20-21 entries of the slave's per-day calendar (years rule); `pxcal.py restore` from the slave's own pre-transplant dump put them back each time.
- The next season's pre-season friendly of the user club (#10277, comp `0x67`, dated 29/06) is created by each world between February and March; the transplant replaces the slave's with the master's.

### Season end

- A user club last in its league is sacked on 28/06 also in a same-league pair (Cagliari 15 points): "Hai lasciato la tua posizione di allenatore…". With the coach sacked, `Gestione squadra` and `Info sulla mia squadra` are greyed and the tab count changes (`save.ps1`'s "right × 5" lands on `Messaggi`).
- Master `Stagione successiva`: job offer refused, window dialog, Promozioni/Retrocessioni, "È ora in corso la stagione 2027 - 2028", board question; the new Serie A 2027 block at k 128 and Serie BKT 2027 at k 129 again. Relegated Cagliari is record 0 of every Serie BKT 2027-28 matchday in the master's own draw.
- Season-change transplant into the slave's 23/06 save (T3) with B in another league: `tools\pqssn.py` (ssntransplant + B first in its new league's order list). Loads and plays the new md1. The slave shows its own 2026-27 tables, the menu panel is empty, and at md1 the game re-ranks the OLD 2026-27 block. The slave's own summer allocates other 2027 blocks (4-club pre-season groups `0x042C`…`0x102C`) at k 126-129, where the master has Serie A / Serie BKT 2027: a copy of the tables by position cannot work after a skipped change (`tools\pqtab.py`).
- Agreements made in the slave's own world (a free move agreed in February, free-transfer warnings accepted in April-May) stay in its tail across the season-change transplant and are executed on the first day after it (four Cagliari players left on 11/07 to clubs the master's world never agreed).

### Loan between the two clubs

- Roma → Cagliari, end 30/06/2027, written at 03/01 (`dlwrite.py sell --loan-end` in the master; `tools\pqloan.py` = slsync transplant + dlwrite's user side, then `pggrow.py rows`); seen in both worlds, played 5 matches for Cagliari. At 30/06 → 01/07 the master's game returned him to Roma (owner's status row stays C2, rows kept). The slave's own 30/06 was not reached (sacked); after T3 its tail kept his borrower rows.

### Formats

- **Squad list entry** `C(t)+0x14C`: (u32, u32 id) and the **slot is the low u16** of the first u32; the high u16 is often non-zero (638 entries in one world; e.g. `0xE6FC56AF` = slot 22191 after an AI buy). `ogrow.squad`, `pxsale.py` and `dlwrite.py squad` read the whole u32; `tools\pqsale.py` and `tools\pqundo.py` mask it.
- The master's AI in January: a buy and a loan in for club B at one day change, a sale at the next; record and both lists written together at each day change.

### Driving

- Dialogs about user players are now read, not answered by default: the release-clause / free-transfer / renewal dialogs and any question mentioning offers, contracts, loans, transfers or the job stop `drive.ps1`. The free-transfer warning "Uno dei tuoi giocatori sta per partire a titolo gratuito" cannot be refused (`Indietro` blocks the advance; the player's screen only offers `Accetta termini`). Offers awaiting a reply are refused in `Trattative → La mia squadra → player → Fine trattative → "Annullare trattative?" Sì` ("Le trattative sono state sospese"). At the deadline, pending renewal requests: refusing one ("Non rinnovare") makes the player leave at the season end; `Sì` on the advance dialog accepts the proposed terms.
- One crash (`c0000409`, `ucrtbase.dll +0xa527e`) on the first match day after a jump transplant whose written block had been saved but not reloaded; the reloaded file passed. Since then: save and reload the slave after every transplant before advancing.
- `Database → Informazioni squadra` opens a league carousel: the selected league is the large item (OCR y 275-315 in a 1100-wide shot); "up" walks it.
- `Select-Object -First N` on a script's output stops the script.

### New tools

`tools\pqcross.py` (product unit vs clubb + bfix for a same-league pair), `tools\pqloan.py` (same-league transplant with club B's user side), `tools\pqsale.py` (club-B watch with the masked slot), `tools\pqundo.py` (undo of the master AI's moves on B, masked slot, records left to the product unit), `tools\pqssn.py` (season-change transplant when B's new league is not A's), `tools\pqtab.py` (prediction of the proposed table-copy rule between two region snapshots).

## Sync exploration — session B, fourth run: table blocks written on the game, the 28/06 sacking, deadline day at different hours (02/12/2026)

Spike stage 14 (02/12 03:45 → 04:36), report `.superpowers\spike\2026-11-29-esplorazione-sync\stage-14-report.md`. Pre-flight passed (session `Attivo`, desktop screenshot deleted at once). Two game starts with `FL 2027 start.exe` and a real click on `Ignora`; closed with `WM_CLOSE` from the main menu; no crash. Protected slots identical at the end (sha256).

### Table blocks written on the game

- The outside region's table blocks can be written while the game sits on the Master League menu: `Database → Info Competizione` and the menu's table panel show the written rows at once, and the region is byte-identical after save + reload. Master: Serie A 2026 (k 1) with two clubs' tokens exchanged in the club slots, current rows and previous rows (12 bytes). Slave: 111 blocks copied from the master of the same date by the rule "same position, same (code, year), listed in the slave's directory" (COPY 111, SAME 13, nothing else): the slave then showed the master's table and scorers.
- At the season end (23/06) the block's 40 club slots `+0x014` are in rank order, not user club first.
- The slave's stat slots of the other clubs keep their own values under the copied rows (the game rebuilds rows from them at the next matchday: stage 10).
- The region past the used table positions (k 600-605, `+0x39A970`…) holds other records (dates, player ids, the user club's token) that differ between the two worlds; not table blocks.

### The 28/06 sacking

- A user club last in its league was sacked on 28/06 even after its displayed table row, its league stat slot (`C(t)+0x2EC`) and its 38 league match records (tokens exchanged with the 10th club) all said 10th-11th: twice. `Ufficio allenatore → Carriera di allenatore → Risultati e rosa` (the coach's season record: club, "Serie A TIM 20°", "Coppa Italia: Eliminazione al secondo turno", the squad with "Prestito" marks) kept 20° through the three writes and a save + reload: the season result is stored somewhere else (not found in the block or the region). The news after the sacking speaks of "gli obiettivi che ci siamo prefissati".

### Deadline day at different hours

- Hours to the window close: tail byte `0x1795DCC` (`0x0C` on the 31/01 morning row, −1 per `Salta 1 ora`; the hour screen "La finestra mercato si chiuderà tra N ora/e" shows it and waits for `Conferma`). A same-date transplant without `--timestate` keeps the slave's value: slave 11 / master 9 → slave still 11, its next hour 10.
- The master's AI moved two players into club B (a loan and a buy) between 28/01 and 31/01; `tools\pqundo.py` put them back at the slave's date.

### Driving

- With the coach not sacked, `right` × 3 from `Avanzamento` reaches `Ufficio allenatore` (submenu: `Messaggi`, `Carriera di allenatore`, budget report, favourite players); `Carriera di allenatore` is a 2 × 2 grid (`Palmares vittorie`, `Miei giocatori preferiti`, `Risultati e rosa`, `Offerte allenatore`). With the coach sacked, `Gestione squadra` / `Info sulla mia squadra` are greyed and skipped by the cursor.
- Deadline-day submenu: `Salta 1 ora` (first, cursor on it) and `Avanti`.

### New tools

`tools\prtab.py` (table blocks of the outside region: `swap` two clubs in one block plus their stat slots, `copy` master → slave by the proposed rule writing only COPY blocks, `slots`, `show`; test careers only, never the region header or directory), `tools\prdet.py` (two clubs' identities exchanged in one league's match records; test careers only), `tools\prtime.py` (time state of several worlds side by side).

## The coach's season record (offline analysis 3, 02/12/2026)

Dumps only (`dumps12`, `dumps13`, `dumps14`); nothing written on the game. Report: `.superpowers\spike\2026-11-29-esplorazione-sync\offline-3-report.md`; tool `tools\psrank.py` (`show`, `plan`; read-only).

- **Season record at `0x17B59F4`** (tail, kept by every transplant): date4 season start (01/08/2026), date4 season end (30/06/2027), u32 user club token; from `0x17B5A00` 15 result entries of `0xC` bytes, empty = `ffffffff ffff0000 00000000`. Entry: u32 outside-region directory id of the competition (Coppa Italia `0x10`, EL `0x03`, Serie A `0x0A`, Serie BKT `0x45`), u16 competition code, u8 flag (`0x01` seen once, Roma champion), **u8 result: league = `0x0C` + rank** (1st `0x0D`, 3rd `0x0F`, 4th `0x10`, 20th `0x20`), cups other codes (`0x29` for Cagliari's "Eliminazione al secondo turno"), u32 0. Seen in 5 worlds, rank = the table computed from the detail records each time (Roma 1st, 3rd, 4th; Cagliari 20th; Benevento 20th in Serie BKT).
- Entries are appended when a competition ends: Coppa Italia on 17/05, EL on 23/05, the league on the first day after the last matchday (24/05/2027, both worlds of pair 13). Unchanged at 28/06 and by the season change (01/07: the record stays as it was, no new season record seen yet).
- The stage-14 writes (table block, stat slot, match records) did not touch it, which matches "Risultati e rosa" still showing "Serie A TIM 20°"; that the screen and the 28/06 evaluation read this byte is inferred, not seen.
- **Club-spell record at `0x17B5794`**: u32 streak counters, u16 + u16 counters, u32 club token (`0x17B579C`), date4 start, date4 end (`ffff0000` = open; set to 30/06 when the coach changed club), u32 matches, u16 wins, u16 losses (inferred). On the sacking (28/06) the game sets bit 7 of byte `0x17B579B` (seen in both sacked slaves, pair 12 and pair 13, and in both stage-14 sackings).
- Searched and not found: a stored board objective or trust gauge (no tail field keyed by the league's directory id or competition besides this record). [Note 06/12/2026: the season objectives ARE in the save, in a table of 100 records from `0x1818414` (type = record index, state, dates; never the target place), found and read in the dumps on 06/12; see `docs/sync-reference.md` §5 "Season objectives table" and §9.17. No board "trust gauge" was found.]


## Sync exploration — session B, fifth run: the season record on the live slave; the write not run (02/12/2026)

Full report: `.superpowers\spike\2026-11-29-esplorazione-sync\stage-15-report.md`.

- Live slave Cagliari of 23/06/2027 (`save_prove14\s18_0623_A2`): `+0x17B59FC` = `16005000`, `+0x17B5A00` = `10000000 18000029 00000000` (Coppa Italia), `+0x17B5A0C` = `0a000000 12000020 00000000` (Serie A, rank 20), as offline analysis 3 says. `Ufficio allenatore → Carriera di allenatore → Risultati e rosa` shows "Serie A TIM 20°" at the same time, while the menu table shows Cagliari 10th (copied table). The one-byte write test (`0x20` → `0x16`) did not run: the session's permission system refused the memory write. Whether the screen and the 28/06 decision read the byte is still open.
- Path to the screen: from the row, `Ufficio allenatore` (3 × right, Enter) → `Messaggi` is first, `Carriera di allenatore` second (down, Enter) → a 2 × 2 grid: `Palmares vittorie`, `Miei giocatori preferiti`, `Risultati e rosa` (down, Enter), `Offerte allenatore`. Two Esc go back to the row, with the cursor on `Ufficio allenatore`.
- Driving: at a fresh game start, after `ACCEDERE` → Enter, the main-menu cursor is on the **first** item, not on `Campionato Master`. Enter there opens the match mode; the next keys end on the controller-assignment screen ("Casa / Trasferta"), and one Esc goes back. The stage driver `rl.ps1 -FromMain` does not send the "down" (it calls `load.ps1` without `-FromMain`), so send one "down" by hand first and check the screen. An Esc on the main menu does nothing.
- Tool: `tools\ptrank.py` (`check` prints the season record, the entries and the club-spell record of the live block; `set OFF OLD NEW … --pre FILE --write` writes bytes of the live block only when they equal OLD, saves the whole block first, reads back).

## Sync exploration — session B, sixth run: the season record does not decide the sacking; a matchday on top of a table copy (02/12/2026, evening)

Full report: `.superpowers\spike\2026-11-29-esplorazione-sync\stage-16-report.md`.

- **`Risultati e rosa` reads the league result byte** of the coach's season record: `+0x17B5A13` `0x20` → `0x16` in the live slave of 23/06 turned "Serie A TIM 20°" into "10°" at once and after save + reload (seen).
- **The 28/06 board decision does not read it**, nor the club-spell wins/losses (`0x17B57AC` / `0x17B57AE` set to 13 / 12): the coach was sacked on the first stop (28/06) in both attempts. The sacking sets bit 7 of `0x17B579B` and leaves the season record as it is. With stage 14, every rank-carrying field found so far is ruled out as the decision source.
- **After a same-date transplant the club stat slots are already the master's** (they are in the block); only the outside region's table rows stay the slave's own. Copying the table blocks by the rule (January pair: COPY 87, SAME 33) makes the slave show the master's table, scorers and assists; kept after save + reload. **After one more matchday on top of the copy** the slave went on from it without a crash, and every club's row equals its stat slot.
- Driving: on deadline day (31/01) the first `Avanti` of either world asks "Ci sono delle trattative per la proroga del contratto in attesa di risposta … Vuoi davvero continuare?" (`No` / `Sì`, cursor on `No`): right, Enter = `Sì`, the proposed renewals are accepted and the day changes to 01/02.
- Driving, PowerShell: a helper function named `H` is shadowed by the built-in alias of `Get-History` (aliases win over functions); use Verb-Noun names.
- Tool: `tools\puret.py` (`product CODE_DIR SLAVE_DUMP MASTER_PRE [--live] [--pre P --write]`): the product's `overlay.keep_club_players` imported from a directory given on the command line instead of `.worktrees\sync-integrazione`; stage 16 filled it with `git archive b06d088 dualml` (the `sync-integrazione` commit). Same result as `pxret.py product` on stage 14's dumps (31 slots, 123 bytes / 89 runs).

## Sync exploration — session B, seventh run: not sacked when made safe before the last matchday; T1 seen (03/12/2026)

Full report: `.superpowers\spike\2026-11-29-esplorazione-sync\stage-17-report.md`.

- **The sacking depends on the season-end state.** Pair of 23/05/2027 (before md38): Cagliari and Genoa (10th) exchanged in both worlds in the table block, the stat slots and the 37 **played** match records. The slave lost md38, the game wrote rank 11 in the season record on 24/05 (`+0x17B5A13` = `0x17`, `Risultati e rosa` "Serie A TIM 11°") and the coach was **not sacked** on 28/06 nor 30/06. Rewrites after 24/05 (stages 14, 16) never avoided it.
- No separate verdict field written on 24/05 was found: compared with the last-placed slave of the same file (stage 13), the other differences are the club-spell u16 counters `0x17B5798` / `0x17B579A` (losing / winless streaks: +1 per defeat, 0 after a draw or a win), a running counter at `0x1824484`, a transient flag `0x18742D8` (2 in the last-placed world on 24/05, cleared later), transfer-list records, a ranking list at `0x1836390`, player rows. In the club records only the stat slots change.
- The board's review is a film on **26/06** (master Roma 4th: "Dopo un inizio di stagione strepitoso, non siamo riusciti a mantenere la condizione…", news "Pessima stagione. Luis Figo a rischio?"). The season-change film sets the next objective as a league place (slave Cagliari: "quest'anno dobbiamo arrivare almeno 6° in campionato"). Where the objective is stored: not found. During the season no screen of the user career shows the objective (`Ufficio allenatore` submenu: `Messaggi`, `Carriera di allenatore`, `Bilancio conto club`, `Rapporto budget`, `Impostazioni budget`, `Seleziona "Miei giocatori preferiti"`; `Info sulla mia squadra`: `Programma`, `Rosa squadra`, `Stato giocatore`, `Lista Ruolo squadra`, `Prestazioni club`). `Risultati e rosa` has no league line before 24/05.
- **T1 (each world does its own `Stagione successiva`, then `ssntransplant.py` at the same first stop 10/07):** same relegations in both worlds, same block positions and directory (COPY 23, SAME 163), different new calendars (380 pairings) replaced by the master's; table copy after T1 (COPY 23) and after md1 (COPY 80) shown at once; md2 played on top: rows = stat slots, no crash.
- **Loans at 30/06 with T1:** both games end both loans (A → B and B → A) by themselves; the slave's game removes the borrower's user rows.
- **Club B's squad:** the slave's pending agreements leave on 01/07, at its own change; a release-clause offer paid in full ("…pagare l'intero costo di rescissione…") cannot be refused (`Indietro` reopens it at every `Avanti`). After the summer `keep_club_players` refuses a player moved between clubs, and `pqundo` reads a slave departure as a master-AI arrival.
- Driving: on the `Avanti` submenu the driver's OCR can miss the item (stop after the unknown-screen wait); the master's stops after a matchday need not match the slave's (22/08 → 26/08 vs 23/08 → 27/08). `pxcal.py rule` reports about 18-20 indices in a season that ends in a leap year (2028): the game stores those dates one index later; not a fault of the calendar.
- A token swap of two clubs in the played records lands on different array positions in an A-first master and a B-first slave: `slsync` / `pqloan` then stop with "calendars do not match"; putting the slave back A-first and then B-first again fixes it.
- New tools: `tools\pvdet.py` (two clubs exchanged in the played records of one league only), `tools\pvorder.py` (the slave's league put back into the order the loop transplant expects), `tools\pvdiff.py` (changed ranges of two dumps, and a cross comparison of two worlds over the same day), `tools\pvloan.py` (loan fields and squad lists of chosen players across dumps).

## Sync exploration — session B, eighth run: the January offer screens, where the transfer terms live, loans B → A (03/12/2026)

Full report: `.superpowers\spike\2026-11-29-esplorazione-sync\stage-18-report.md`.

- **January window (master Roma 03/01/2027, an AI club's player, nothing confirmed):** `Richiesta prestito 6 mesi` → "Termine contratto" **30/6/2027**; `Richiesta prestito 1 anno` → **31/12/2027**; `Avvia trattative per trasferimento` with `Anni di contratto` 1 → **31/8/2028**, 2 → **31/8/2029**. In the summer the same screens give 31/12 and 30/6 of the next year, and `Anni: 1` → 31/8 of the next year. So the contract end is 31/08 of (year of the date + years) in both windows; loans end on 30/06 (6 months) or 31/12 (1 year) of the same year in January. The screens change no block byte (one byte `0x1795D3D` 00 → 01 after the first `Ricerca avanzata` popup, inferred a "help shown" flag).
- **Offer screen:** the transfer fee slider stops at the player's current release clause ("Se paghiamo per intero la clausola rescissoria, non dovremo negoziare un prezzo con il suo club"); `Solidarietà` moves in 5% steps; the offer shows a default `Costo di rescissione` (not "No") for a player of an AI club; raising it upsets the player ("si è inalberato"), lowering it is read as "ha in mente di cambiare club".
- **The five terms (`Costo di rescissione`, `Bonus presenze`, `Bonus vittoria`, `Zero gol subiti`, `Solidarietà`) are not in the Master League block.** Game's own buy of Kaïs Barry (01/08 → 05/08/2026, Roma): whole-block dumps before the offer, on "Informazioni", after the move and after save + reload hold none of the values. They are in heap nodes outside the block, keyed (slot, id): the contract node of stage 5 (label `0x23`: slot, id, end, wage, **release fee / 12,500**, 0, `0x1E3`), a solidarity node (`0x23`, 0, 0, slot, id, **percent**, buyer token, seller token, `0x1E3`), and one node per bonus (`0x23`, 0, **value / 12,500**, slot, id, 0, `0x20`, …; one of them after the text "Header_contractCondition"). After save + reload they are rebuilt at other addresses and `La mia squadra` still shows "Costo di rescissione ¥384.462.500 … Solidarietà 10%": the save file carries them outside the block. The bonuses do not appear on `La mia squadra`.
- On "Informazioni" the block gets: budget, ledger row (`0x16EF2E4`), a row (slot, id, new wage) at `0x16F0774` (inferred: wages of agreed arrivals), the transfer event (`0x1819558`, type `0x6E`). The player moves at the next day change ("Il trasferimento avverrà il 8/5"), with a presentation film and the popup "Congratulazioni, hai ingaggiato un giocatore!". The 8 "opaque" bytes of the contracts row `0x181C1C0` are a copy of record `+0x120…+0x127` (unchanged by the deal).
- O-3 (offline): Zé Pedro's record `+0x108` stays 31/08/2027 before and after his loan with option (`dumps5\C1_pre`, `C1_info`, `R_0909`) while the contract node after the option said 31/08/2028: the contract end after an option is not the player's contract end.
- **Loans B → A (pair B, Roma A / Benevento B, 27/08/2026 → 03/01/2027):** two Benevento players loaned to Roma to 31/12/2026 with `dlwrite.py buy --loan-end` in the master and their own rows from the slave (`tools\pwrows.py`); the slave by `dlwrite.py slave` (loan-out rule). The master's player pages equal the slave's (2/9 values, 5/9 tactics, 8/9 graph, 9/9 positions); only the training-progress bars of page 2/9 are missing in the master. On 01/01 both games returned the player by themselves: the borrower's world (master) removed his rows and `0x6C` copies and kept the status row at the end with C2; the owner's world (slave) kept the rows, re-added the copies, C2. Stage 8's 31/12 rule holds with the roles exchanged.
- **Buy option with owner B, exercised from outside (18/11):** master = borrower side of `dlwrite.py exercise` (C2 → C1, budget −); slave = owner side (rows reset, C3, budget +) written **before** the transplant: after the record copy the player has no loan end and `exercise` refuses. Held through 01/01 in both worlds; Roma's `La mia squadra` lists him to the new end.- New tools: `tools\pwterms.py` (search of term values in dumps: find, near, changed, yen forms), `tools\pwrows.py` (a player's own user rows into the world he joins; creates the row in `0x16BF720` / `0x16E8E58` / `0x16EE864` when the deal writer gave none).

## Sync exploration — stage 19: the product writes on the game for the first time (acceptance of Phase 1, 03/12/2026, evening)

Frozen worktree `.worktrees\accettazione-fase1` at `a339ff5`; master slot 8, slave slot 9; spike pairs seeded with `stage19\seedpair.py` (Ruling R33). Report: `.superpowers\spike\2026-11-29-esplorazione-sync\stage-19-report.md` (running notes: `stage19\notes.txt`). Check results (1-1 PASS, 1-2 PASS, 1-3 first half PASS, 1-4 FAIL, 1-5 in part) and defects D1-D6: see the report and design §8.37.

- **Cup hole (pair H, 03/01/2027):** `syncstep stato` / `esegui` stop `cup_hole` naming #5497 in the master and in the slave; block dumps before = after, no predump, no written block. The window's advice names the master's hole even with the slave loaded; «Esegui passaggio» stays off.
- **Turn rule in a same-league pair:** the slave always plays B's match first, so the slave leads the master by one stop; the master's step writes B's results (`match_returned`, a few hundred bytes) and the master may then advance only to its own next stop before B's next unplayed match. A same-date slave transplant happens only where the two stop dates meet. `b_digest` is stored only by a master step at the slave's date (also when there is nothing to write: `esegui` says "Niente da scrivere" and saves the digest).
- **AI moves on club B (master, January):** arrivals Pessina (Bologna → Cagliari) and Baralla (Como → Cagliari) at the day change 16 → 17/01, departure Grandu (Cagliari → Cremonese) 19 → 20/01; their squad-list entries had a zero high word (`0x000002B6`, `0x00000314`). While the master was behind: note `ai_moves_waiting`. **The master's game stopped 24/01 → 25/01 → 31/01, never on 28/01 where the slave stood**: stop `ai_move_jump` (advice meanwhile "Scontro diretto il 01/02/2027: si gioca nella master. Avanza con AS Roma fino a quel giorno."). With the slave moved on to 31/01 by hand, the master step at the same date undid the three moves (`ai_undone` ×3 and `ai_sheet_partial`), verified clean; the movers were back in Bologna's / Como's / Cagliari's lists, and Cagliari's clash record (#620, played in the master) held neither arrival's id. Database → Informazioni squadra → Cagliari in the master then showed 31 players and one `--- ---` row.
- **Deadline day 31/01:** both worlds ask "Ci sono delle trattative per la proroga del contratto in attesa di risposta… Vuoi davvero continuare?" (answered `Sì`, the game's default). With the slave on 31/01 and the master past it (04/02), the window offered the passage and then refused: "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: the slave is on deadline day 2027-01-31 and the master is 4 days later: a jump out of deadline day needs TIMESTATE, not written here" (a modal box that takes the focus from the game).
- **Jump transplant 01/02 → 04/02 (after the clash played in the master):** written (≈122,600 ranges / 233,000 bytes, question `jump`, `b_kept`), then after save + reload the product found 1 unexpected difference, `0x17894AA` (written `0x06` = the slave's own, reload `0x1D`; master `0x14`), next to the time state `0x1789488` that the transplant leaves at the slave's date (01/02) while the block date is 04/02. Seen twice (window 20:13, `syncstep verifica` 20:22: "Differenza imprevista: coda (0x17894AA-0x17894AB, 1 byte)"). Stage 13's crash 1 came after the same kind of jump.
- **Reload noise of product writes:** master `return_b` and `cup_placed` writes: only the pointer. Slave same-date transplant at 03/01 (21 bytes in one team-sheet list, `0x0C5173C`): the reload put the slave's own 21 bytes back (excused as one sheet list). Jump transplant: one sheet list (25 bytes at `0x0C527A5`) + `0x17894AA` + pointer.
- **Day calendar after 01/01:** `pxcal.py rule` on the reload of the 03/01 same-date transplant and of the 04/02 jump: season-window rule 0 indices differ.
- **Cup tie lost by B (stage-10 pair, 15/10/2026):** Venezia 2-0 Cagliari (#5480) in the slave; the master step at 15/10 returned the match, the step after the master passed the round day (22/10) wrote `cup_placed` (8 bytes: matchday array `0x0DB1C24`, detail #5495 `0x11BF83C`): #5495 Carrarese - Venezia, `pxcup holes` 0, verified clean. The round (10/01/2027) was not reached.
- **Saves:** two saves of an unchanged world into the same slot give files that differ in almost every byte (the file is re-encoded at each save); the loaded block is the same.
- **Interrupted chain (window killed 0.5 s after the written block was stored):** the live block already equalled the written block; after a reload without saving, the restarted window said "La scrittura di prima non era stata salvata: la rifaccio.", cleared the pending write, and the next click rewrote, saved, reloaded and checked it clean.
- **«Ripristina» with the game closed:** restored backup 15 (slot files = the backup's sha256), cleared the block, dropped the seeded base (`bases: [[16, null]]`), and asked to load and save the slave again.
