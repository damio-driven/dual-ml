# Dual Master League — progetto

Data: 2026-11-26 · Gioco: SP Football Life 2027 (`FL_2027.exe`) · Stato: bozza da approvare

## 1. Scopo

Permettere a un solo giocatore di gestire due club nella stessa Master League, giocando le partite di entrambi e usando per ciascuno i menu veri del gioco (formazione, mercato, rinnovi).

Il gioco prevede un solo club utente per salvataggio e non è modificabile in questo (vedi §3). La soluzione è tenere **due salvataggi paralleli** dello stesso mondo e un **programma esterno** che li tiene allineati e gestisce il passaggio dall'uno all'altro.

- **Master**: salvataggio in cui l'utente è il club A (nelle prove: Roma).
- **Slave**: salvataggio in cui l'utente è il club B (nelle prove: Frosinone).

I due club possono stare nella stessa lega o, caso più probabile, in leghe e nazioni diverse.

## 2. Obiettivi, non obiettivi, cose da evitare

**Obiettivi**

1. Giocare le partite di entrambi i club.
2. Mercato, rinnovi e formazione di ciascun club con i menu nativi, nel proprio mondo.
3. Trattative tra i due club decise dall'utente su entrambi i lati (offerta, risposta, rilancio). È la funzione chiave della mod.
4. Passaggio automatico al mondo giusto quando l'utente avanza nel tempo.
5. Salvataggio automatico con 10 versioni a rotazione.
6. I due mondi restano coerenti su ciò che conta: rose e contratti, risultati e classifiche delle competizioni dei due club.

**Non obiettivi**

- Più di due club.
- Coerenza perfetta di ogni dettaglio dei due mondi (statistiche di leghe terze, notizie, premi).
- Mostrare le offerte tra i due club dentro il menu trattative del gioco (vedi §3.4).
- Modificare `FL_2027.exe`, i file `.cpk` o `FL27 Switcher.exe`.

**Da evitare**

- Corrompere o perdere un salvataggio dell'utente. Ogni scrittura deve essere preceduta da una copia.
- Scrivere in memoria strutture non verificate.
- Dipendere da indirizzi fissi: cambiano a ogni avvio del gioco.

## 3. Cosa sappiamo (prove fatte il 25–26/11/2026)

Tutto ciò che segue è stato osservato sul gioco in esecuzione, con gli strumenti in `DualML\tools`.

### 3.1 Il blocco Master League

- Lo stato del mondo sta in una regione di memoria di `0x1880000` byte (25 MB). Si trova cercando, tra le regioni di quella dimensione, quella che a `+0x40` contiene il primo record giocatore (`find_block` in `mlmap.py`).
- Il blocco contiene un solo puntatore vivo: 8 byte all'offset `0x1877070` (`blockmap.LIVE_POINTER_OFF`), che il gioco riscrive solo al caricamento. Lo strumento di ripristino (`restoredump`) lo lascia com'è nel gioco e scrive il resto del dump. La disposizione interna è identica tra salvataggi diversi.
- Scrivere nel blocco il contenuto di un altro salvataggio equivale quasi a caricarlo: menu, rosa, budget, calendario, classifica hanno seguito il mondo sostituito, e una partita giocata dopo la sostituzione è stata registrata correttamente.

### 3.2 Cosa c'è dentro il blocco

| Cosa | Dove | Stato |
|---|---|---|
| Schede giocatori | array a `+0x40`, passo `0x17C`, 26.475 record | decodificato in parte |
| — ID giocatore (due volte), nome | `+0x00`, `+0x04`, `+0x08` | verificato |
| — club attuale (codice club) | `+0xFC` | verificato in lettura |
| — codice nazionale | `+0x100` | probabile |
| — scadenza contratto (anno u16, mese, giorno) | `+0x108` | verificato in lettura |
| — club e data di arrivo | `+0x134`, `+0x138` | verificato in lettura |
| Codice club | u32 = `(idSquadra << 14) \| indice` — Roma `0x001F4023`, Frosinone `0x04228019` | verificato |
| Riferimenti al club utente | 128 posizioni che contengono il codice del club utente | trovati, non tutti capiti |
| Budget trasferimenti | `0x16ECC04`, i32, valore ÷ 100 | verificato in lettura |
| Calendario lega | tabella a `0xD6ACA0`: giornate da `0x208` byte = intestazione di 8 byte + fino a 16 partite da `0x20` byte (casa, ospite, n° partita, competizione, campi risultato) | letto, mai scritto |
| Messaggi/notifiche | lista a circa `0x181ED80`, record da `0x50` byte (data, tipo, codice club, giocatore, importi ÷ 100). In un rilancio i due importi sono la cifra richiesta e la differenza rispetto all'offerta dell'utente (verificato: 8.000.600 e 1.388.500) | letto, mai scritto |

Tabelle "solo club utente": per i giocatori del club utente esistono circa dieci tabelle aggiuntive (allenamento, sviluppo, contratto dettagliato), ordinate per posizione del giocatore. I club IA non le hanno.

Il calendario della lega del club utente è diverso tra due salvataggi nuovi (sorteggio diverso, partita dell'utente sempre prima nella giornata). Le leghe senza club utente sono identiche.

### 3.3 Cosa NON c'è nel blocco

- **Le trattative in corso.** Dopo due offerte confermate, e anche dopo un salvataggio nel gioco, il blocco era identico byte per byte. Avanzando di un giorno nel blocco compaiono solo i *messaggi* di risposta (accettazione, rilancio con importo), non lo stato della trattativa.
- Un campo "club utente" di servizio, fuori dal blocco, impostato al caricamento: se non viene aggiornato, alcune immagini restano del club precedente.
- Possibile altro stato non ancora individuato.

Conseguenza: sostituire il blocco in memoria **non** è un cambio di salvataggio completo e non va usato come meccanismo normale di passaggio.

### 3.4 Strade provate e scartate

- **Cambiare il club utente dentro un solo salvataggio**: il club utente è ripetuto in molte strutture, alcune non raggiungibili; il risultato era un mondo misto.
- **Club satellite** (secondo club lasciato alla IA e pilotato dal programma): non permette di giocare le sue partite.
- **Offerta scritta nel menu del gioco dell'altro club**: richiede lo stato delle trattative, non trovato.
- **Confronto dei file di salvataggio**: sono cifrati con seme casuale, due salvataggi dello stesso stato differiscono in ogni byte.

## 4. Approcci considerati per il passaggio tra mondi

| Approccio | Pro | Contro |
|---|---|---|
| **A. Salvataggio e caricamento veri del gioco, automatizzati dal programma** (scelto) | porta con sé tutto lo stato, trattative comprese; nessuna struttura da indovinare | qualche decina di secondi per passaggio; l'automazione dei tasti va resa robusta |
| B. Sostituzione del blocco in memoria | istantanea | incompleta (§3.3), rischio di mescolare trattative |
| C. Modifica dei file di salvataggio su disco | completa | richiede di rompere la cifratura; lavoro a sé, esito incerto |

Scelta dell'utente: **A**, con ripiego manuale (il programma dice quale slot caricare) se l'automazione dei tasti risulta fragile. B resta come strumento interno per le prove.

## 5. Come funziona

### 5.1 Componenti

Un programma Windows con finestra, separato dal gioco, da avviare insieme a esso. Parti:

1. **Accesso alla memoria**: trova il processo e il blocco, legge e scrive con verifica del valore atteso prima di ogni scrittura.
2. **Mappa del blocco**: l'unico punto in cui stanno offset e formati (evoluzione di `mlmap.py`). Tutto il resto usa nomi, non numeri.
3. **Modello del mondo**: lettura del blocco in oggetti (giocatori, club, partite, classifica, data).
4. **Sincronizzatore**: confronta master e slave e produce l'elenco delle modifiche da applicare a ciascuno, secondo le regole di §5.4.
5. **Gestore dei salvataggi**: copia i file `ML0000000x` del gioco in versioni numerate, ripristino.
6. **Automazione del gioco**: invia i tasti per salvare, tornare al menu, caricare uno slot; riconosce quando il caricamento è finito.
7. **Trattative tra i due club**: stato delle offerte, tenuto dal programma.
8. **Finestra**: stato dei due mondi, pulsanti, trattative, registro delle operazioni.

### 5.2 Persistenza

- La verità sui due mondi sono i **file di salvataggio del gioco**, uno slot per mondo.
- Il programma tiene in una sua cartella: le 10 versioni a rotazione (copia dei due file di salvataggio più i propri dati), lo stato delle trattative tra i due club, e l'ultima fotografia del blocco di ciascun mondo, che serve a sincronizzare il mondo caricato con l'altro senza doverlo caricare.

### 5.3 Flusso di gioco

Regola: **è attivo il mondo più indietro nel tempo**; a parità, la master.

1. L'utente gioca nel mondo attivo e preme "avanti" nel gioco. Il gioco si ferma da solo al prossimo evento di quel club.
2. Il programma osserva la data nel blocco. Quando la data del mondo attivo supera quella dell'altro, avvia il passaggio.
3. Passaggio: salva il mondo attivo nel suo slot → copia di sicurezza (nuova versione) → fotografa il blocco → carica l'altro slot → applica la sincronizzazione al blocco appena caricato → salva.
4. Si riparte dal punto 1 nell'altro mondo.

I due mondi non sono mai alla stessa data esatta: si scavalcano. La sincronizzazione lavora quindi per data: applica solo i fatti con data non successiva a quella del mondo che li riceve; gli altri restano in attesa.

Lo scontro diretto tra i due club si gioca una volta sola, nella master: l'utente guida il club A, il club B è guidato dalla IA con la formazione che sceglie lei (deciso dall'utente). Nella slave la stessa partita viene simulata o giocata e poi sovrascritta con il risultato della master.

Non esiste un passaggio manuale tra i mondi: si cambia mondo solo avanzando nel tempo (deciso dall'utente).

### 5.4 Regole di sincronizzazione

Principio: ogni fatto ha un solo mondo che comanda.

| Cosa | Comanda |
|---|---|
| Rosa, contratti, formazione del club B | slave |
| Rosa, contratti, formazione del club A | master |
| Partite del club B (risultato, marcatori) | slave |
| Lega e competizioni in cui gioca solo B | slave |
| Tutto il resto: altre leghe, altri club, competizioni comuni | master |

Conseguenze volute:

- Se la IA della master vende o compra per conto del club B, l'operazione viene annullata alla sincronizzazione successiva: prevale la slave. Lo stesso vale, a ruoli invertiti, per il club A nella slave.
- Il programma non può impedire alla IA di fare offerte a nome dell'altro club dentro il gioco. Quelle offerte vanno ignorate: la trattativa vera passa dal programma.
- Eccezione, decisa dall'utente: se l'utente conclude un affare con l'altro suo club usando il menu trattative del gioco (dove per l'altro club risponde la IA), l'affare **resta valido**. Il programma lo copia nell'altro mondo e lo segnala nel registro. Non viene annullato. Per applicarlo nell'altro mondo servono le tabelle "solo club utente" (fase 4); fino ad allora il programma segnala l'affare e lo lascia in sospeso.
- Conflitto sullo stesso giocatore (comprato dal club B nella slave e, nel frattempo, da un club IA nella master): vince chi comanda sul club acquirente utente; il programma lo segnala nel registro.

### 5.5 Trattative tra i due club

Nella finestra del programma, non nel menu del gioco.

- Dal lato del club attivo si prepara un'offerta: giocatore, costo di trasferimento, eventuale contropartita, ingaggio, durata.
- L'offerta resta in attesa finché l'avanzare del tempo non rende attivo il mondo dell'altro club; lì l'utente la vede e accetta, rifiuta o rilancia. Non si può rispondere dal mondo di chi ha fatto l'offerta. L'attesa è voluta.
- A trattativa chiusa il programma applica il trasferimento in entrambi i mondi: club del giocatore, contratto, budget dei due club, e le tabelle "solo club utente" del mondo in cui il giocatore entra o esce da un club utente.
- Valgono le finestre di mercato del gioco.

L'utente ha in mente altre funzioni per questa finestra, da definire più avanti.

### 5.6 Nascita della coppia di mondi

Scelta di chi ha scritto il progetto, da confermare: il programma gestisce solo coppie nate insieme. L'utente crea due Master League nuove con le stesse impostazioni, una per club, e le salva in due slot prima di avanzare di un giorno. Il programma le registra come coppia. Non si adottano salvataggi già avanzati o già divergenti.

A inizio carriera rose e contratti sono già identici nei due mondi; differiscono solo i calendari delle leghe dei due club utente, che vengono allineati in fase 6.

### 5.7 Prove di decodifica

Le prove "prima e dopo" che aprono ogni fase richiedono azioni nel gioco (comprare, cedere, giocare una giornata). Le esegue l'utente, su richiesta, su una coppia di salvataggi di prova. Non serve automatizzarle.

## 6. Ordine di lavoro

Ogni fase finisce con qualcosa di utilizzabile e verificato sul gioco. Dalla fase 2 in poi ogni fase comincia con una prova di decodifica, e può cambiare forma in base a ciò che si trova.

1. **Base e sicurezza.** Programma con finestra; ricerca di processo e blocco; lettura di data, club utente, rose; copie di sicurezza a 10 versioni e ripristino. Nessuna scrittura nel gioco.
2. **Passaggio tra mondi.** Automazione di salvataggio e caricamento; regola "mondo più indietro"; ripiego manuale.
3. **Giocatori e contratti.** Sincronizzazione delle schede giocatori secondo §5.4; annullamento delle operazioni IA sul club dell'altro mondo.
4. **Trattative tra i due club.** Finestra offerte e applicazione del trasferimento. Richiede di capire le tabelle "solo club utente".
5. **Risultati e classifiche.** Decodifica di risultati, classifiche, statistiche; sincronizzazione per data.
6. **Calendari, coppe, cambio stagione.** Allineamento dei calendari all'inizio e a ogni sorteggio.

Nota: fino alla fase 5 i due mondi divergono sui risultati; fino alla fase 6 i calendari delle due leghe utente non coincidono tra i mondi. Con club in leghe diverse l'effetto è limitato.

Scelta di chi ha scritto il progetto: il caso di riferimento è "leghe diverse". Fino alla fase 6 le competizioni comuni (coppe) e il caso "stessa lega" possono essere incoerenti tra i due mondi, e questo è accettato. Se l'utente vuole la stessa lega fin da subito, l'allineamento dei calendari va anticipato prima dei risultati.

## 7. Questioni aperte e rischi

| Questione | Perché conta | Come si chiude |
|---|---|---|
| Dove stanno data corrente e finestre di mercato nel blocco | servono alle fasi 1–2 | confronto del blocco prima/dopo un giorno |
| L'automazione dei tasti regge a caricamenti lenti, messaggi imprevisti, controller collegato | è il meccanismo di passaggio | prova in fase 2; ripiego manuale |
| Come riconoscere un "momento sicuro" (menu principale della Master League) | scrivere nel blocco durante un'animazione può fare danni | chiusa in parte (fase 2c): il segnale del menu in memoria riconosce la riga delle schede ferma, la scheda e i sottomenu, mai "pronto" in animazioni e caricamenti; i momenti "sconosciuto" nei cambi di schermata non attivano più il pulsante (servono 45 s di sole letture "sconosciuto") e, in un passaggio partito da "pronto", trattengono i tasti; restano aperti un "non pronto" di oltre 40 s (causa vista e corretta: testa del blocco del selettore con ultima cifra 2; da riprovare sul gioco vero) e le date mai viste (fuori 23/09-24/10) — `docs/re-notes.md`, "Segnale del menu" e "Prova finale della fase 2c (29/11/2026)" |
| Tabelle "solo club utente": formato e regole per aggiungere/togliere un giocatore | fase 4 | confronto prima/dopo un acquisto e una cessione veri |
| Dove stanno risultati, classifiche, statistiche | fase 5 | confronto prima/dopo una giornata (copie già disponibili) |
| Sorteggi di coppa e cambio stagione | fase 6 | prove durante una stagione di test |
| Il gioco rilegge il blocco dopo una scrittura, o tiene copie proprie? | una modifica potrebbe non avere effetto fino al ricaricamento | scrivere, salvare, ricaricare e verificare, a ogni nuova struttura |
| Aggiornamenti di `FL_2027.exe` | possono spostare gli offset | la mappa è in un solo file; controlli di coerenza all'avvio che bloccano le scritture se qualcosa non torna |
| Stato fuori dal blocco non ancora noto | potrebbe servire sincronizzarlo | emerge dalle prove; con l'approccio A non blocca il passaggio |

## 8. Scelte lasciate a chi costruisce

- Linguaggio e libreria per la finestra. Gli strumenti di prova sono in Python con `ctypes`; riusarli è la via più corta.
- Formato dei file di stato del programma.
- Aspetto della finestra, salvo quanto in §5.
- Organizzazione interna dei moduli, salvo la regola che offset e formati stanno in un solo posto.

## 9. Materiale esistente

- `DualML\tools\mlscan.py` — ricerca e lettura in memoria.
- `DualML\tools\mlmap.py` — mappa del blocco e ricerca della base.
- `DualML\tools\mlpoke.py`, `mlswap.py` — scrittura di un valore e sostituzione del blocco (solo per prove).
- `DualML\tools\mlsnap.py` — confronto dell'intera memoria tra due momenti.
- `DualML\dumps\` — copie del blocco: Roma e Frosinone a inizio stagione, Frosinone dopo una giornata, Roma prima e dopo due offerte e un giorno.
- `DualML\save_backup\` — copia dei salvataggi del 25/11/2026.
