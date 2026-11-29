# Fase 2c — sicurezza del passaggio automatico

Data: 2026-11-29 · Stato: approvato a voce dall'utente punto per punto; da eseguire senza il suo intervento.

Documento di riferimento: `docs/design.md`. Stato di partenza: `master` a `159345e`, fase 2b conclusa (`Esegui passaggio` funziona sul gioco vero, 17 passaggi su 17 nelle ultime due prove).

## 1. Perché

Il passaggio automatico manda al gioco una sessantina di tasti alla cieca. Funziona se parte dal punto giusto del menu. Oggi DualML non sa se il menu è quello giusto: lo dice una regola scritta sotto i pulsanti, e l'utente deve rispettarla a occhio. Le prove della fase 2b hanno mostrato tre punti deboli:

1. Dopo "avanti" il pulsante si attiva mentre l'animazione è ancora in corso (attesa fissa di 15 s, scene fino a 38 s).
2. Con un sottomenu aperto i tasti hanno creato un salvataggio in uno slot vuoto (difetto D3 in `docs/re-notes.md`).
3. Il passaggio che parte dal consiglio "carica" esce senza salvare: le modifiche fatte dopo l'ultimo salvataggio si perdono senza traccia.

L'utente vuole poter premere il pulsante senza pensarci, e avere una rete di sicurezza per il caso estremo in cui qualcosa va perso.

## 2. Obiettivi, non obiettivi, cose da evitare

**Obiettivi**

1. `Esegui passaggio` si attiva solo quando il gioco mostra davvero il menu della Master League pronto a ricevere tasti, se possibile solo con il cursore su «Avanzamento» e senza sottomenu aperti.
2. Prima di ogni passaggio automatico DualML salva su disco una copia del blocco Master League in memoria ("dump"), con rotazione.
3. Esiste uno strumento che riscrive un dump nel gioco, provato sul gioco vero sulle due carriere di test.
4. Un'impostazione, spenta di base, fa salvare il mondo in gioco anche quando il passaggio parte dal consiglio "carica".

**Non obiettivi**

- Un pulsante di ripristino del dump nella finestra. Il ripristino è uno strumento da riga di comando per casi estremi.
- Recuperare con il dump le trattative in corso: non stanno nel blocco (`docs/design.md` §3.3).
- Sincronizzazione tra i due mondi (fase 3).
- Scrivere in memoria qualcosa di diverso dal blocco intero.
- Sistemare i rilievi minori rimasti dalla fase 2b, salvo quelli che toccano il codice modificato qui.

**Da evitare**

- Un segnale "menu pronto" che dice sì durante un'animazione o con un sottomenu aperto. Un segnale sbagliato è peggio di nessun segnale: toglie all'utente la prudenza.
- Scrivere un dump nel mondo sbagliato, o mentre il gioco non è fermo sul menu.
- Un dump che fallisce in silenzio: l'utente crederebbe di avere una rete che non c'è.
- Rallentare il ciclo della finestra: la lettura del segnale gira a ogni giro (1 s, e 100 ms durante un passaggio).

## 3. Approcci considerati

| Punto | Approccio | Scelta |
|---|---|---|
| Pulsante attivo troppo presto | A. attesa fissa a 45 s · **B. segnale in memoria, sola lettura** · C. lasciare 15 s | utente: **B**; A è il ripiego se il segnale non si trova |
| Sottomenu aperto | **A. stesso segnale (scheda selezionata, sottomenu)** · B. tasti di riallineamento prima dell'ultimo Invio · D. sola regola d'uso | utente: **A, con B come ripiego** |
| Passaggio da "carica" | A. salvare sempre · **B. come oggi, più dump prima del passaggio e opzione "salva sempre" spenta di base** | utente: **B** |
| Ripristino del dump | fuori da questa fase · **provato in questa fase sulle carriere di test** | utente: **provato** |

Perché le altre non reggono: l'attesa fissa non copre una scena più lunga dell'attesa e rallenta ogni passaggio; i tasti di riallineamento costano circa 20 s a passaggio e coprono solo il caso dell'elenco degli slot; salvare sempre costa 37 s a ogni passaggio da "carica", e l'utente preferisce salvare a mano quando ha modificato qualcosa.

## 4. Cosa si costruisce

### 4.1 Segnale "menu pronto" (ricerca sul gioco vero, poi codice)

**Cosa si sa già** (`docs/re-notes.md`, "Automazione dei tasti"): l'indice della scheda selezionata è un intero a 4 byte (0 = «Avanzamento» … 5 = «Sistema») in oggetti dell'heap, a indirizzi che cambiano a ogni caricamento. Non è stato cercato un modo stabile per ritrovarlo, e non è stato trovato un valore per "sottomenu aperto".

**Cosa serve.** Tre informazioni, in ordine di importanza. Ognuna si cerca per conto suo; il prodotto usa quelle trovate.

| Livello | Informazione | Cosa permette |
|---|---|---|
| 1 | il menu della Master League è a schermo e accetta tasti (nessuna animazione, nessuna schermata sopra) | toglie l'attesa fissa |
| 2 | la scheda selezionata è «Avanzamento» | toglie la regola "cursore su Avanzamento" |
| 3 | nessun sottomenu, elenco o finestra di conferma aperti | toglie il difetto D3 |

**Come ritrovarlo a ogni avvio** è lasciato a chi costruisce. Strade note: puntatore stabile a partire dal modulo `FL_2027.exe`; riconoscimento dell'oggetto dell'heap da un valore fisso relativo al modulo (per esempio la tabella dei metodi in testa all'oggetto) con ricerca nelle regioni scrivibili e indirizzo tenuto in memoria finché resta valido; firma di byte vicini. Tutto in sola lettura (maschera `0x0410`).

**Criteri per dichiarare trovato un livello.** Tutti necessari:

- Il segnale si ritrova dopo almeno 3 riavvii del gioco e in entrambi i mondi, senza indirizzi scritti a mano.
- Su almeno 30 momenti campionati (menu fermo su ogni scheda, sottomenu aperti, elenco `Salva`, finestra di conferma, animazioni dopo "avanti", giorno di partita, menu principale, caricamento), confrontati con schermate, il segnale non dice mai "pronto" quando il menu non lo è. Gli errori nell'altro verso (dice "non pronto" quando lo è) sono tollerati se durano meno di 3 s.
- La lettura a regime costa meno di 20 ms. Una nuova ricerca dopo un caricamento costa meno di 3 s e non blocca la finestra per più di 1 s per volta.

Se un livello non supera i criteri, si considera non trovato. Niente segnali "probabili".

**Tempo massimo per la ricerca:** 90 minuti di lavoro sul gioco per il livello 1, altri 60 per i livelli 2 e 3 insieme. Scaduto il tempo si passa al ripiego.

**Nel programma.**

- Un modulo nuovo legge il segnale e restituisce, per ogni livello, uno di tre valori: sì, no, sconosciuto. "Sconosciuto" copre: livello non trovato dalla ricerca, oggetto non ritrovato in questo momento, lettura fallita.
- Il pulsante `Esegui passaggio` richiede, oltre alle condizioni di oggi: livello 1 = sì; livello 2 diverso da no; livello 3 diverso da no. Per ogni livello che vale "sconosciuto" resta in vigore la protezione di ripiego di quel livello (sotto).
- Il motore ricontrolla gli stessi valori subito prima del primo tasto e si ferma con un messaggio suo se nel frattempo sono cambiati.
- Sotto i pulsanti, al posto del testo "Attendo che il gioco sia fermo…", una riga dice perché il pulsante è spento: animazione in corso, cursore su un'altra scheda, sottomenu aperto.
- La regola fissa scritta sotto i pulsanti resta solo per i livelli non coperti dal segnale.

**Ripieghi.**

- Livello 1 sconosciuto: attesa di gioco fermo portata da 15 a 45 s (`QUIET_TIME`).
- Livello 2 sconosciuto: resta la regola scritta "cursore su «Avanzamento»".
- Livello 3 sconosciuto: tasti di riallineamento nell'elenco `Salva` prima dell'ultimo Invio (ripetere "su" fino allo slot 1 e "giù" fino allo slot voluto dopo il "destra", idea della revisione finale 2b). Va prima provata sul gioco: si tiene solo se, ripetendo la prova D3 (pulsante premuto con il sottomenu di `Sistema` aperto), non nasce nessun salvataggio fuori coppia e il passaggio normale resta corretto 5 volte su 5. Se la prova fallisce resta la regola scritta, e lo si dice nel riepilogo.

### 4.2 Dump prima del passaggio

- Alla pressione di `Esegui passaggio`, prima del primo tasto, DualML legge il blocco del mondo in gioco e lo scrive su disco. Vale per ogni passaggio, da "salva" e da "carica".
- Cartella nuova accanto a `backups\`, ignorata da git: `predump\`. Non si usa `dumps\`, che contiene le copie delle prove di decodifica e non va toccata.
- Formato: lo stesso delle fotografie in `dualml/snapshots.py` (blocco compresso più un file JSON con ruolo, club, data del mondo, ora, dimensione, impronta sha256). Un numero progressivo nel nome, come le copie di sicurezza.
- Rotazione: si tengono gli ultimi 10. Scelta di chi scrive, in linea con le 10 versioni del progetto.
- Se il dump non riesce (lettura fallita, blocco non coerente, data diversa da quella dello stato mostrato, disco pieno), il passaggio **non parte** e il registro dice perché. Scelta di chi scrive: l'utente ha chiesto il dump come rete di sicurezza, e un passaggio senza rete deve essere una decisione visibile, non un caso.
- Il registro riporta una riga per ogni dump riuscito, con numero, mondo e data.
- Il dump non deve spostare i tempi dei tasti: si fa prima di portare il gioco in primo piano. Va misurato quanto dura (lettura più compressione più scrittura); se supera 2 s la finestra deve restare viva (riga "Salvo il dump…" visibile).

### 4.3 Ripristino del dump

- Strumento da riga di comando, non un pulsante: `python -m dualml.restoredump <numero o percorso>`. Elenca i dump disponibili se chiamato senza argomenti.
- È l'unico punto del programma che apre il processo del gioco in scrittura. `dualml/process.py` resta in sola lettura; la scrittura sta in un modulo separato, e la finestra non lo importa.
- Uso previsto, deciso dall'utente: l'utente carica nel gioco la Master League giusta, si ferma sul menu, poi lancia lo strumento.
- Controlli prima di scrivere, tutti obbligatori:
  1. il gioco è avviato e c'è un solo blocco coerente caricato;
  2. il dump si legge e la sua impronta corrisponde;
  3. il club utente del mondo caricato è lo stesso del dump;
  4. se il livello 1 del segnale è disponibile, deve valere sì;
  5. nessun passaggio automatico di DualML in corso (DualML può restare aperto);
  6. conferma esplicita: lo strumento mostra mondo e data del gioco e del dump e chiede di scrivere `ripristina`. Un'opzione `--si` la salta, per le prove.
- Prima di scrivere salva il blocco attuale come nuovo dump in `predump\` (regola del progetto: ogni scrittura è preceduta da una copia).
- Scrive il blocco a pezzi, rilegge e confronta. Se la rilettura differisce, lo dice e indica il dump di prima per tornare indietro. Non tenta da solo un secondo giro.
- Dopo il ripristino dice all'utente cosa fare: controllare il menu, salvare dal gioco nello slot giusto.
- Non tocca il campo "club utente" fuori dal blocco: con il mondo giusto già caricato è già corretto.

**Prova sul gioco vero** (carriere di test, slot 1 e 2):

1. Mondo M caricato e salvato alla data D0. Si avanza di un "avanti" senza salvare: data D1. Dump P1.
2. Si esce senza salvare e si ricarica M (data D0). Si ripristina P1.
3. Atteso: DualML mostra la data D1; il menu del gioco (calendario, rosa, notizie) mostra lo stato D1, verificato con schermate.
4. Si salva dal gioco nello slot di M, si esce, si ricarica. Atteso: data D1; blocco uguale a P1 salvo i byte che cambiano da soli tra due letture a gioco fermo (da misurare prima come "rumore").
5. Si fa un altro "avanti" (se è giorno di partita, `Salta l'incontro`). Atteso: nessun blocco del gioco, nessun dato evidentemente rotto.
6. La prova si ripete una volta nell'altro mondo.
7. Controlli negativi, senza scrittura: dump dell'altro mondo rifiutato; dump con un byte alterato rifiutato; gioco sul menu principale rifiutato.

Il risultato, anche se negativo o parziale, va scritto in `docs/re-notes.md` e nel README. Se il ripristino non regge (blocco del gioco, dati rotti dopo il ricaricamento), lo strumento resta ma il README lo dichiara non affidabile, e il dump resta utile come copia da studiare.

### 4.4 Opzione "salva sempre prima di uscire"

- Nuova impostazione in `dualml.json`, spenta di base. Un file di impostazioni vecchio, senza la voce, si legge come "spenta" e non viene scartato.
- Nella finestra: una casella nel riquadro del passaggio, "Salva sempre prima di uscire". Il cambio si salva subito. Non modificabile durante un passaggio.
- Effetto: quando il passaggio parte dal consiglio "carica", il motore salva comunque il mondo in gioco nel suo slot prima di uscire. Quando parte da "salva" non cambia nulla.
- Punto delicato: in questo caso il consiglio è "carica" sia prima sia dopo il salvataggio, quindi il motore non può usarlo come prova che il salvataggio è arrivato. Serve una prova diversa: il file dello slot del mondo in gioco è stato riscritto dopo l'avvio del passaggio ed è stato riconosciuto come salvataggio di quel mondo alla stessa data. Senza quella prova entro il tempo massimo il motore si ferma, come oggi per "il salvataggio non è arrivato".
- La riga di avvio nel registro dice quale strada è stata presa.

### 4.5 Documenti

- README: sezione "Passaggio automatico" aggiornata (cosa controlla ora il pulsante, dump, opzione); sezione nuova "Ripristino di un dump" con limiti dichiarati.
- `docs/re-notes.md`: ricerca del segnale (metodo, cosa si è trovato, cosa no), tempi del dump, prova del ripristino, prova finale.
- `docs/design.md`: non si riscrive; una riga in §7 chiude la questione "momento sicuro" con il rimando.

## 5. Prova finale sul gioco vero

Con il codice finito, su entrambi i mondi:

- 6 passaggi di fila alternati, con un "avanti" tra l'uno e l'altro: pulsante spento per tutta l'animazione, attivo entro 3 s dal ritorno del menu (se il livello 1 è stato trovato).
- Pulsante con cursore su un'altra scheda e con sottomenu aperto: spento, oppure (ripiego) il passaggio non crea salvataggi fuori coppia.
- Un dump per ogni passaggio; dopo l'undicesimo ne restano 10.
- Opzione accesa: un passaggio da "carica" salva e poi passa; opzione spenta: esce senza salvare come prima.
- `Ferma` funziona come prima.
- Alla fine: slot 1 e 2 coerenti con `stato.json`, nessun file nuovo fuori coppia (lo slot 5 esistente non conta).

## 6. Regole per la sessione senza l'utente

Date dall'utente il 29/11/2026:

1. Il PC è a disposizione per tutta la sessione: il gioco si avvia e si chiude senza chiedere.
2. Scrittura in memoria permessa solo per il ripristino del blocco, solo sulle due carriere di test (slot 1 e 2). `tools\mlpoke.py` e `tools\mlswap.py` non si usano.
3. Prima di cominciare si copia la cartella dei salvataggi in `Documents\SPGAME`. Uno slot rovinato da una prova si ripristina da quella copia senza chiedere. Fuori da questo caso i file dei salvataggi non si toccano a mano.
4. Le due carriere possono avanzare ("avanti", `Salta l'incontro`, salvataggi negli slot 1 e 2). Gli slot 3 e 5 restano come sono; una scrittura accidentale va segnalata.
5. Gioco bloccato o chiuso da solo: si riavvia e si continua. Al terzo blocco sulla stessa prova la si abbandona, la si scrive nel registro e si passa oltre.
6. Un task alla volta, con revisione. Ramo nuovo. Nessun push, nessun repository remoto. Unione a `master` alla fine solo con test verdi e revisione finale pulita; altrimenti il ramo resta e lo si spiega.
7. Nessuna domanda a metà: ogni dubbio diventa una decisione scritta nel registro, con il costo se è sbagliata. Riepilogo alla fine: cosa è stato costruito, esito dei test con l'output, scostamenti dal piano.

Restano valide le regole di sempre: non modificare né cancellare i file in `dumps\`, `save_backup\` e `tools\` (in `tools\` solo file nuovi); i test automatici usano solo cartelle temporanee; come guidare il gioco è scritto nel registro della fase 2b (`.superpowers\sdd\2026-11-28-fase2b-passaggio-automatico\progress.md`, "How to drive the real game").

## 7. Lasciato a chi costruisce

- Come ritrovare il segnale (§4.1) e come si chiamano moduli, classi e costanti.
- Nomi dei file in `predump\`.
- Testi esatti delle righe di registro e della finestra, in italiano, nello stile di quelli esistenti.
- Ordine dei task, salvo due vincoli: la ricerca del segnale viene prima del codice che lo usa; la prova del ripristino viene dopo che il dump automatico funziona.
- Se il dump debba girare in un thread: solo se la misura supera 2 s.

## 8. Rischi

| Rischio | Conseguenza | Cosa si fa |
|---|---|---|
| Il segnale non si trova o non supera i criteri | restano attesa di 45 s e regole scritte | ripieghi di §4.1, dichiarati nel riepilogo |
| Il segnale cambia con un aggiornamento del gioco | pulsante sempre spento o ripiego | "sconosciuto" porta al ripiego, mai a "sì" |
| Il ripristino rompe il mondo in memoria | carriera di test da ricaricare dallo slot | copia dei salvataggi prima di cominciare; il salvataggio dopo il ripristino si fa solo dopo le schermate di controllo |
| Il gioco tiene copie proprie di parte del blocco | ripristino incompleto fino al ricaricamento | passo 4 della prova (salva, esci, ricarica, confronta) |
| Il dump rallenta l'avvio del passaggio | qualche secondo in più | misura; thread solo se serve |
