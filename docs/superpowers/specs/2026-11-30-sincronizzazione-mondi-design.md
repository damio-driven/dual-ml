# Sincronizzazione dei due mondi — progetto

Data: 2026-11-30, aggiornato 2026-12-01 · Stato: **bozza: scelte dell'utente raccolte, prove sul gioco ancora aperte (§8)** · Sostituisce in `docs/design.md` i paragrafi 5.3, 5.4, 5.5, 5.6 e l'ordine di lavoro del §6 (fasi 3–6).

Le prove citate sono nei rapporti dell'esplorazione (`.superpowers\spike\2026-11-29-esplorazione-sync\stage-1-report.md` … `stage-8-report.md`) e in `docs/re-notes.md`, sezioni "Esplorazione sincronizzazione — …". Offset e formati stanno lì: questo documento dice cosa costruire e perché, non ripete i numeri.

## 1. Scopo

Un solo giocatore guida due club nella stessa Master League. Oggi DualML sa passare da un salvataggio all'altro in modo sicuro (fasi 1–2c). Manca tutto ciò che rende i due salvataggi **lo stesso mondo**: calendari, risultati, classifiche, rose, contratti, mercato, cambio stagione, e gli affari tra i due club.

Decisioni dell'utente (29/11/2026):

- Il prodotto si usa solo quando è completo. Niente consegne intermedie giocabili.
- Devono funzionare tutti e tre i casi: club in nazioni diverse, stessa nazione e leghe diverse, stessa lega.
- Il mercato tra i due club copre tutto: cessioni, prestiti, diritti di riscatto, contropartite.
- I due mondi nascono insieme, al giorno zero.
- Le prove sul gioco vero le esegue chi costruisce; i salvataggi attuali sono tutti di prova.

## 2. Obiettivi, non obiettivi, cose da evitare

**Obiettivi**

1. I due mondi mostrano gli stessi calendari, risultati, classifiche, rose e contratti per tutte le competizioni e tutti i club.
2. Ogni club utente si gestisce con i menu veri del gioco, nel proprio mondo; ciò che l'utente decide lì non viene mai perso.
3. Le partite di ciascun club si giocano una volta sola, nel mondo di quel club.
4. La coppia supera il cambio stagione e continua per più stagioni.
5. Gli affari tra i due club si decidono in una finestra di DualML e compaiono in entrambi i mondi.
6. L'utente non deve sapere niente di tutto questo: DualML dice in quale mondo giocare e fa il resto durante il passaggio.

**Non obiettivi**

- Più di due club.
- Notizie, premi, frecce di movimento in classifica uguali nei due mondi.
- Mostrare le offerte tra i due club nel menu trattative del gioco.
- Adottare salvataggi già avanzati o già divergenti.
- Modificare `FL_2027.exe`, i file `.cpk`, `FL27 Switcher.exe`.

**Da evitare**

- Perdere o corrompere un salvataggio. Ogni scrittura in memoria è preceduta dalla copia dell'intero blocco e dei file di salvataggio.
- Un mondo che avanza oltre una partita dell'altro club senza averne il risultato (la IA la simulerebbe).
- Un esonero o una retrocessione che avviene in un mondo solo.
- Scritture su strutture non provate sul gioco vero.

## 3. Cosa si è imparato (esplorazione del 29–30/11/2026)

Sintesi; i dettagli sono nei rapporti.

- **Alla nascita i due mondi non sono uguali.** Differiscono i calendari della lega di ciascun club utente (il gioco rimescola la lega solo nel mondo dove contiene il club utente, e mette la partita dell'utente per prima in ogni giornata), il primo turno delle coppe, e la scadenza del contratto di circa 12.000 giocatori. `docs/design.md` §5.6 su questo punto è sbagliato.
- **Il mondo diverge in fretta.** Dopo un mese: 150 KB di differenze, 700 giocatori in club diversi. Una sincronizzazione "fatto per fatto" non sarebbe mai completa.
- **Il trapianto funziona.** Copiare nella slave quasi tutto il blocco della master, tenendo della slave solo la parte "utente" (coda del blocco, formazione, lega del club B, rosa e contratti del club B), dà una slave che carica, salva, gioca. Provato su tutti e tre i casi, per 4 turni consecutivi, attraverso il cambio stagione.
- **Il ritorno funziona.** Le partite del club B giocate nella slave, le righe di classifica, i giocatori e la rosa del club B si scrivono nella master prima che la master arrivi a quella data; la master non rigioca la partita.
- **"Avanti" non si può fermare né fare a passi.** Si ferma alle partite del club utente e ad alcuni eventi. La prossima fermata si può prevedere leggendo il blocco.
- **Il trapianto con salto di data funziona** (slave al 31/08 che riceve la master al 19/09), ma il club B perde i punti di allenamento dei giorni saltati e una trattativa di rinnovo in corso.
- **Classifiche a schermo:** una copia ordinata vive fuori dal blocco e va riscritta nella slave dopo ogni trapianto, per ogni lega dei due club. Dopo il cambio stagione la copia giusta è un'altra rispetto a prima.
- **Cambio stagione:** il 30/06 il gioco offre solo `Stagione successiva`. Tutti i sorteggi della nuova stagione avvengono alla prima fermata dopo il 01/07. Nessun giocatore nuovo viene creato: gli id restano negli stessi posti.
- **Affari scritti da fuori:** acquisto, cessione, prestito in entrata e scambio reggono salvataggio, ricaricamento e partite. Il gioco offre: costo, ingaggio, anni, clausola, tre bonus, un giocatore in contropartita; prestiti di 6 mesi o 1 anno con diritto di riscatto. Non offre obbligo di riscatto né divisione dell'ingaggio. Il prezzo del diritto di riscatto non è salvato dal gioco.
- **Nessun "giù le mani":** la IA della master può vendere, comprare e rinnovare per il club B.

## 4. Approcci considerati

**A. Sincronizzazione fatto per fatto** (il progetto originale). DualML confronta i due mondi e copia i singoli fatti: un risultato, un trasferimento. Tiene tutto ciò che ogni mondo simula da sé. Scartato: i fatti da riconoscere sono troppi e molti non sono stati trovati (cartellini, infortuni, forma, classifiche marcatori); ogni fatto mancato è una divergenza che resta per sempre.

**B. La master è il mondo; la slave lo riceve.** A ogni passaggio verso la slave, DualML copia nel blocco della slave il mondo della master e conserva solo la parte utente del club B. A ogni passaggio verso la master, DualML scrive nella master le partite, la rosa e i contratti del club B. Ciò che la slave simula per gli altri club viene buttato. **Scelto dall'utente il 01/12/2026.** Motivo: è l'unico provato su tutti i casi, e una divergenza non può accumularsi perché a ogni giro il mondo viene riscritto per intero.

**C. Disfare partite già simulate.** Se un mondo ha già simulato una partita dell'altro club, cancellarla e riscriverla. Provato una volta: funziona ma le presenze si contano due volte. Scartato come metodo normale. Al suo posto, in caso di errore, si ripristina l'ultima copia (§6.6).

## 5. Come funziona

### 5.1 Chi comanda

| Cosa | Comanda |
|---|---|
| Tutto il mondo: date, calendari, sorteggi, risultati, classifiche, giocatori, contratti e mercato di tutti i club | master |
| Rosa, contratti, numeri di maglia, formazione del club B | slave |
| Partite del club B in ogni competizione (risultato, tabellino) | slave |
| Calendario della lega del club B, se diversa da quella del club A | slave, fissato alla nascita |
| Dati "utente" del club B: budget, obiettivi, contratto dell'allenatore, allenamento, tabelle per giocatore | slave |
| Affari tra i due club | DualML (§5.6) |

Conseguenze:

- Ciò che la IA della master fa al club B (cessioni, acquisti, rinnovi, formazione) viene sovrascritto a ogni ritorno dalla slave. Un giocatore che nella master risulta del club B ma non è nella rosa della slave torna al club precedente; un giocatore della rosa della slave che la master ha mandato altrove torna al club B. DualML lo scrive nel registro.
- Ciò che la slave simula per gli altri club tra due passaggi viene buttato dal trapianto.
- Lo scontro diretto tra i due club si gioca una volta sola, nella master (decisione già presa: `docs/design.md` §5.3). La slave non lo gioca: riceve il mondo della master con una data successiva alla partita.

### 5.2 Nascita della coppia

1. L'utente crea due Master League nuove con le stesse impostazioni, una per club, e le salva in due slot senza avanzare di un giorno. DualML le registra come coppia. Controlla che siano al giorno zero; altrimenti rifiuta.
2. DualML carica la slave e le scrive il mondo della master, tenendo la parte utente del club B e il calendario della lega del club B com'è nato nella slave (partita del club B per prima).
3. DualML carica la master e le scrive il calendario della lega del club B e la rosa del club B presi dalla slave.
4. Stessa lega: vale il calendario della master. Nella slave, in ogni giornata, la partita del club B viene scambiata di posto con la prima; il numero della partita resta legato alla posizione. Provato nella fase 9 (calendario dell'intera stagione controllato a schermo nei due mondi). Lo stesso metodo ("calendario della master, riordinato con il club B per primo") vale a ogni nuova stagione per tutti i casi (§5.5).
5. Dopo la nascita i due blocchi differiscono solo nella parte utente. DualML lo verifica con un confronto e si ferma se trova altro.

Le coppe: vale il sorteggio della master; il calendario giornaliero del club B nella slave viene ricostruito di conseguenza.

### 5.3 Il giro normale

DualML legge dal blocco la prossima partita non giocata di ciascun club (in ogni competizione) e la prossima fermata prevista della master.

Regola dei turni:

- **Tocca alla slave** quando la prossima partita del club B viene prima della prossima fermata della master, o lo stesso giorno. La slave avanza, gioca la partita del club B e si ferma alla fermata successiva.
- **Tocca alla master** negli altri casi. La master avanza fino a raggiungere la data della slave, senza mai superare la prossima partita non giocata del club B.
- Scontro diretto: tocca alla master; dopo la partita la slave riceve il mondo con salto di data.

A ogni passaggio (quello automatico che già esiste) DualML aggiunge:

- **Verso la master:** scrive subito nella master le partite giocate dal club B, le righe di classifica toccate e la copia della classifica fuori dal blocco. Per una partita di coppa scrive anche il passaggio del turno: la master non inserisce da sé il vincitore nel turno successivo (visto nella fase 9). Giocatori e rosa del club B si scrivono nella master solo quando la master ha raggiunto la data della slave (regola di data, §5.6): cioè come ultimo atto nella master, prima di tornare alla slave. DualML li prende dall'ultima fotografia del blocco della slave.
- **Salto di data e giocatori del club B** (scelta di chi scrive; campi classificati in `offline-1-report.md`: dalla slave il record intero, dalla master solo gli eventi a data fissa caduti nel salto): se la master si ferma oltre la data della slave non esiste una data comune. Allora per i giocatori del club B valgono dalla slave i campi decisi dall'utente (appartenenza alla rosa, contratto, ingaggio, numero di maglia, formazione) e dalla master i campi che cambiano col tempo (forma, condizione, presenze, rientri da prestito, scadenze). L'elenco esatto dei campi va fissato con una prova (§8.10).
- **Verso la slave:** scrive nella slave il mondo della master, conservando la parte utente; ricostruisce il calendario giornaliero del club B; riscrive le copie delle classifiche fuori dal blocco per le leghe dei due club. Poi salva e ricarica, e verifica che il blocco ricaricato sia quello scritto.

La data della slave va solo in avanti. Se la master si ferma più avanti della slave, la slave riceve il mondo con **salto di data**. Nei giorni saltati il club B non si allena: DualML riaccredita l'allenamento con una stima (§5.8).

La finestra di DualML dice sempre in quale mondo si gioca e perché ("Benevento gioca il 19/09: prima la slave"). Il pulsante del passaggio resta l'unico comando.

**Limite accettato:** tra un passaggio e l'altro la slave gioca la partita del club B contro un avversario che può essere rimasto indietro di qualche giorno rispetto alla master (un trasferimento, un infortunio). In estate le fermate sono quotidiane e il ritardo è minimo.

*Prova del 30/11–01/12/2026:* la regola della coppa vale anche per una partita giocata davvero (con panchina, sostituti e minuti veri) e per partite di coppa decise ai supplementari o ai rigori: la master non le rigioca e lascia vuoto il posto nel turno successivo; DualML ce lo scrive e il gioco lo tiene. Chi passa il turno si ricava dai gol (tempi regolamentari più supplementari), poi dai rigori.

### 5.4 Protezioni del giro

- **Master oltre una partita del club B.** DualML blocca l'avviso "avanza" nella master quando la prossima fermata prevista supera la prossima partita del club B. Se succede lo stesso (fermata prevista male, utente che ignora l'avviso), DualML lo rileva alla lettura successiva, lo dice in chiaro e propone il ripristino dell'ultima copia della coppia. Non tenta di disfare la partita.
- **Fine stagione.** Il club B deve arrivare alla valutazione di fine stagione con la sua classifica vera in entrambi i mondi. Nella prova la slave lasciata sola è stata esonerata il 28/06 con una classifica che nella master non esisteva. Da maggio in poi DualML non lascia avanzare un mondo se l'altro ha partite della stessa lega non ancora ricevute.
- **Verifica dopo ogni scrittura:** rilettura, salvataggio, ricaricamento, confronto. Differenze attese (puntatore, pochi byte che il gioco riscrive al caricamento) sono elencate nella mappa; ogni altra differenza ferma il giro e propone il ripristino.

### 5.5 Cambio stagione

1. Entro il 30/06 i due mondi sono allineati: tutte le partite del club B nella master, rosa del club B nella master.
2. La master arriva al 30/06, preme `Stagione successiva` e avanza alla prima fermata. Lì nascono i sorteggi della nuova stagione.
3. La slave arriva al 30/06 e preme anch'essa `Stagione successiva`: così tiene incassi di fine stagione, nuovo monte ingaggi e obiettivo del club B. Poi riceve il mondo della master.
4. DualML riscrive nella slave la copia della classifica della nuova stagione (non quella della stagione finita).
5. Per la lega del club B vale il calendario nuovo della master, riordinato nella slave con la partita del club B per prima (metodo della stessa lega, §5.2 punto 4). Non si usa il sorteggio fatto dalla slave: la slave può aver promosso o retrocesso club diversi da quelli della master (visto nella fase 7).
6. In luglio e agosto si procede giorno per giorno con la regola normale.

Promozioni e retrocessioni possono cambiare il caso (da leghe diverse a stessa lega e viceversa): la regola del calendario si applica al caso della nuova stagione.

### 5.6 Affari tra i due club

Nella finestra di DualML. Provato nella fase 8 dell'esplorazione: cessione nei due versi, scambio con conguaglio, prestito nei due versi, diritto di riscatto esercitato da fuori, fine di un prestito di 6 mesi. I giocatori scambiati hanno giocato nei due mondi. L'elenco minimo delle scritture per formula e per mondo è in `stage-8-report.md`.

- Dal mondo attivo si prepara un'offerta per un giocatore dell'altro club. Formule: cessione definitiva (costo, ingaggio, anni), scambio (un giocatore per parte più conguaglio), prestito di 6 mesi o 1 anno, con o senza diritto di riscatto.
- **Risposta:** impostazione "Risposta immediata agli affari tra i due club", accesa o spenta (deciso dall'utente; sostituisce l'attesa obbligata di `docs/design.md` §5.5). Accesa: l'utente risponde subito dalla finestra di DualML, per conto dell'altro club. Spenta: l'offerta resta in attesa finché non diventa attivo il mondo dell'altro club; lì l'utente accetta, rifiuta o rilancia.
- **Data e mercato** (deciso dall'utente): l'affare vale alla data della master nel momento in cui viene accettato; quella è la data d'ingresso e l'inizio del prestito. Si può accettare solo a mercato aperto in quel momento. Un'offerta in attesa alla chiusura decade; DualML avvisa il giorno prima.
- DualML scrive solo nel mondo caricato: l'affare chiuso compare subito in quello, e nell'altro al passaggio successivo.
- **Il giocatore porta con sé ciò che ha maturato** (requisito dell'utente: "non è solo uno scambio di nome"). Crescita, allenamento, forma, condizione, statistiche: tutto ciò che il mondo di partenza tiene per quel giocatore, nel record e nelle tabelle utente, va portato nel mondo d'arrivo. Dove sta la crescita non è ancora noto (i primi 192 byte del record non cambiano mai in 13 mesi): prova §8.17.
- A trattativa chiusa DualML scrive l'affare nella master (entrambi i club) e nella parte utente della slave (tabelle per giocatore, stato, formazione, numero di maglia), e muove i due budget.
- Valgono le finestre di mercato del gioco.
- **Diritto di riscatto:** il prezzo lo tiene DualML nei propri dati. Prima della fine del prestito DualML chiede, nel mondo del club che ha il giocatore, se esercitarlo; se sì trasforma il prestito in cessione nei due mondi. Nel gioco il diritto di riscatto dell'utente non ha prodotto alcuna domanda: non ci si appoggia a quello.
- Esercitare il riscatto richiede anche di togliere al giocatore il segno "in prestito"; senza, sparisce dalla schermata contratti.
- **Fine prestito:** il gioco riporta da sé il giocatore al proprietario (01/01 o 01/07) in entrambi i mondi e sistema da sé le tabelle utente (visto per il 01/01). DualML controlla che sia avvenuto.
- **Regola di data:** i giocatori del club B si copiano nella master solo quando i due mondi sono alla stessa data. Copiati prima, portano nella master fatti futuri (visto: un rientro da prestito).
- Storico trasferimenti, registro dei movimenti e notizie del gioco non vengono scritti: l'affare compare in rosa, contratti e budget, non nelle notizie.
- Un affare concluso dall'utente nel menu del gioco con l'altro suo club (per il quale risponde la IA) resta valido e viene copiato nell'altro mondo (decisione già presa).
- Obbligo di riscatto e divisione dell'ingaggio: il gioco non li ha. Fuori dalla prima versione (deciso dall'utente); funzione futura (§11).
- **Stesso giocatore di un terzo club preso da entrambi i club** (deciso dall'utente): vince il club A; l'acquisto del club B viene annullato con rimborso e scritto nel registro. In più DualML ricorda gli acquisti fatti in un mondo e avvisa quando l'utente gioca nell'altro ("Il giocatore X è già stato preso dal club A"); non può bloccare il menu del gioco.

*Prova del 30/11–01/12/2026:* un acquisto del club B da un club IA, fatto nel menu della slave, è stato portato nella master. Oltre a giocatori e rosa del club B, va tolto il giocatore dalla rosa del club IA (numero di maglia, conteggio, schieramento); senza, il giocatore resta in due rose. Il gioco sposta il giocatore solo al cambio di giorno dopo l'accettazione.

### 5.7 Classifiche e statistiche fuori dal blocco

Deciso dall'utente: nella slave devono essere giuste **tutte** le competizioni subito dopo ogni passaggio, non solo quelle dei due club.

- La zona fuori dal blocco ha un blocco fisso per competizione (codice e anno in testa; dentro: classifica, classifica precedente, marcatori, assist). Struttura in `offline-1-report.md`.
- A ogni passaggio verso la slave DualML copia tutti i blocchi dalla master, byte per byte, senza riordinare. Così l'ordine tra squadre a pari punti (che il gioco calcola con la regola di ogni paese) e le classifiche marcatori sono quelli della master.
- Per farlo DualML fotografa quella zona della master a ogni passaggio, insieme al blocco.
- Statistiche "all time" (gol, assist, presenze di carriera): l'utente le vuole sincronizzate. Va prima verificato se il gioco le tiene e dove (§8.19). Se non le tiene: funzione futura (§11).

*Prova del 30/11–01/12/2026:* la copia di un blocco intero (fase campionato dell'Europa League) da un altro mondo compare subito e resta dopo salvataggio e ricaricamento. Il gioco però ricostruisce quella classifica a ogni giornata europea dai dati dei club, non dal blocco: le partite del club B scritte da fuori nella master non vi entrano. Nella master vanno corretti anche i dati europei dei club (§8.13, §8.22).

### 5.8 Allenamento nei giorni saltati

Deciso dall'utente: DualML riaccredita, con una stima che tenga conto dell'età.

- Per ogni giocatore del club B: punti al giorno presi negli ultimi 30 giorni vissuti davvero nella slave. L'età è già dentro quel ritmo (un giovane cresce più in fretta).
- Nei giorni saltati: ritmo × giorni.
- Giocatore con meno di 7 giorni di storia: media dei compagni della stessa fascia d'età.
- Mai più del massimo che quel giocatore ha preso in un giorno vero.
- Ogni riaccredito va nel registro ("Club B: riaccreditati 12 giorni di allenamento").

### 5.9 Amichevoli del club B

Deciso dall'utente: vanno conservate, "o almeno proviamoci". Il gioco tiene l'amichevole del club utente nello stesso record partita in entrambi i mondi, quindi dopo il trapianto la slave ha quella del club A e perde la propria con la relativa fermata. DualML tiene da parte le amichevoli del club B e le rimette nella slave dopo ogni trapianto estivo; non le manda alla master. Prova §8.18. Se la prova fallisce, si torna dall'utente.

### 5.10 Allenatore che perde o lascia un club

Deciso dall'utente: la coppia resta legata ai due club scelti alla nascita.

- Offerta di lavoro (altro club o nazionale): DualML avvisa prima della risposta: "Se accetti, la coppia finisce."
- Esonero o cambio di club rilevato: DualML propone il ripristino dell'ultima copia della coppia. Se l'utente rifiuta, la coppia finisce; i due salvataggi restano carriere normali separate.
- Cambio di club con la coppia che continua: funzione futura (§11).

### 5.11 Trattative del gioco aperte al momento del passaggio

Deciso dall'utente: DualML avvisa e lascia decidere. Prima del passaggio, se trova trattative aperte nei menu del gioco (offerta a un club IA, rinnovo, offerta ricevuta): "N trattative aperte possono andare perse. Passo lo stesso?" Se la prova §8.14 mostra che nel passaggio senza salto non si perde niente, l'avviso compare solo nei salti di data.

*Prova del 30/11–01/12/2026:* un'offerta a un club IA, un rinnovo e un'offerta ricevuta sono rimasti in attesa nel passaggio senza salto e anche con un salto di 11 giorni; poi il gioco ha risposto normalmente. Non provati: una trattativa che scade nei giorni saltati, una richiesta di prestito, un precontratto.

### 5.12 Difetti noti che restano

- Frecce di movimento in classifica, notizie di mercato, premi: propri di ciascun mondo.
- Gli affari scritti da DualML non compaiono nelle notizie del gioco.
- Offerte di lavoro all'allenatore, convocazioni, cambi di allenatore IA: valgono quelli della master per il mondo, quelli della slave per l'allenatore del club B.

## 6. Parti da costruire

Ogni parte ha una responsabilità sola e si prova con blocchi salvati su file, senza il gioco. Le parti 1–3 e 5 non dipendono dalla finestra.

1. **Mappa e lettura del mondo.** Estende la mappa del blocco con nomi per: record giocatore, record club, calendario per giornate, record partita, liste d'ordine delle leghe, coda utente e sue tabelle, calendario giornaliero, agenda. Legge: data, prossima partita di un club, prossima fermata prevista, rosa di un club, classifica di una lega.
2. **Trapianto.** Funzione pura: (blocco master, blocco slave, regole) → elenco di scritture per la slave. Varianti: nascita, giro, giro con salto di data, dopo il cambio stagione.
3. **Ritorno del club B.** Funzione pura: (blocco slave, blocco master) → elenco di scritture per la master: partite, classifiche, giocatori, rosa, annullamento delle mosse IA sul club B.
4. **Dati fuori dal blocco.** Fotografa la zona delle classifiche della master e la riscrive nella slave per tutte le competizioni (§5.7). È la sola scrittura fuori dal blocco; ha le stesse protezioni (copia prima, verifica dopo).
5. **Turni.** Decide quale mondo gioca e se un avanzamento è sicuro; rileva il superamento.
6. **Nascita della coppia.** Registrazione, controlli, le due scritture, verifica.
7. **Cambio stagione.** La sequenza di §5.5.
8. **Affari tra i due club.** Stato delle trattative su disco, finestra, scritture per formula, scadenze dei prestiti e dei diritti di riscatto.
9. **Integrazione nel passaggio automatico e nella finestra.** Il passaggio esistente chiama 2–4 nel punto in cui oggi ripristina il blocco; la finestra mostra turno, motivo, registro.
10. **Ripristino.** Le 10 versioni a rotazione diventano versioni della **coppia** (due salvataggi più i dati di DualML), ripristinabili insieme.

Le scritture passano tutte da `dualml/blockwrite.py`, come oggi.

### Ordine e lavoro in parallelo

- Prima: 1.
- Poi in parallelo: 2, 3, 4, 5.
- Poi: 6 e 9 (dà il giro completo). Poi 10.
- In parallelo da quando 2 e 3 esistono: 7 e 8.
- Le prove sul gioco vero sono una alla volta (un solo gioco): una per ciascuna delle tappe "giro completo", "cambio stagione", "affari", e alla fine una stagione intera con cambio stagione per ciascuno dei tre casi.

## 7. Sicurezza

- Prima di ogni scrittura: copia dell'intero blocco su file e versione della coppia.
- Ogni scrittura verifica il valore atteso prima di scrivere e rilegge dopo.
- Scritture solo con il menu della Master League pronto (segnale del menu della fase 2c).
- Se una verifica fallisce: nessun altro passo, messaggio in chiaro, proposta di ripristino. Mai un tentativo di riparazione automatica.

## 8. Rischi e cose ancora da provare

1. **Stessa lega:** nascita e 6 turni provati nella fase 9. Resta da provare il calendario riordinato a una nuova stagione.
2. **Scontro diretto:** provato nella fase 9 (salto di 12 giorni, risultato della master visibile nella slave, presenze contate una volta). Persi dal club B circa 3 KB di dati utente dei giorni saltati.
3. **Salto di data in un giro reale:** avvenuto nella fase 9 (3 giorni; la slave può anche avere fermate che la master non ha). Il giro è proseguito per altri 5 turni.
4. **Cartellini, squalifiche, infortuni** del club B: non trovati. Se stanno nei record giocatore passano già con il ritorno del club B; se stanno altrove, nella master il club B potrebbe schierare uno squalificato (solo nello scontro diretto conta davvero).
    - *Prova sul gioco del 30/11–01/12/2026 (in parte chiuso):* in una partita giocata davvero un cartellino giallo è finito nel record del giocatore, non nel tabellino della partita. Quindi, per un giocatore del club B, viaggia già con i suoi dati. Squalifiche e infortuni non visti. Dettagli: `docs\sync-reference.md` §2.1 e §7 punto 23.
5. **Trovare la copia giusta della classifica** fuori dal blocco in modo generale, dopo il cambio stagione. *Prova del 02/12/2026:* con la slave che salta il proprio cambio stagione (caso T3), i blocchi della nuova stagione nella slave non ci sono e le posizioni vengono occupate da altri blocchi durante la sua estate: la copia posizione per posizione non basta; servono riposizionamento e voce nell'elenco. *Prova del 02/12/2026:* la copia delle classifiche dalla master nella slave, blocco per blocco nella stessa posizione (111 blocchi, coppia alla stessa data il 23/06), è comparsa subito nella slave (classifica e marcatori della master) ed è rimasta dopo salvataggio e ricaricamento. Dopo una giornata giocata sopra la copia e dopo il cambio stagione: visto, vedi le prove del 02/12 (sera) e del 03/12 più sotto.
    - *Prova del 01-02/12/2026:* al cambio stagione ogni mondo (master e slave, ciascuno col proprio cambio) tiene i blocchi della stagione finita e ne aggiunge uno nuovo per ogni competizione, nella stessa posizione in tutti i mondi visti (Serie A 2027 al blocco 128); l'elenco in testa alla zona ha due posti di stagione per competizione e il gioco riempie il secondo. La schermata mostra subito la stagione nuova, vuota fino alla prima giornata. Regola proposta per la copia: blocco per blocco nella stessa posizione, solo se la slave ha lo stesso codice e lo stesso anno (o la posizione libera), mai in base al campo «tipo» che oggi il prodotto usa come validità. Dettagli: `stage-12-report.md` §2, §3.4, §3.5.
    - *Prova del 02/12/2026 (sera):* dopo un trapianto alla stessa data i dati statistici dei club sono già quelli della master; la copia delle classifiche serve a mostrare nella slave la classifica, i marcatori e gli assist della master. Dopo una giornata giocata sopra la copia la slave è andata avanti dai valori copiati, senza crash (visto).
    - *Prova del 03/12/2026:* la copia regge anche al cambio stagione T1 (nuovi blocchi nelle stesse posizioni in entrambi i mondi, 23 blocchi da copiare e 163 uguali) e dopo la prima giornata (80 da copiare); giocando ancora una giornata la slave va avanti senza crash e ogni riga è uguale ai dati del club (visto una volta).
6. **Mosse IA sul club B nella master:** viste nella fase 8 (un acquisto, 19 rinnovi, giocatori messi in lista). L'annullamento di un acquisto è provato una volta: va sistemata anche la rosa del club di provenienza. Una cessione o un prestito fatti dalla IA non sono mai avvenuti: annullamento non provato.
    - *Prova sul gioco del 30/11–01/12/2026 (ancora aperto):* per la prima volta la IA della master ha ceduto un giocatore del club B a un club IA. Il gioco scrive la cessione a metà: prima il giocatore, poi le rose al cambio di giorno. Copiare i giocatori del club B proprio in quel momento richiede attenzione: nella prova una master ripresa da una fotografia di quel momento ha poi messo il giocatore due volte nella rosa del club IA. Serve una prova apposita (§8.23). Dettagli: `docs\sync-reference.md` §7 punti 31 e 51.
    - *Prova del 03/12/2026 (sessione 19, col prodotto; base messa dallo strumento, vedi §8.37):* annullate sul gioco tre mosse (due arrivi, una partenza) con la master alla data della slave; controllo pulito. Ma la master può superare la data della slave senza fermarsi: allora il programma si ferma (`ai_move_jump`) e la coppia non va avanti (difetto D2, aperto).
7. **Nazioni con stagione su date diverse** (Brasile, Argentina, MLS: sorteggio il 01/01): non provate come lega di un club utente.
8. **Fine prestito al 30/06** tra i due club: provata solo la fine al 31/12.
    - *Prova del 03/12/2026:* con T1 (ogni mondo fa il suo cambio stagione) entrambi i giochi chiudono da soli i prestiti tra i due club, nei due sensi e in tutti e due i mondi: il giocatore torna al proprietario e nella slave le righe utente di chi era in prestito vengono tolte. Visto nei dati, non a schermo, una volta. Resta solo il contratto di un giocatore, diverso nei due mondi, che il trapianto T1 riscrive con quello della master. DualML non deve scrivere nulla. Non provato il caso della slave che salta il proprio cambio (T3).
    - *Prova del 03/12/2026 (fase 18):* anche la fine al 31/12 di un prestito dal club B al club A è stata provata (due prestiti di 6 mesi, righe del giocatore copiate dalla slave): il 01/01 entrambi i giochi riportano il giocatore al club B da soli. Nella master, che ha il giocatore in prestito, le righe utente vengono tolte; nella slave, che è la proprietaria, restano. DualML non scrive nulla. Visto una volta, nei dati e a schermo.
9. **Più stagioni di fila:** provata una stagione e l'inizio della seconda.
10. **Campi dei giocatori del club B in un salto di data:** quali cambiano col tempo e quali per decisione dell'utente (§5.3).
11. **Segnale "menu pronto" in tutta la stagione:** verificato solo tra il 23/09 e il 03/10. Va verificato al giorno zero, in precampionato, a mercato aperto, nell'ultimo giorno di mercato, a fine stagione. Se non regge, la scrittura è bloccata proprio alla nascita e in estate: va corretto prima delle parti 6, 7 e 9.
    - *Prova sul gioco del 30/11–01/12/2026 (chiuso per queste date):* il segnale regge al giorno zero, in precampionato, a mercato aperto, a ogni ora dell'ultimo giorno di mercato, in autunno, a gennaio, a fine stagione, il 30/06, al cambio stagione, il 01/07 e a luglio, nella master e nella slave. Non compare mai su altre schermate. Dettagli: `docs\sync-reference.md` §5.
12. **Partita giocata davvero** (non saltata): tutte le prove hanno usato `Salta l'incontro`. Va provato il ritorno nella master di una partita giocata, con sostituzioni, e di una partita di coppa decisa ai supplementari o ai rigori (chi passa il turno nella master).
    - *Prova sul gioco del 30/11–01/12/2026 (in parte chiuso):* una partita giocata davvero nella slave, con una sostituzione, torna nella master come una saltata: porta panchina, sostituti e minuti veri, e la master non la rigioca. Anche le partite di coppa decise ai supplementari o ai rigori tornano bene: chi passa il turno si ricava dai gol, poi dai rigori, e DualML lo scrive nel turno successivo. Restano aperti: una partita del club utente decisa ai rigori (§8.24); le schermate della master dopo il ritorno, non guardate. Dettagli: `docs\sync-reference.md` §2.3, §4.f, §5.
13. **Competizioni con classifica diverse dalla lega** (fase campionato europea): le righe di classifica del club B per quella competizione e la relativa copia fuori dal blocco non sono mai state scritte nella master. Senza, i sorteggi della master del 10/12 e 12/12 userebbero una classifica sbagliata.
    - *Prova sul gioco del 30/11–01/12/2026 (in parte chiuso):* il gioco ricostruisce la classifica europea a ogni giornata europea dai dati dei club, non dalla copia fuori dal blocco. Le partite del club B scritte da fuori nella master non vi entrano, né per il club B né per i suoi avversari. Per i club che hanno lo spazio per quella competizione basterebbe ricalcolarlo (da provare); per i club senza, come il club B nella prova, non si sa dove il gioco tenga i dati (§8.22). La copia del blocco intero nella slave funziona. I sorteggi del 10/12 e 12/12 non sono stati raggiunti. Dettagli: `docs\sync-reference.md` §3, §4.f e §7 punto 26.
14. **Trattative dell'utente in corso al momento del passaggio** (offerta a un club IA, rinnovo, precontratto): un rinnovo in corso è stato annullato da un salto di data; gli altri casi non sono provati.
    - *Prova sul gioco del 30/11–01/12/2026 (chiuso per tre casi):* un'offerta a un club IA, un rinnovo e un'offerta ricevuta restano in attesa dopo un passaggio senza salto e dopo un salto di 11 giorni; poi il gioco risponde normalmente. Il rinnovo annullato di prima era un salto dall'ultimo giorno di mercato con un blocco del gioco. Non provati: una trattativa che scade nei giorni saltati, una richiesta di prestito, un precontratto. Dettagli: `docs\sync-reference.md` §5 e §7 punto 33.
    - *Prova del 03/12/2026 (fase 18):* viste a gennaio le schermate della richiesta di prestito e dell'offerta di trasferimento (vedi §8.35); non è stata mandata nessuna richiesta, quindi una richiesta di prestito in corso al passaggio resta non provata.
15. **Affari del club B con club IA, dalla slave alla master:** nella master vanno sistemati anche rosa, numeri e schieramento del club IA. È lo specchio dell'annullamento provato nella fase 8; questo verso non è mai stato fatto girare.
    - *Prova sul gioco del 30/11–01/12/2026 (chiuso per un acquisto):* un acquisto del club B da un club IA, fatto nella slave, è stato portato nella master togliendo il giocatore dalla rosa del club IA. Rosa, numeri e conteggio del club IA sono poi uguali a quelli della slave; lo schieramento lo sceglie la IA. Fatto una volta. Non provata: una cessione del club B a un club IA. Dettagli: `docs\sync-reference.md` §4.f e §7 punto 32.
16. **Passaggio nell'ultimo giorno di mercato** alla stessa data ma a ore diverse.
17. **Crescita che viaggia col giocatore:** trovare dove il gioco tiene la crescita di un giocatore di un club utente; un giocatore cresciuto nel club A e ceduto al club B deve mostrare gli stessi valori a schermo nei due mondi. Caso inverso: cosa resta della crescita quando un giocatore di un club utente va a un club IA.
    - *Analisi sui dump del 30/11/2026 (non ancora vista a schermo):* la crescita sta soprattutto nel record del giocatore (`+0x14C`–`+0x167`, 25 abilità da 7 bit), che viaggia già con lui in ogni affare e trapianto. Non viaggiano le righe utente (`0x16BF720`, `0x16E8E58`, `0x16EE864`): con la ricetta della fase 8 il giocatore ceduto mostra il valore complessivo e lo storico di un altro giocatore fino al 1° del mese. Correzione proposta e controlli a schermo: `docs\sync-reference.md` §8 e `offline-2-report.md` §6–§7. Ceduto a un club IA: tiene le abilità del momento, perde le righe utente.
    - *Prova sul gioco del 01/12/2026 (chiuso per i due club dell'utente):* i valori a schermo stanno nel blocco del giocatore **precedente** (`P(s−1)+0x14F…`), insieme all'età; il trapianto li porta già, ma il ritorno del club B nella master copia il blocco sbagliato: senza correzione la crescita fatta nel club B si perde al passaggio successivo (visto a schermo). Con l'unità corretta e con le righe utente del giocatore (non quelle di un altro) un giocatore cresciuto nel club A, ceduto al club B e cresciuto ancora lì mostra gli stessi valori nei due mondi (visto). La crescita viene dalle partite giocate: un giocatore che non gioca non cresce. Ceduto a un club IA: tiene i valori del momento della cessione e perde tutto il lato utente; dal 01/01 successivo cresce o cala come gli altri giocatori IA della sua età, partendo dai valori che aveva (visto una volta). Dettagli: `docs\sync-reference.md` §1.2, §1.9.3, §2.1, §4.f, §4.i.
    - *Prova del 01-02/12/2026:* l'unità corretta, nel codice del prodotto (ramo `sync-integrazione`), girata sul gioco: i giocatori del club B hanno nella master i valori della slave e il giocatore successivo della master tiene i propri (visto); il blocco è identico a quello della correzione dello spike (8 ritorni su 8).
18. **Amichevoli del club B** rimesse nella slave dopo un trapianto estivo (§5.9).
19. **Statistiche di carriera ("all time"):** il gioco le tiene? Dove?
    - *Prova del 01/12/2026 (in parte):* il gioco mostra solo le statistiche della stagione in corso, per competizione e in totale. Per il club dell'utente tiene anche la stagione precedente e il totale nel club (`0x1675168`), ma nessuna schermata trovata li mostra; statistiche di carriera su più club non trovate. Dettagli: `stage-11-report.md` §6b.
20. **Zona delle classifiche al cambio stagione della master:** mai fotografata. Servono fotografie della master al 30/06, 01/07, prima fermata successiva e dopo la prima giornata nuova; di una slave dopo il proprio cambio stagione e dopo il trapianto. *Prova del 02/12/2026:* coppia della stessa lega (Roma/Cagliari) sincronizzata fino al 23/06; la slave è stata esonerata il 28/06 (Cagliari ultimo con 15 punti), come la coppia B. Fatto il trapianto da una master oltre il cambio in una copia della slave del 23/06 (caso T3): il calendario nuovo è identico nei due mondi, ma la slave mostra le classifiche vecchie e dopo la prima giornata riordina quella della stagione finita. La slave dopo il proprio cambio (T1): vista il 03/12/2026, vedi sotto. *Prova del 02/12/2026:* resta da vedere: anche con il Cagliari decimo nella classifica, nei dati del club e nelle partite, la slave è stata esonerata il 28/06 (due prove).
    - *Prova del 01-02/12/2026:* fatte le fotografie della master (30/06, 01/07, prima fermata, dopo la prima giornata) e di una slave dopo il proprio cambio stagione. Non fatta la slave dopo il trapianto da una master oltre il cambio: nella coppia di prova la slave è stata esonerata il 28/06 (club B ultimo con 7 punti).
    - *Prova del 03/12/2026:* la slave dopo il proprio cambio (T1) è stata vista, con una coppia della stessa lega in cui il club B non era ultimo. Ciascun mondo fa il suo cambio stagione: retrocedono le stesse squadre, le nuove classifiche stanno nelle stesse posizioni. I calendari nuovi sono diversi nei due mondi (380 partite diverse); il trapianto porta nella slave quello della master. La copia delle classifiche dopo T1 e dopo la prima giornata regge, anche giocando la giornata dopo. Visto una volta, per una coppia della stessa lega.
21. **Cartellini, squalifiche, infortuni:** in 13 mesi di partite tutte simulate o saltate nessun campo si comporta come tale. Serve una partita giocata davvero con un cartellino a schermo, fotografata prima e dopo, e la schermata "Assenti dalla competizione".
    - *Prova sul gioco del 30/11–01/12/2026 (in parte chiuso):* una partita giocata davvero con un cartellino a schermo è stata fotografata prima e dopo: il cartellino sta nel record del giocatore (vedi §8.4). Restano da vedere squalifiche, infortuni e la schermata "Assenti dalla competizione". Dettagli: `docs\sync-reference.md` §2.1 e §7 punto 23.
22. **Statistiche europee dei club senza spazio per la competizione:** nella fase campionato dell'Europa League 12 club su 36, tra cui il club B della prova, non hanno lo spazio dove il gioco tiene punti e partite di quella competizione. Il gioco ricostruisce comunque la loro riga in classifica: i dati stanno altrove, non ancora trovati. Servono per contare nella master le partite europee del club B scritte da fuori (§8.13).
23. **La IA della master vende un giocatore del club B:** visto una volta (§8.6). Serve una prova apposita: cosa scrivere nei due mondi, e quando copiare i giocatori del club B senza prendere una cessione scritta a metà. *Prova del 02/12/2026:* in gennaio la IA della master ha comprato, preso in prestito e venduto giocatori del club B (tre movimenti); annullati alla data della slave prima del ritorno. Nelle rose del gioco il numero del giocatore è nei due byte bassi della voce.
    - *Prova del 01-02/12/2026:* vista: alla fermata del 17/01 la IA della master ha ceduto un giocatore del club B all'Heart of Midlothian, scrivendo scheda e rose tutte insieme pochi secondi dopo il cambio di data. Annullata nella master alla data della slave con la regola della slave (giocatore di nuovo nel club B, tolto dal club IA): il club IA ha giocato le tre partite successive senza di lui e non l'ha ripreso. Va fatto prima del trapianto, altrimenti la slave perde il giocatore. Una cessione scritta a metà non si è ripresentata.
24. **Partita di coppa del club utente decisa ai rigori:** mai riportata nella master. I rigori sono stati visti solo in partite di altri club scritte da fuori (§8.12).
25. **La simulazione delle partite non si ripete:** lo stesso salvataggio, fatto avanzare più volte, ha dato risultati diversi. Un ripristino seguito da un nuovo avanzamento non ridà le stesse partite. Da dove venga la differenza non è noto. Dettagli: `docs\sync-reference.md` §7 punto 53.
26. **Buco nel turno di coppa = blocco del gioco.** Una partita di coppa del club B scritta da fuori senza il passaggio del turno (anche persa) lascia vuoto un lato della partita successiva; il giorno di quella partita il gioco si chiude con un errore (visto 4 volte su 4 nella slave; la master aveva lo stesso buco ed è stata corretta prima). Scritto il vincitore, il gioco prosegue. Il passaggio del turno va scritto sempre, e DualML deve controllare i buchi prima di ogni avanzamento.
27. **Calendario giornaliero dopo il 01/01.** Il gioco lo tiene per stagione, non per anno: la ricostruzione di oggi (anni Y e Y+1) cancella dopo il 01/01 le voci di agosto-dicembre. Nessun effetto visto; da correggere.
28. **Esonero di fine stagione.** Un club B che finisce ultimo viene esonerato il 28/06 anche in una coppia della stessa lega. DualML deve avvisare per tempo (da maggio) e, se succede, proporre il ripristino della copia della coppia prima del 28/06 e il passaggio di stagione dal mondo della master (T3). *Prova del 02/12/2026:* l'esonero non dipende dalla classifica mostrata né dai dati delle partite: riscrivendo tutto con il Cagliari decimo l'allenatore è stato esonerato lo stesso, e la scheda «Risultati e rosa» dell'allenatore ha continuato a dire «Serie A TIM 20°». Il risultato di stagione è conservato altrove (non trovato). Una coppia con il club B ultimo non si salva sistemando le classifiche: restano il ripristino della copia prima del 28/06 con il cambio di stagione dalla master (T3) o giocare le partite del club B. *Analisi del 02/12/2026 (senza gioco):* trovato nei dump dove il gioco conserva il risultato di stagione dell'allenatore (la posizione finale in campionato, scritta il giorno dopo l'ultima giornata). DualML può leggerlo per avvisare prima del 28/06. La prova sul gioco che l'esonero dipenda da quel dato non è stata fatta (fermata prima della prima scrittura): fatta poi, vedi sotto.
    - *Prova del 02/12/2026 (sera):* la scheda «Risultati e rosa» legge il byte del risultato di stagione (scritto 10°, la scheda mostra 10°, anche dopo salvataggio e ricaricamento), ma l'esonero del 28/06 no: con quel byte a 10°, e anche con vittorie e sconfitte dell'allenatore riscritte da decimo posto, l'allenatore è stato esonerato lo stesso. DualML può solo avvisare prima del 28/06; la coppia con il club B ultimo si salva solo con il ripristino della copia (T3) o giocando le partite.
    - *Prova del 03/12/2026:* con il Cagliari portato a metà classifica **prima dell'ultima giornata** in entrambi i mondi, il gioco ha scritto 11° a fine campionato e l'allenatore **non** è stato esonerato (visto una volta). Le stesse riscritture fatte dopo la fine del campionato non sono bastate in nessuna prova. Il giudizio arriva con un filmato della dirigenza il 26/06; l'obiettivo della stagione dopo è un piazzamento (per il Cagliari «almeno 6°»). Non è stato trovato nessun campo che conservi il giudizio né l'obiettivo. DualML deve avvisare prima dell'ultima giornata, non dopo.
29. **Accordi in sospeso della slave al cambio stagione.** Gli accordi presi nel mondo della slave (svincoli concordati, cessioni) restano nella parte utente e il gioco li esegue il giorno dopo il trapianto, contro il mondo della master: vanno annullati o riportati anche nella master.
    - *Prova del 03/12/2026 (T1):* con il cambio stagione fatto dalla slave stessa gli accordi in sospeso partono il 01/07, al suo cambio: quattro giocatori sono usciti dalla slave mentre la IA della master li aveva rinnovati tutti. Il trapianto riporta i record della master (i giocatori tornano nella rosa del club B) ma le righe utente della slave per loro erano già azzerate. Non risolto.
30. **Prestito che finisce il 30/06.** La master riporta da sé il giocatore al proprietario; se la slave salta il proprio cambio, le sue tabelle utente restano quelle del prestito e DualML deve chiudere il prestito anche lì. *Visto il 03/12/2026 per il caso T1:* niente da scrivere, vedi §8.8.
31. **Ultimo giorno di mercato a ore diverse.** Con i due mondi al 31/01 ma a ore diverse (slave 11 ore alla chiusura, master 9), il trapianto alla stessa data lascia alla slave la sua ora e le sue fermate orarie (visto il 02/12/2026). Un affare scritto lì cade nella finestra in entrambi i mondi; la slave vive però più ore di mercato della master. DualML deve decidere se allineare l'ora (copiando lo stato del tempo) o lasciarla.
32. **Rosa del club B dopo l'estate.** Nella slave gli accordi in sospeso partono al suo cambio di stagione e un'offerta con la clausola pagata per intero non si può rifiutare; nella master l'IA compra e vende (*prova del 03/12/2026*, visto una volta). Con movimenti in entrambi i mondi la funzione di ritorno rifiuta i giocatori passati di club, e lo strumento che annulla le mosse della IA scambia una partenza della slave per un arrivo nella master (provato solo a secco). Serve una regola per la rosa del club B dopo l'estate.
33. **Prestito dal club B al club A: righe utente nella master.** Nella prova del 03/12/2026 le righe utente del giocatore non si sono potute scrivere nella master: l'acquisto scritto da DualML non gli dà la riga nella tabella di sviluppo. Il prestito si è chiuso comunque da solo il 30/06 (§8.8). Resta aperto.
    - *Prova del 03/12/2026 (fase 18):* risolto per il prestito. Con le righe del giocatore copiate dalla slave nella master (strumento di spike `pwrows.py`) le schermate del giocatore nella master (pagine 2, 5, 8 e 9) sono uguali a quelle che aveva nella slave. Una differenza: le barre dei progressi dell'allenamento nella pagina 2 si vedono nella slave e non nella master (causa non seguita). Visto una volta, con due giocatori. Il trasferimento definitivo dal club B al club A con le righe proprie non è stato fatto: la stessa copia è solo prevista (§8.36).
    - *Analisi senza gioco del 03/12/2026 (`offline-4-report.md`; dai dump, «inferito» dove detto):* ogni barra delle pagine 2/9 e 3/9 è uno dei 29 contatori di allenamento della riga di sviluppo (`0x16BF720 +0x30…+0x69`), disegnato come contatore modulo 10000 (50 barre di 3 giocatori entro 0,7 px). Nella master i contatori del giocatore in prestito sono uguali a quelli della slave e lo fanno crescere (Mannini, Pierozzi, Pisilli): i dati ci sono. Anche la pagina 3/9 non ha le barre nella master. Le barre mancanti sono **solo una questione di schermata (inferito, con forza)**; se il gioco le nasconda per un giocatore in prestito: non noto (prova P-7, prima solo guardare).
34. **Affari tra i due club: i cinque termini del trasferimento.** Costo di rescissione, bonus presenze, bonus vittoria, zero gol subiti e solidarietà. *Prova del 03/12/2026 (fase 18):* non stanno nel blocco della Master League, né nella zona delle classifiche: il gioco li tiene in strutture fuori dal blocco, legate al giocatore, che il salvataggio conserva (dopo salvataggio e ricaricamento ci sono ancora, e «La mia squadra» li mostra). Visto una volta, con un solo acquisto del gioco. DualML per ora non li può scrivere: restano «non ancora provato sul gioco». Aperto: come il salvataggio conserva quelle strutture, e una scrittura da fuori non è stata provata. Quale bonus sia quale si ricava solo dai valori; un secondo acquisto con due bonus uguali lo confermerebbe.
35. **Prestiti e trasferimenti a gennaio.** *Prova del 03/12/2026 (fase 18), viste le schermate del gioco il 03/01/2027 (una volta):* un prestito di 6 mesi finisce il 30/06, uno di 1 anno il 31/12 dello stesso anno; un contratto di N anni firmato a gennaio scade il 31/08 dell'anno + N (d'estate: prestito di 6 mesi al 31/12, di 1 anno al 30/06 dell'anno dopo). Il costo di rescissione proposto in partenza e i bonus «No» sono le impostazioni normali dell'offerta. Un'offerta o una richiesta mandata a gennaio non è stata provata.
36. **Riscatto con proprietario club B e prestito B → A: cosa resta.** *Prova del 03/12/2026 (fase 18):* il riscatto del giocatore in prestito dal club B al club A, scritto da fuori il 18/11, regge: dopo la fine del prestito (01/01) il giocatore resta al club A in entrambi i mondi, e «La mia squadra» lo mostra con scadenza 31/8/2029 (visto una volta). Nella slave il lato del proprietario va scritto prima del trapianto del record del giocatore, altrimenti non si trova più il prestito. Il contratto dopo un riscatto non è la scadenza che ha il giocatore nel suo record (un solo caso: record 31/08/2027, contratto del gioco 31/08/2028): la regola del gioco non è nota e il modulo deve chiedere gli anni. Da provare: il trasferimento definitivo B → A con le righe proprie (§8.33) e la regola della scadenza dopo il riscatto.
37. **Accettazione della Fase 1 con il prodotto sul gioco (sera del 03/12/2026, sessione 19; rapporto `stage-19-report.md`).** Prima volta che il prodotto (ramo `sync-stagione`, `a339ff5`, in un worktree fermo) scrive sul gioco. **Le coppie di prova non sono nate dal prodotto:** sono coppie delle sessioni precedenti, preparate con uno strumento di prova che mette nel file della coppia la «base» (mondo di partenza) e, dove c'è, l'impronta del club B (decisioni R33 e R34). Ogni esito qui sotto che dipende dalla base (classificazione delle mosse della IA, annullamento, impronta) poggia quindi su una base messa dallo strumento, non su una nascita fatta dal prodotto. Ogni scrittura nel gioco l'ha fatta il prodotto; gli strumenti di prova hanno solo letto. Nessun blocco del gioco, nessuna interruzione. Per controllo, cosa è stato visto e cosa no:
    - **1-1 superato (visto sul gioco, R34):** prime mosse della IA su B (Pessina e Baralla in arrivo, Grandu in partenza) elencate da `stato` con la master caricata (`ai_moves_waiting`), nessun blocco; voci di rosa `0x000002B6` / `0x00000314`, parola alta 0 (parola alta diversa da 0 non incontrata). Classificate contro la base messa dallo strumento.
    - **1-2 superato (visto, coppia J2):** trapianto alla stessa data al 03/01, 5 intervalli / 21 byte, `verifica` «0 differenze impreviste», regola del calendario 0 indici. Base messa dallo strumento; l'impronta viene da un `esegui` della master al 03/01 fatto contro l'avviso del turno. Il club B non ha partite di andata e ritorno nel 2026-27.
    - **1-3 prima metà superata (visto, coppia H):** `cup_hole` n. 5497 nella master e nella slave, in `stato`, in `esegui` (uscita 1) e nella finestra; dump prima = dopo. La parte della slave poggia sull'impronta messa dallo strumento (R35).
    - **1-3 seconda metà vista in parte (coppia della fase 10):** B ha perso la n. 5480 (Venezia 2-0 Cagliari); `cup_placed` scritto nella master dopo il giorno del turno, n. 5495 Carrarese - Venezia, buchi 0, verificato. **Non fatto: il passaggio del giorno del turno (10/01/2027) nei due mondi** (mancava il tempo).
    - **1-4 NON superato.** L'annullamento in sé funziona (`ai_undone` ×3, `verify` pulito, giocatori tornati, scontro diretto senza gli arrivi), ma il percorso del prodotto è finito in `ai_move_jump`: la master è passata dal 25/01 al 31/01 mentre la slave era al 28/01; l'annullamento si è raggiunto solo facendo avanzare la slave contro l'avviso (deviazione dell'agente, dichiarata). **`slave_departure` non provato** (la coppia J è finita: `reload_differs` due volte sul salto 01/02 → 04/02). Prestito della IA verso B: non incontrato. R8 `ai_sheet_partial`: visto (Cagliari nella master con 31 giocatori e una riga `--- ---`, inferito: il buco nel foglio); se la IA abbia rifatto il foglio dopo: non guardato.
    - **1-5 (17 controlli):** non eseguiti per mancanza di tempo i controlli 1, 2, 3, 6, 10 e 15 (il 15 anche perché non si è presentato). Falliti il 5 (rumore dopo il ricaricamento: tutto nei limiti del §R 6 tranne `0x17894AA` dopo il trapianto con salto) e l'8 (salto che tiene B: domanda `jump` e `b_kept` viste, scrittura fatta, ricaricamento `reload_differs`, due volte). Visti in parte: 4 (9 passaggi con la finestra su una coppia di prova, 1 rifiutato), 7 (vedi 1-3), 9 (scontro diretto giocato nella master; il trapianto dopo è fallito; presenze non guardate), 11 (a e d visti, b e c no), 12 (avviso del 31/01 visto, poi la finestra ha rifiutato il passaggio proposto), 14 (domanda `jump` con risposta sì; amichevole e «No» no). Visti per intero: 13a (interruzione dopo la scrittura e prima del salvataggio: «La scrittura di prima non era stata salvata: la rifaccio.», rifatta e verificata; 13b e 13c no), 16 (tempi: `esegui` 5-15 s, salvataggio 45-55 s, ricaricamento circa 70 s, passaggio completo con scrittura circa 3 min 30 s; `misura` mediana 76 ms, per controllo 97 ms), 17 (slot protetti identici, file dell'utente invariati, processi chiusi).
    - **Difetti aperti, non ancora analizzati (un'analisi delle cause è in corso: qui non si scrive nessuna causa):** **D1** (R36, noto) nome dei file di slot con numeri esadecimali; non provato, usati solo gli slot 8 e 9. **D2** l'avviso del turno manda la master oltre la data della slave mentre ci sono mosse della IA in attesa; il gioco della master non ha una fermata al 28/01 e il prodotto va in `ai_move_jump` senza via d'uscita. **D3** dopo un trapianto con salto il ricaricamento cambia il byte `0x17894AA` e il prodotto si ferma in `reload_differs` (due volte). **D4** la finestra propone un passaggio (31/01 della slave, master 4 giorni dopo) e poi lo rifiuta, in inglese e con una finestra di dialogo che prende il fuoco al gioco. **D5** (testo) `ai_move_jump` dice «dopo la data della slave» ma le mosse sono del 17/01 e 20/01. **D6** (testo) la riga `Turno` non segue la fermata del passo.
    - Altro visto: la finestra di rinnovo del 31/01 compare in tutti e due i mondi; due salvataggi dello stesso mondo sono file diversi (riscritti ad ogni salvataggio) con lo stesso blocco; «Ripristina» a gioco chiuso funziona.
    - Da rifare o finire: 1-4 dopo le correzioni (compreso `slave_departure`); 1-3 seconda metà; 1-5 controlli 1, 2, 3, 6, 10, 15, e 5 e 8 dopo la correzione di D3. Vedi `probes-pending.md`.
38. **Tabella corta del club utente: indirizzo corretto (analisi senza gioco del 03/12/2026, `offline-5-report.md`; dai dump).** La tabella corta (40 righe da `0x18`) va da `0x1674DA8` a `0x1675168`, non da `0x1674E38` come usavano gli strumenti di prova: `0x1674E38` è la sua riga 6, e le righe 34-39 degli strumenti cadevano nella tabella delle statistiche (`0x1675168`). I due casi di tabella «piena» (fase 11 e fase 18) erano questo errore: le righe 0-5 erano libere. La tabella però si riempie davvero da sola (il gioco mette righe di mercato il 01/01 e il 02/07: Roma e Benevento a 40/40 da gennaio); con la tabella piena il gioco sovrascrive una riga di mercato (visto una volta). Le scritture degli strumenti sulla riga sbagliata hanno rovinato righe di statistiche in alcuni salvataggi di prova (elenco in `docs\sync-reference.md` §9.1). Cosa siano le righe di mercato e se il gioco accetti una sovrascrittura da fuori: da provare (Q-A, Q-B).
39. **Il «segno d'acquisto» (`+0xC0…+0xFB` del giocatore) è l'elenco delle competizioni del club (analisi senza gioco del 03/12/2026, `offline-6-report.md`; dai dump, regola inferita).** Una voce per competizione: le prime sono del giocatore e non cambiano, le altre sono le competizioni del club attuale; a ogni passaggio di club il gioco toglie le voci del vecchio club e scrive quelle del nuovo (anche per la IA). I bit bassi contano i cartellini (visto una volta). `03:02C0` è la voce della fase campionato di Champions della Roma, non un segno della Roma. Gli arrivi scritti da DualML al club B hanno tenuto le voci della Roma fino al 01/07, quando il gioco le ha rifatte; a schermo non si è visto nulla di strano. Cosa fa una voce mancante o vecchia ai cartellini in una partita giocata dall'utente: non noto (P-10).

40. **Stadio 20a: prima sessione sul gioco con la coppia AS Roma (club A) + Wrexham AFC (EFL Championship, club B), caso inglese (sera del 04/12/2026; rapporto `stage-20a-report.md`).** **Tutto fatto con gli strumenti di spike, NON con il prodotto** (nessun prodotto avviato, nessun `coppia.json` / `dualml.json` aperto): serve a vedere cosa fa il gioco, non a provare il codice. Ogni scrittura in memoria è stata permessa; nessun crash, nessun blocco; slot protetti identici alla fine. Etichette come il rapporto: *visto* = a schermo; *dai dump* = misurato nel blocco; *una volta*; *inferito*.
    - **Nascita della coppia (visto + dai dump):** la ricetta di nascita (§4.a / §4.b del riferimento) ha retto passo per passo con leghe diverse. Il sovrapposto utente dei due mondi: 19.880 byte, tutti lato utente (code, calendario del giorno, contratti, formazione, agenda, segni utente), 0 record giocatore (stadio 7: 19.471). Regola del calendario `pxcal`: 0 indici diversi. Il sorteggio della FA Cup differisce tra i due mondi (Wrexham al 1° turno: slave Blackburn - Wrexham n. 5434, master Wrexham - Norwich n. 5428); la nascita ha dato alla slave quello della master.
    - **Tre cicli sincronizzati (dai dump + visto):** date comuni 27/08, 31/08 e 19/09/2026, tutti i trapianti a 0 giorni, scritture con zero errori. Mai usati nel vivo: `-Resume`, `-Jump`, `slotput`.
    - **Finestra estiva (visto):** «Ultimo giorno finestra mercato» il 31/08 sia per Wrexham sia per la Roma; i due mondi si sono fermati il 31/08 (una fermata nel sottomenu dell'ora, poi la finestra «il periodo di trasferimento terminerà»). Nessuna finestra di rinnovo. Giorno di trattative 16/08 in entrambi.
    - **Coppa (dai dump + visto):** l'incontro di FA Cup di Wrexham (1° turno 12/09, n. 5428, 1-1, Wrexham passa) è stato riportato nella master; la master ha riempito da sola i lati del 2° turno **tranne quello di Wrexham** (n. 5440 «Manchester City - (vuoto)», 17/10/2026): il buco di coppia esiste anche per una coppa inglese. Chiuso con `pxcup fill 5440 away` (a secco, scrittura, salvataggio, ricaricamento). Sulla slave la striscia mostra «Wrexham 3 - 2 Norwich» per un record 1-1 (inferito: supplementari o rigori; non controllato).
    - **Una mossa della IA della master su Wrexham (dai dump):** Hubert Janyszka (Lech Poznan → Wrexham, solo nella master, tra il 29/08 e il 30/08), annullata con `pqundo` alla data comune 31/08; controllo sul gioco dopo l'annullamento: il blocco vivo uguale a quello scritto, 0 byte di differenza.
    - **Una copia delle tabelle (dai dump + visto):** al 31/08 dopo il trapianto, COPIA 53 / UGUALI 12 (nessun salto, nessuna copia con cartella); la tabella (`0x4F`, 2026) è alla posizione k = 7 in entrambi i mondi, stessa base di regione; la tabella a schermo era quella del blocco della master. Dopo salvataggio e ricaricamento la regione è uguale a quella della master salvo due posizioni libere. La localizzazione di regione **del prodotto non è stata eseguita**.
    - **Competizioni (visto + dai dump):** in Inghilterra a schermo ci sono Premier League, EFL Championship, «English Promotion Play-off», FA Cup, FA Community Shield; **nessuna League Cup**. `0x17` è la **FA Cup** (il sorteggio a schermo coincide con i record `0x17`). Il Play-off inglese esiste (3a-6a in classifica, semifinali andata e ritorno, finale in gara unica, supplementari e rigori) ma al giorno zero **non ha record nel calendario** e il suo codice è **sconosciuto** (il play-off della Serie BKT è `0x55`). La Championship è il proprio «Campionato inferiore» (Promozioni/Retrocessioni: Sì; superiore Premier League): se esista una retrocessione dalla Championship è inferito dubbio, da vedere.
    - **Ultima giornata (dai dump):** 11/06/2027 per la Championship (giornata 45; la 44 il 01/06/2027), tre settimane dopo la Serie A (23/05); prima giornata 22/08/2026; 46 giornate × 12 partite, numeri 2364-2915. Ogni regola legata alle date della Serie A (registrazione di fine stagione, film, esonero) va rimisurata per la Championship.
    - **Parità in classifica (visto una volta, 31/08):** punti, poi differenza reti, poi gol fatti; chi è pari su tutti e tre ha lo **stesso numero di posizione** (6=, 9=, 14=); nessun scontro diretto visibile. `psrank.py` è d'accordo su questo campione.
    - **Obiettivo (visto):** la prima opzione alla domanda sull'obiettivo mette «vincere il campionato» (titolo e promozione, sopra la proposta del direttore sportivo), come a Benevento nello stadio 1; per la Roma «vincere il campionato». Il messaggio del consiglio «Obiettivo di questa stagione» è lo stesso testo per i due club e non nomina nessun posto. Nessun obiettivo nelle schermate `Carriera` / `Info squadra` guardate (della Roma; per Wrexham solo i messaggi).
    - **Sorprese (visto):** (a) la slave riceve offerte per giocatori di Wrexham, anche a finestra chiusa (Ben Whiteman, Sheffield United, 16/08; Callum Doyle, FC Augsburg, 19/09), rifiutate a mano; (b) **tre fermate non previste** da `s20.py next` (04/08, 16/08 e 30/08: il programma ne prevedeva di più tarde; nessuna fermata vera dopo la previsione); (c) il comando `drive.ps1` si è fermato una volta (uscita 3) sul sottomenu Avanzamento sopra una foto di notizia; (d) l'OCR ha letto «Wrexharn» sulla riga giusta due volte (`-Expect Wrexham` fallisce, `-Expect "Wrex"` regge; `cyc_slave` lo ha scritto fisso); (e) difetto del controllo `nbcheck.ps1 -Ref` (variabile e parametro con lo stesso nome), corretto nella cartella degli strumenti di spike (originale tenuto), da rivedere.
    - **NON provato in 20a:** il passaggio del 01/01 e la finestra di gennaio; l'ingresso di Wrexham in FA Cup 3° turno e oltre; il giorno di registrazione di fine stagione, i record e le schermate del play-off, promozione e retrocessione; il cambio di stagione (T1 / T3); le schermate `Carriera` / `Info` di Wrexham; le schermate della Community Shield; l'esonero; gli altri casi (20d). Non usati `-Resume`, `-Jump`, `slotput.ps1`, `snap.ps1`, `crem.ps1`. Resta aperto per 20b-20d: `probes-pending.md`.

41. **Stadio 20b: Roma (master) + Wrexham (slave), dal 19/09/2026 al 02/05/2027, otto cicli sincronizzati (notte del 05/12/2026; rapporto `stage-20b-report.md`).** **Tutto fatto con gli strumenti di spike, NON con il prodotto** (nessun prodotto avviato, nessun `coppia.json` / `dualml.json`): niente della Fase 3 e niente delle correzioni F-1 … F-6 è stato visto sul gioco in 20b. Nessun crash, nessun blocco; slot protetti identici alla fine; ogni scrittura riletta con 0 errori. Etichette come il rapporto (*visto*, *dai dump*, *una volta*, *inferito*, *non noto*). Slot 17 = `b_M_0502` (Roma 02/05/2027), slot 18 = `b_S_0502_synced` (Wrexham 02/05/2027).
    - **Cutscene del consiglio il 01/01/2027 in ENTRAMBI i mondi, che abbassa l'obiettivo (visto):** parte da sola, nessuna domanda. Wrexham («Riepilogo metà stagione»): niente titolo, la promozione non sembra raggiungibile, «almeno un posto in English Promotion Play-off»; l'allenatore risponde che per ora l'obiettivo è ancora la promozione. Roma: le chance di vincere il campionato sono quasi nulle, «concentriamoci sulla Champions League». Wrexham ultimo (24º) da settembre alla fine; nessun esonero, bit di esonero 0 al 21/03 e al 02/05 (dai dump). Nessun obiettivo in `Carriera di allenatore` (visto). Se l'esonero legga l'obiettivo abbassato: non noto (20c).
    - **Finestra di gennaio (visto):** per Wrexham 1/1 – 31/1 («Il programma principale di Gennaio»); la striscia della Roma mostrava «Primo giorno finestra mercato» il 01/01. Entrambi i mondi fermi il 31/01: sottomenu dell'ora, poi la finestra di dialogo dei rinnovi in attesa («se non rispondi a un'offerta, le condizioni proposte verranno accettate automaticamente»); sì a mano; i rinnovi sono accettati da soli. Nessun dialogo «il periodo di trasferimento terminerà» il 31/01. Il 31/12 in entrambi i mondi: «Rifiuterai il trasferimento e continuerai ad allenare questa squadra. Confermi?» (risposto Sì; significato non noto).
    - **Offerte per i giocatori di Wrexham (visto):** 24/10 due, 05/12 una (fuori finestra: 2 + 1 in autunno), 03/01 venti, 31/01 diciannove (finestra), 11/04 otto, 02/05 tre; tutte rifiutate a mano. Le offerte senza risposta scadono senza trasferimento (visto 3 volte). Due **accordi di svincolo nella slave** all'11/04 (Max Cleworth → New England Revolution, Jacques Ekomié → Sheffield United; costo 0, contratti al 31/8/2027): restano pendenti fino al cambio di stagione della slave (20d).
    - **Mosse della IA della master su Wrexham (dai dump):** due, solo a gennaio, solo nella master, tra le fermate del 24/01 e del 31/01: Enock Agyei (Burnley → Wrexham) e Joshua Ajala (West Ham → Wrexham); annullate con `pqundo` alla data comune 31/01. **`-Resume` (6 usi) e `-AfterUndo` (1 uso) sul gioco (dai dump):** ogni volta «uguale salvo il puntatore dello heap» e `lpsync diff` 0 byte.
    - **FA Cup (visto + dai dump):** 2º turno n. 5440 Manchester City 2-0 Wrexham (17/10), riportato nella master; la master ha poi mostrato il buco del 3º turno n. 5456 «(vuoto) - Leeds United» (10/01/2027 = data del 3º turno), riempito con `pxcup fill 5456 home` (Man City); buchi 0 dopo il ricaricamento. Nessun record di play-off al 02/05/2027 (dai dump; codice non noto); il Play-off esiste a schermo (20a, visto) ma non ha mai avuto record né al giorno zero né al 02/05.
    - **Calendario del giorno dopo il 01/01 (dai dump):** a ogni trapianto dopo il 01/01 la regola `pxcal` differisce in 21 indici (le giornate di Wrexham 22/08 … 30/12, vuote nella slave): è la cancellazione dello stadio 13; ripristinati con `-Resume -CalRestore yes` (03/01, 31/01, 07/03, 21/03, 02/05), regola 0 dopo. Il 07/03 un 22º indice, 179 (29/06), conteneva l'amichevole `0x67` n. 10277 «Wrexham AFC – The Old Boys»; il trapianto l'ha sostituita con quella della master («AS Roma – The Old Boys»), ripristinata con le altre (non una vera mancanza; lo strumento non sceglie gli indici). Cosa faccia la slave il 29/06: non visto.
    - **Fermate (visto):** otto cicli, date comuni 24/10, 05/12, 30/12, 03/01, 31/01, 07/03, 21/03, 02/05; elenco completo delle fermate dei due mondi nel rapporto e in `stage20\notes_20b.txt`. Fermate non previste da `s20.py next` in entrambi i mondi: 30/10, 29/12, 16/03; slave 28/01, master 20/01; mai una fermata vera dopo la previsione. Tabelle (dai dump + visto, 21/03): COPIA 88 / UGUALI 33, `0x4F` ancora a k = 7; blocchi 2026: 66, 2027: 55 (già a marzo); parità ordinate per differenza reti. La localizzazione di regione del prodotto non è stata eseguita.
    - **Coppie di ripresa:** Wrexham con 8 giornate di campionato da giocare: 02/05/2027 (esatto). Roma con 8 da giocare: il 14/03, non su un ciclo sincronizzato; il ciclo più vicino prima è il 07/03 (Roma 9 da giocare).
    - **NON provato in 20b:** `-Jump`, `slotput.ps1`, `snap.ps1`, `crem.ps1`, `tabs.ps1`; le offerte della Roma; il messaggio di programma di gennaio della master; una partita giocata; mezzi per l'esonero; riscrittura delle tabelle; schermate `Info sulla mia squadra` di Wrexham; giorno di registrazione, play-off, film, `SACKING_DAY`, prime fermate del 2027-28, `pqssn` R. Resta aperto per 20c / 20d: `probes-pending.md`.

## 9. Decisioni dell'utente (01/12/2026)

| N. | Tema | Decisione |
|---|---|---|
| 1 | Approccio | B: la master è il mondo, la slave lo riceve (§4) |
| 2 | Allenamento nei giorni saltati | Riaccreditato con una stima che tiene conto dell'età (§5.8) |
| 3 | Obbligo di riscatto, ingaggio diviso | Non ora; funzione futura (§11) |
| 4 | Esonero o cambio di club | Coppia legata ai due club; cambio di club funzione futura (§5.10) |
| 5 | Stesso giocatore preso da entrambi | Vince il club A, più avviso preventivo (§5.6) |
| 6 | Finestra di mercato tra i due club | Conta la data dell'accettazione; risposta immediata attivabile dalle impostazioni (§5.6) |
| 7 | Trattative aperte al passaggio | Avviso, decide l'utente (§5.11) |
| 8 | Classifiche nella slave | Tutte le competizioni; a tendere anche le statistiche all time (§5.7) |
| 9 | Amichevoli del club B | Conservarle, se la prova riesce (§5.9) |

Richiamo dell'utente sui giocatori: la crescita è il fulcro della doppia squadra; in uno scambio tra i due club i valori maturati devono viaggiare col giocatore (§5.6, §8.17).

## 10. Lasciato a chi costruisce

- Nomi e confini esatti dei moduli; formato dei dati di DualML su disco.
- Come ricavare dai blocchi di prova i campioni piccoli per i test.
- Testi della finestra (in italiano, nello stile di quelli esistenti).
- Come stimare la prossima fermata della master, purché l'errore vada sempre dalla parte prudente (fermarsi prima, mai dopo).
- Gli strumenti dell'esplorazione (`tools\cal*`, `res*`, `tr*`, `tm*`, `deal*`, `sea*`, `ssn*`, `lp*`, `dl*`) sono riferimento, non codice di prodotto.

## 11. Funzioni future (fuori dalla prima versione)

- Obbligo di riscatto tra i due club: alla scadenza DualML trasforma il prestito in cessione e sposta i soldi.
- Divisione dell'ingaggio nei prestiti tra i due club: DualML sposta ogni mese la quota tra i due budget.
- Cambio di club a carriera in corso con la coppia che continua.
- Archivio "all time" di gol, assist e presenze tenuto da DualML, se il gioco non lo tiene.
