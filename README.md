# Dual Master League

Programma di appoggio per tenere due Master League (due salvataggi) in
SP Football Life 2027. Copre la base e la sicurezza (stato del gioco, copie
di sicurezza) e il passaggio tra i due mondi, guidato o automatico.

## Cosa fa

- Guarda il gioco mentre è aperto e mostra lo stato: gioco non avviato,
  nessuna Master League caricata, oppure Master League caricata.
  Nel menu principale del gioco lo stato è `nessuna Master League caricata`.
- Con una Master League caricata mostra il club, la data e la rosa
  con la scadenza dei contratti.
- Ti fa registrare il club attuale come "master" o come "slave"
  (i due mondi). Le scelte stanno in `dualml.json`.
- Fa copie di sicurezza dei due salvataggi (slot 1 e slot 2): una
  automatica ogni volta che il gioco salva, una a mano con "Copia ora".
  Si tengono le ultime 10.
- "Ripristina" rimette una copia al posto dei salvataggi. Funziona solo
  a gioco chiuso.

## Come si avvia

Il gioco gira come amministratore, quindi DualML deve essere avviato da un
terminale come amministratore, nella cartella di DualML:

    pythonw DualML.pyw

Una seconda copia di DualML rifiuta di avviarsi: mostra un avviso ed esce.

Se avvii DualML senza i diritti di amministratore, la finestra mostra il
messaggio "gioco avviato come amministratore: avvia DualML come
amministratore" e non può leggere il gioco.

Serve Python 3.13 installato. Non serve installare altro.

## Dove stanno le copie

Nella cartella `backups` accanto a `DualML.pyw`. Ogni copia ha una
cartella numerata con i file dei salvataggi.

## Il gioco non viene toccato

La finestra legge la memoria del gioco e ci scrive solo dopo un tuo clic su
"Fai nascere la coppia" (vedi "Far nascere la coppia") o, con una coppia nata,
su "Esegui passaggio" (vedi "Coppia sincronizzata"). L'altra eccezione è il
comando di ripristino di un dump, che lanci tu da un terminale (vedi
"Ripristino di un dump"): la finestra non lo usa.
Preme tasti nel gioco solo dopo un tuo clic su "Esegui passaggio" (vedi
"Passaggio automatico") o su "Fai nascere la coppia". Scrive solo nella sua cartella e, quando premi
"Ripristina" a gioco chiuso, nei file di salvataggio. Nella sua cartella ci
sono `dualml.json` (le impostazioni), `backups` (le copie di sicurezza),
`stato.json` (cosa contiene ogni slot e l'ultimo salvataggio giusto di ogni
mondo), `snapshots\` (le copie del mondo salvato), `predump\` (i dump prima
di ogni passaggio) e, solo mentre gira un passaggio automatico, `auto.lock`.

## Passaggio tra mondi

Il riquadro "Passaggio tra mondi" segue i due mondi (master e slave), ognuno
nel proprio slot di salvataggio, e ti dice quale giocare e quando salvare o
caricare.

Preparazione, una volta sola:

1. Registra la master se non lo è già: carica lo slot 1, premi
   "Registra come master" e salva nello slot 1.
2. Carica lo slot 2, premi "Registra come slave" e salva nello slot 2.

Il riquadro mostra una riga per mondo (club, slot, data del salvataggio;
"non rilevata" se il contenuto dello slot non è ancora noto) e, in grassetto,
il consiglio. Si gioca sempre il mondo più indietro nel tempo. I consigli:

- "Gioca con ...": il mondo caricato è quello da giocare.
- "Salva nello slot N": salva prima di passare all'altro mondo.
- "Attendo la copia di sicurezza": non salvare e non caricare ancora.
- "Torna al menu principale e carica lo slot N": passa all'altro mondo.
- "Slot N non ancora rilevato": carica quello slot e salvalo subito nello
  stesso slot, così il programma impara cosa contiene.
- "Registra la master" / "Registra la slave" / "Registra entrambi i mondi":
  manca la registrazione di uno o di entrambi i mondi.
- "Salvataggio in corso": un file di slot sta cambiando; attendi, il consiglio
  torna da solo. Se il file resta assente o illeggibile a lungo, il consiglio
  torna comunque e la riga del mondo dice "file assente o illeggibile".
- "Copia non riuscita: vedi il Registro": si aggiunge ai consigli che chiedono
  di attendere la copia di sicurezza quando l'ultima copia è fallita.
- "Stato del gioco non leggibile": nessun consiglio finché il gioco non torna
  leggibile.
- "Lettura della data in corso": attendi qualche secondo.
- "Il mondo caricato non è registrato": quel mondo non viene seguito.
- "Il mondo caricato è più indietro del salvataggio nello slot": hai caricato
  un salvataggio vecchio; non salvare nello slot, torna al menu principale e
  carica lo slot giusto (avviso "salvataggio vecchio caricato").
- "ATTENZIONE: lo slot N contiene ...": nello slot c'è il mondo sbagliato.
  Segui il consiglio (di solito: non salvare, chiudi il gioco e recupera).
- "Non recuperare lo slot N": il salvataggio più recente di quel mondo non è
  nello slot; recuperare riporterebbe a un salvataggio più vecchio. Se lo hai
  in un altro slot del gioco, caricalo e salvalo nello slot giusto.

Limite accettato: il programma confronta le date, quindi le modifiche fatte
nello stesso giorno di gioco dopo il salvataggio non vengono notate: salva di
nuovo prima di caricare l'altro slot. Per lo stesso motivo due salvataggi dello
stesso mondo nello stesso giorno di gioco contano come uguali, anche nel
recupero dello slot.

Con alcuni consigli (salva, carica, slot sbagliato, salvataggio vecchio) il
programma emette anche un suono.

Recupero dello slot: quando lo slot contiene il mondo sbagliato il
pulsante "Recupera slot" compare solo se recuperare non fa perdere nulla,
cioè se l'altro slot contiene già quel mondo almeno alla stessa data. A gioco
chiuso rimette nello slot l'ultimo salvataggio giusto di quel mondo,
prendendolo dalle copie di sicurezza, e non tocca l'altro slot. Se nessuna
copia lo contiene, il programma lo dice. Se invece la copia finita nello slot
sbagliato è il salvataggio più recente del suo mondo, il programma ti dice
prima di metterla al sicuro: carica lo slot sbagliato e salva quel mondo nel
suo slot. Solo dopo si può recuperare. Il recupero non viene mai proposto se
il salvataggio più recente di quel mondo non è l'ultimo file giusto del suo
slot: si perderebbe quel salvataggio.

Slot scambiati: se ognuno dei due slot contiene il mondo dell'altro, il
programma avvisa di non salvare e di non recuperare. Serve un terzo slot
libero del gioco: carica il primo slot e salvalo nel terzo; carica il secondo
slot e salvalo nel primo; carica il terzo slot e salvalo nel secondo.

Se cambi il club di un mondo già registrato, il programma chiede conferma e,
se accetti, dimentica tutto quello che sapeva di quel mondo.

Lo stato dei mondi sta in `stato.json` e le copie dei mondi in `snapshots`,
accanto a `DualML.pyw`; compaiono al primo salvataggio riconosciuto.

## Passaggio automatico

Nel riquadro "Passaggio tra mondi", sotto il consiglio, il pulsante
"Esegui passaggio" fa da solo il passaggio che il consiglio chiede, premendo i
tasti al posto tuo: salva il mondo caricato nel suo slot, torna al menu
principale e carica lo slot dell'altro mondo. Si può premere solo quando il
consiglio chiede di salvare nello slot del mondo caricato o di caricare lo slot
dell'altro mondo e nel gioco è caricata una Master League registrata. Non parte
mai da solo: ogni passaggio comincia con un tuo clic. Un passaggio completo dura
circa 1 minuto e 25 secondi (circa 47 secondi quando parte da un consiglio di
caricamento).

Partenza dal consiglio di caricamento ("torna al menu principale e carica lo
slot …"): il passaggio esce al menu principale senza salvare e conferma al posto
tuo "I dati non salvati andranno persi". Tutto quello che è cambiato nel mondo
caricato dopo il suo ultimo salvataggio va perso: se serve, salva prima a mano.
All'avvio il Registro dice "Passaggio automatico avviato: esco senza salvare e
carico l'altro mondo.".

Opzione "Salva sempre prima di uscire": la casella sta nel riquadro, sotto i
pulsanti, ed è spenta finché non la accendi. Con la casella accesa anche il
passaggio che parte dal consiglio di caricamento salva prima il mondo caricato
nel suo slot, poi esce al menu principale e carica l'altro mondo: niente va
perso, ma il passaggio dura circa 1 minuto e 25 secondi invece di circa 47
secondi. Provato una volta sul gioco vero (29/11/2026): il salvataggio è
stato riconosciuto e il passaggio è arrivato in fondo.
Prima di uscire il programma aspetta di vedere, dopo i propri tasti di
salvataggio, il salvataggio nel file dello slot (il mondo caricato, alla data
di partenza); se non lo vede entro 30 secondi si ferma con
"Passaggio automatico fermato: il salvataggio non è arrivato. Controlla il
gioco e continua a mano." e non esce. All'avvio il Registro dice "Passaggio
automatico avviato: salvo, poi carico l'altro mondo.". La scelta si salva
subito nelle impostazioni (`dualml.json`) e vale dal clic successivo su
"Esegui passaggio"; se non si riesce a salvarla il Registro dice "Impossibile
salvare le impostazioni: …" e la casella torna com'era. Mentre un passaggio è
in corso la casella è disattivata. Quando il consiglio chiede di salvare la
casella non cambia nulla: quel passaggio salva sempre.

Il programma legge (senza scrivere nulla) lo stato del menu del gioco. Il
pulsante è fatto per attivarsi solo quando (per i limiti visti nella prova
vedi più sotto) la riga delle schede della Master League è sullo
schermo e risponde ai tasti in tutte le letture degli ultimi 3 secondi, il
cursore è su «Avanzamento», non c'è nessun sottomenu, elenco o domanda aperto e
sono passati almeno 3 secondi dalla fine dell'ultimo passaggio. Accanto ai
pulsanti una riga dice che cosa manca: "Attendo il menu della Master League…",
"Porta il cursore su «Avanzamento».", "Chiudi il sottomenu." oppure "Attendo
che il gioco sia fermo…". Lo stesso controllo si ripete subito prima del primo
tasto: se il menu non è più pronto il passaggio non preme nulla e aspetta; se
dopo 30 secondi non lo è ancora si ferma con "Passaggio automatico fermato: il
menu del gioco non è pronto. Controlla il gioco e continua a mano.". Dopo il
primo tasto il menu non si guarda più.

Cosa si è visto nella prova sul gioco vero (29/11/2026, date dal 23/09 al
17/10/2026 nei due mondi):

- dopo un "avanti" il pulsante non si è mai attivato prima che la riga delle
  schede tornasse sullo schermo; si è attivato da 3 a 8 secondi dopo, perché
  il menu conta come pronto solo quando il gioco ha finito di preparare la
  schermata (fino a 3,5 secondi dopo il ritorno della riga), poi servono i 3
  secondi. Nella prova non ci sono state scene lunghe
  dopo "avanti" (al massimo 9 secondi dall'ultimo tasto alla riga). Nella
  riprova dopo la correzione (29/11/2026) invece una volta sì, durante una
  conferenza stampa: vedi "Menu non riconosciuto" più sotto;
- con il cursore su un'altra scheda e con un sottomenu aperto (quello di
  «Sistema» e quello di «Avanzamento») il pulsante è rimasto disattivato e un
  clic sopra non ha fatto nulla;
- limite visto nella prova, chiuso dopo: per uno o due secondi mentre passi
  da una schermata all'altra dentro i menu (per esempio entrando o uscendo da
  «Schema di gioco») il programma non riesce a leggere il menu. Nella prova
  in quei momenti il pulsante risultava attivo, perché valeva l'attesa
  descritta sotto, che di solito era già passata. Ora un momento illeggibile
  spegne il pulsante (vedi sotto): nella riprova, in 49 entrate e uscite da
  «Schema di gioco», il pulsante non si è mai acceso in quei momenti ed è
  tornato attivo da 2,9 a 3,5 secondi dopo che il menu era di nuovo pronto;
  30 clic fatti in quei momenti o nei 3 secondi dopo non hanno avviato
  nulla;
- limite visto nella riprova, chiuso dopo: per circa un secondo dopo che
  apri un sottomenu il pulsante può restare attivo, perché il programma legge
  il gioco una volta al secondo. Nella riprova un clic 0,35 secondi dopo
  l'apertura del sottomenu di «Sistema» ha fatto partire il passaggio e
  salvare il dump, ma il controllo prima del primo tasto lo ha trattenuto:
  nessun tasto premuto e, dopo 30 secondi, "Passaggio automatico fermato: il
  menu del gioco non è pronto. Controlla il gioco e continua a mano.". Ora al
  clic il programma legge di nuovo il menu: se vede un sottomenu, il cursore
  su un'altra scheda o il menu non più pronto, il passaggio non parte, non
  salva il dump e il Registro dice "Passaggio automatico non possibile
  adesso: segui il consiglio.". Nella prova delle correzioni (29/11/2026) 14
  clic fatti da 0,26 a 0,97 secondi dopo l'apertura del sottomenu di
  «Sistema» non hanno avviato nulla (nessun dump, nessun tasto): 4 volte il
  Registro ha scritto quella frase, le altre volte il clic non ha avuto
  effetto. Il pulsante si è spento entro 1,1 secondi dall'apertura.
  Premi comunque il pulsante solo quando la riga delle schede è
  ferma sullo schermo e nessun sottomenu è aperto;
- limite visto nelle prove, chiuso dopo: dopo l'uscita da alcuni menu il
  menu risultava "non pronto" a lungo, anche con la riga delle schede sullo
  schermo e il cursore su «Avanzamento», e il pulsante restava disattivato
  con "Attendo il menu della Master League…". Visto una volta nella prova
  (almeno 44 secondi) e 2 volte su 53 uscite da «Schema di gioco» nella
  riprova (circa 41 secondi ogni volta, fino al menu successivo); nella
  riprova anche subito dopo un caricamento, per 24 secondi ogni 32. Causa:
  l'oggetto del gioco che tiene il cursore della riga a volte ha un valore
  che il programma scartava come non valido, e allora la riga non veniva
  trovata; lo stesso valore, per pochi millesimi di secondo, spegneva il
  pulsante per 5-7 secondi anche sul menu fermo. Ora il programma accetta
  anche quel valore: nella prova delle correzioni (29/11/2026) è comparso
  una volta, dopo un "avanti", e il menu è risultato pronto, con il
  pulsante attivo per tutti i 3 minuti di menu fermo; in 42 uscite da
  «Schema di gioco» il menu non è mai risultato "non pronto" per più di 1,2
  secondi con la riga a schermo. Resta una causa più rara: a volte, anche
  sul menu fermo e senza tasti, il gioco cambia per circa 3 secondi i valori
  che il programma legge, e il pulsante si spegne per circa 6 secondi (2
  volte nella prova delle correzioni).

Se il menu non si riesce a leggere (per esempio con un'altra versione del
gioco), vale l'attesa di prima: dopo qualsiasi cambiamento nel gioco (data,
mondo caricato, consiglio) e dopo la fine di un passaggio il pulsante resta
disattivato per 45 secondi e accanto compare "Attendo che il gioco sia
fermo…". In più il menu deve essere risultato illeggibile in tutte le letture
degli ultimi 45 secondi: un momento illeggibile durante un cambio di
schermata spegne il pulsante, che torna attivo 3 secondi dopo che il menu è
di nuovo pronto. Quando il pulsante si attiva dopo i 45 secondi di menu
illeggibile, accanto compare "Menu non leggibile: premi solo dal menu della
Master League, con il cursore su «Avanzamento» e senza sottomenu aperti."; la
stessa frase va nel Registro all'avvio del passaggio. Se il passaggio parte
con il menu pronto, il controllo prima del primo tasto aspetta anche quando il
menu non si riesce a leggere. È
un'attesa, non un controllo: dopo un "avanti" aspetta comunque che la riga
delle schede sia tornata prima di premere.

Menu non riconosciuto: se il menu si legge ma non somiglia a quello conosciuto,
il pulsante resta disattivato con "Attendo il menu della Master League…" (con
un sottomenu aperto: "Chiudi il sottomenu."). C'è un ripiego: se DualML non ha
mai visto il menu pronto da quando sono stati avviati sia il gioco sia DualML,
dopo 45 secondi senza cambiamenti nel gioco il pulsante si attiva lo stesso, a
meno che non si veda un sottomenu aperto o il cursore su un'altra scheda, e
accanto compare "Menu non riconosciuto: premi solo dal menu della Master
League, con il cursore su «Avanzamento» e senza sottomenu aperti."; la stessa
frase va nel Registro all'avvio del passaggio. Se invece DualML ha visto il
menu pronto almeno una volta da allora (anche in un altro mondo o a un'altra
data), il pulsante resta disattivato finché il menu non torna pronto. Il
ripiego ricomincia da capo quando il gioco viene chiuso o quando DualML viene
riavviato: per questo non avviare DualML durante una scena lunga per poi
premere il pulsante prima che la scena sia finita. Quando il pulsante si attiva con "Menu non riconosciuto"
tocca a te controllare di essere sul menu della Master League; il cursore su
un'altra scheda o un sottomenu aperto, se il programma li vede, fermano
ancora i tasti. Nella riprova del 29/11/2026 il ripiego è scattato una
volta, ma non sul menu: dopo un "avanti" con conferenza stampa il pulsante si
è attivato con questa frase 46 secondi dopo il cambio di data ed è rimasto
attivo circa 26 secondi, finché la scena non è finita. Non è stato premuto:
un clic in quel momento avrebbe mandato i tasti alla cieca nella scena. Allora
bastava il cambio di data per ricominciare da capo; ora no, perché il menu era
già stato riconosciuto prima dell'"avanti". Nella prova delle correzioni
(29/11/2026) una scena di più di due minuti dopo un cambio di data, senza che
il menu fosse mai stato riconosciuto a quella data, ha lasciato il pulsante
disattivato con "Attendo il menu della Master League…" per tutto il tempo;
in tutta la prova "Menu non riconosciuto" non è mai comparso. Mentre il
gioco mostra una scena dopo "avanti" non premere il pulsante, anche se è
attivo. Un passaggio partito da qui non è mai stato
provato.

Dump prima del passaggio: prima del primo tasto il programma legge il blocco
della Master League dalla memoria del gioco (25 MB) e ne salva una copia
compressa nella cartella `predump` accanto al programma, con i file
`NNNNNN.bin.z` e `NNNNNN.json` (numero a sei cifre). Restano gli ultimi 10 dump;
i più vecchi si cancellano solo dopo aver scritto il nuovo. È una copia di come
era il blocco un attimo prima del passaggio, comprese le modifiche fatte nei
menu dopo l'ultimo salvataggio. Rimetterla nel gioco, con lo stesso mondo
caricato alla stessa data, nella prova ha riportato quelle modifiche; con un
mondo a un'altra data no (la classifica resta indietro): vedi "Ripristino di
un dump". Le copie dei salvataggi in `backups` restano la rete di sicurezza
principale.
Il Registro dice "Dump n. 3 salvato: AS Roma al 05/08/2026." e subito dopo il
passaggio parte. Se il dump non riesce (blocco non leggibile, mondo in gioco
cambiato rispetto a quello mostrato, cartella non scrivibile o disco pieno) il
passaggio non parte, non preme nessun tasto e il Registro dice "Passaggio
automatico non avviato: dump non riuscito (motivo).". Il dump contiene solo il
blocco della Master League: non contiene le trattative in corso, che non stanno
in quel blocco. Nella prova sul gioco vero c'è stato un dump a ogni passaggio
(11 su 11), ciascuno in meno di un secondo (da 0,3 a 0,6 secondi dal clic), e
dopo l'undicesimo ne restavano 10. Il caso del dump non riuscito non è stato
provato sul gioco vero.

Il programma porta il gioco in primo piano; se Windows non lo permette, il
Registro dice "Porta il gioco in primo piano: il passaggio parte da solo.":
clicca sulla finestra del gioco. I tasti partono solo verso la finestra del
gioco, con un controllo prima di ogni tasto.

Finché non finisce non toccare tastiera e controller e non cliccare altre
finestre. Mentre gira, "Registra come …", "Copia ora", "Ripristina" e
"Recupera slot" sono disattivati.

Si ferma da solo a ogni dubbio e non preme altri tasti: il gioco non è più in
primo piano, il salvataggio o il caricamento non arriva in tempo, il consiglio
non è quello atteso, la data del mondo caricato cambia prima dell'uscita al
menu principale, viene caricato un altro mondo, il gioco si chiude o non si
legge più. Aspetta al massimo 30 secondi che il gioco venga in primo piano,
poi si ferma. Per fermarlo tu premi "Ferma"; anche chiudere la finestra di
DualML lo ferma. Nella prova sul gioco vero il clic su "Ferma" ha fermato il
passaggio subito, senza altri tasti, ma il Registro ha scritto "Passaggio
automatico fermato: il gioco non è in primo piano." invece di "Passaggio
automatico fermato: premuto «Ferma».": cliccando sulla finestra di DualML il
gioco perde il primo piano un attimo prima che il pulsante agisca. L'effetto
è lo stesso.

Se durante il passaggio il gioco scrive in uno slot che non è uno dei due
registrati, il passaggio si ferma e il Registro dice quale slot. Se il
passaggio era già finito, il Registro lo segnala con una riga "ATTENZIONE".

Alla fine il Registro dice "Passaggio automatico completato." e si sente un
suono. Se si ferma, il Registro dice perché e si sente un suono di avviso. Il
gioco resta dove il passaggio si è fermato: guarda il gioco e segui il
consiglio nello stesso riquadro, che dice come continuare a mano (per esempio
salvare, tornare al menu principale o caricare lo slot giusto). Quando il
consiglio torna a chiedere di salvare o di caricare l'altro slot puoi anche
premere di nuovo "Esegui passaggio".

Dopo qualsiasi arresto il gioco può essere rimasto dentro un menu o in un
elenco di slot: guarda il gioco prima di premere qualsiasi tasto.

Quando il menu non si legge o non è riconosciuto, la regola «menu della Master
League, cursore su Avanzamento e nessun sottomenu aperto» torna a essere tua e
non è facoltativa: se premi "Esegui passaggio" con un sottomenu aperto o con il
cursore su un'altra scheda, i tasti partono alla cieca. Nella prova con il
gioco vero questo ha creato un salvataggio in uno slot vuoto (gli slot
registrati non sono stati toccati). Quello che resta sempre tuo: non toccare
tastiera e controller finché il passaggio non finisce.

## Far nascere la coppia

La coppia nasce una volta sola, al giorno zero: due carriere nuove, senza
nessuna partita giocata e senza nessun giorno avanzato. Dopo la nascita i due
mondi sono uno solo, tranne la parte di ciascun club. Non ancora provato sul
gioco vero.

Come si fa:

1. Crea nel gioco due Master League nuove con le stesse impostazioni (stesso
   database, stessi campionati): una con il tuo club (la master), una con il
   club B (la slave).
2. Salva ognuna nel suo slot senza avanzare, con DualML aperto.
3. Registra le due: carica ogni slot e premi "Registra come master" o
   "Registra come slave".
4. Carica la master e premi "Fai nascere la coppia".

Il pulsante si vede finché i due mondi sono registrati e la coppia non è nata.
Si accende alle stesse condizioni di "Esegui passaggio" (menu della Master
League pronto, nessun passaggio e nessun ripristino in corso), ma non guarda il
consiglio: finché la coppia non è nata il consiglio resta quello delle date.

Cosa fa un clic, in quest'ordine (11 passi):

- salva e ricarica la master e controlla che il ricaricamento non la cambi
  più; se la cambia, la ricarica una seconda volta;
- passa alla slave (senza salvare di nuovo la master) e fa lo stesso;
- scrive nella slave il mondo della master con la parte del club B, la salva,
  la ricarica e la controlla;
- torna alla master, ci scrive il campionato e la rosa del club B presi dalla
  slave, la salva, la ricarica e la controlla;
- controlla che i due mondi siano uguali tranne la parte di ciascun club:
  "Coppia nata: i due mondi sono uguali, tranne la parte di …". Da qui vale
  "Coppia sincronizzata".

Prima di ogni scrittura, come nella sincronizzazione, il programma salva il
blocco del mondo (cartella `predump`) e fa una copia di sicurezza dei due
salvataggi.

I rifiuti. Prima di cominciare il programma controlla la coppia. Se qualcosa
non va, un avviso elenca ogni motivo, una riga per motivo, e non parte niente:

- "Per far nascere la coppia carica la master (slot …) e premi «Fai nascere la
  coppia».": è caricata la slave, oppure nessun mondo.
- "Non ho la fotografia aggiornata di …: carica lo slot … e salvalo nello
  stesso slot.": il programma non ha visto l'ultimo salvataggio di quel mondo
  (salvato a DualML chiuso).
- "I due mondi non sono alla stessa data (…)", "La coppia può nascere solo al
  giorno zero: …": almeno un mondo è già avanzato o ha partite giocate. Crea
  due Master League nuove e salvale senza avanzare.
- "I due salvataggi non sono stati creati con le stesse impostazioni (club o
  giocatori diversi).", "Il campionato di … ha squadre diverse nei due
  mondi.": le due carriere non vengono dallo stesso database.
- "Il campionato di … non è ancora gestito (campionati in due fasi o su anno
  solare).", "Struttura del salvataggio non riconosciuta: …": questa versione
  non sa far nascere quella coppia.
- "La coppia è già nata."

I fermi durante la nascita sono quelli di "Coppia sincronizzata", più questi:

- "Il salvataggio di … cambia ancora a ogni caricamento: nascita annullata,
  nessuna scrittura.": dopo due ricaricamenti il mondo cambiava ancora. Non è
  stato scritto niente: premi di nuovo più tardi.
- "Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla." al
  passo della master: la master non è più quella controllata all'inizio. Non è
  stato scritto niente nella master.
- "ATTENZIONE: dopo la nascita i due mondi differiscono in … punti imprevisti.
  Non giocare: chiudi il gioco e ripristina la copia n. …": la coppia resta
  ferma. Ripristina quella copia a gioco chiuso, carica e salva ogni slot, poi
  carica la master e premi di nuovo il pulsante.

Se il giro si ferma dopo che la slave è nata, il clic successivo (con la
master caricata) riparte dalla scrittura nella master. Se DualML o il gioco si
chiudono tra una scrittura e il suo controllo, il clic successivo controlla
prima quella scrittura e poi continua; con un altro mondo caricato un avviso
chiede di caricare lo slot da controllare ("C'è una scrittura nella … ancora
da controllare: carica lo slot … e premi «Fai nascere la coppia»."). Non
scrive mai sopra una scrittura non controllata.

Dalla riga di comando la nascita si fa a mano, un mondo alla volta:
`python -m dualml.syncstep fotografa` in ogni mondo dopo averlo caricato e
salvato; `python -m dualml.syncstep nascita` con la slave caricata, poi salva,
ricarica e `python -m dualml.syncstep verifica`; poi lo stesso con la master
caricata. La `verifica` della master controlla anche la coppia nata.
Prima chiudi la finestra di DualML: con la finestra aperta i comandi della riga
di comando, tranne `stato`, si rifiutano.

Coppia di prova (solo per le prove di accettazione, mai sulla tua carriera
vera). Una coppia può nascere "di prova" solo dalla riga di comando e solo al
primo passo della nascita, dove non c'è ancora nessuna coppia:
`python -m dualml.syncstep nascita --coppia-di-prova` con la slave caricata.
DualML dice la sua cartella, avvisa che cosa vuol dire e chiede il numero dello
slot della master (anche con `--si`; oppure `--conferma-slot N`). Anche uno
script di prova delle sessioni di test può scriverla. La nascita dalla finestra
non fa mai una coppia di prova, e una coppia già cominciata non lo può più
diventare. Una coppia di prova si riconosce: la finestra ha il titolo «Dual
Master League — COPPIA DI PROVA», una fascia rossa sotto i pulsanti e una riga
nel Registro; `python -m dualml.syncstep stato` lo scrive per primo. Solo su una
coppia di prova funziona `--prova-affari`; su ogni altra coppia è rifiutato. Il
file coppia.json di una coppia di prova vale solo nella cartella di DualML, con
gli slot, i club e la cartella dei salvataggi per cui è nato: copiato in
un'altra cartella, o con impostazioni diverse, la coppia resta ferma (fascia
arancione) e il Registro dice perché e cosa fare. Una versione di DualML più
vecchia di questa non conosce il segno e lo perde al primo salvataggio.

## Coppia sincronizzata

Quando la coppia è nata (la master con il tuo club e la slave con il club B
sono diventate un solo mondo), il consiglio non segue più solo le date: dice di
chi è il turno e perché, e "Esegui passaggio" fa anche la sincronizzazione.
Non ancora provato sul gioco vero.

Il pulsante si accende quando il consiglio chiede di salvare o di caricare
l'altro mondo, e anche quando dice "Sincronizzazione necessaria prima di
giocare: premi «Esegui passaggio»."; quando il consiglio è un fermo resta
spento.

Cosa fa un clic, in quest'ordine:

- rilegge il mondo caricato e la fotografia dell'altro mondo e calcola il passo
  di tutti e due. Se qualcosa ferma il giro non preme nessun tasto e non scrive
  nulla: il Registro e un avviso dicono perché;
- se un passo ha una domanda (un salto di date per il club B, un'amichevole che
  andrebbe persa) la fa una volta sola, prima di cominciare: con "No" non parte
  niente;
- scrive nel mondo caricato il suo passo ("Scrivo nel gioco…"), lo salva nel
  suo slot e lo ricarica ("Salvo e ricarico per controllare…"), poi controlla
  il mondo ricaricato ("Controllo il mondo ricaricato…");
- passa all'altro mondo, come il passaggio automatico. Con la coppia nata salva
  sempre prima di uscire, tranne quando ha appena salvato e ricaricato quel
  mondo: la casella "Salva sempre prima di uscire" qui non conta;
- nell'altro mondo fa lo stesso: scrittura, salvataggio e ricaricamento,
  controllo.

Quando un mondo non ha niente da ricevere non si scrive niente, e il
salvataggio con ricaricamento e il controllo di quel mondo si saltano. Prima di ogni scrittura il programma salva
il blocco del mondo (cartella `predump`) e fa una copia di sicurezza dei due
salvataggi ("prima della sincronizzazione" nell'elenco delle copie): il
Registro dice i loro numeri. Ogni passo aspetta una lettura del gioco fatta dopo il
passo precedente e che il menu della Master League sia pronto da 3 secondi; se dopo 60 secondi non lo è, si ferma senza scrivere.
Se tutto va bene il Registro ha solo le righe dei passi e alla fine si sente un
suono.

Cosa vogliono dire i fermi. Dopo qualsiasi fermo non parte nessun altro passo
e non viene premuto nessun altro tasto; si sente un suono di avviso.

- "Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla.",
  "Il menu della Master League non è pronto: non scrivo nulla.", "Nessuna
  Master League caricata, oppure più di una: non scrivo nulla.": non è stato
  scritto niente. Segui il consiglio e premi di nuovo.
- "Copia di sicurezza non riuscita (…): non scrivo nulla.": non è stato scritto
  niente. Controlla che la cartella delle copie e la cartella `predump` si
  possano scrivere (unità collegata, disco non pieno).
- "Scrittura NON riuscita. Niente è stato salvato: esci dal gioco senza salvare
  e ricarica lo slot …": la memoria del gioco può essere cambiata a metà. Non
  salvare: esci senza salvare. La coppia resta ferma finché non ripristini una
  copia con "Ripristina" (a gioco chiuso).
- "ATTENZIONE: dopo il ricaricamento il mondo non è quello scritto (…
  differenze impreviste). Non giocare: chiudi il gioco e ripristina la copia
  n. …": il salvataggio non è quello atteso. La coppia resta ferma finché non
  ripristini quella copia.
- "La scrittura di prima non era stata salvata: la rifaccio.": la scrittura non
  è arrivata nel salvataggio, niente è rotto. Premi di nuovo "Esegui passaggio":
  ricalcola il passo e lo riscrive.
- «Ferma», la chiusura della finestra, un salvataggio in uno slot che non è
  della coppia, un passaggio fermato: il giro si ferma dove si trova. Guarda il
  gioco e segui il consiglio.

Se DualML o il gioco si chiudono tra una scrittura e il suo controllo, la
scrittura non viene mai data per buona: alla riapertura, con quel mondo
caricato, il consiglio dice "Sincronizzazione necessaria prima di giocare" e
"Esegui passaggio" lo salva e lo ricarica (se serve) e poi lo controlla. Con
l'altro mondo caricato il consiglio è un fermo che chiede di caricare lo slot
del mondo da controllare; nel menu principale o a gioco chiuso il consiglio
chiede di caricare quello slot. Nessun turno si basa su una scrittura non
controllata.

Le classifiche. Dopo il passaggio nella slave, classifiche, marcatori e assist a
schermo restano quelli della slave fino alla prossima giornata. Il programma sa
anche copiare nella slave quelli della master, subito dopo la scrittura e prima
del salvataggio con ricaricamento ("Copio le classifiche della master nella
slave…"); il controllo dopo il ricaricamento guarda anche le classifiche
copiate. Questa copia è stata provata una sola volta sul gioco: per ora è
spenta e la finestra non la fa. Si accende solo dopo una nuova prova sul gioco
(su copie di prova, con `python -m dualml.syncstep tabelle --prova-tabelle`) e
solo se lo decidi tu. Quando sarà accesa, prima di copiare il programma salva le
classifiche della slave (`sync\tabelle_prima.bin.z`) e fa una copia di sicurezza
dei due salvataggi; il Registro può dire:

- "Classifiche, marcatori e assist della master copiati nella slave (…
  competizioni).";
- "… classifiche della master non hanno un posto nella slave: lì restano quelle
  della slave fino alla prossima giornata.";
- "Manca la fotografia delle classifiche della master: nella slave restano
  indietro fino alla prossima giornata.": la copia non si fa, il resto del
  passaggio sì;
- "Le classifiche non sono state copiate. Il trapianto è già scritto: salva nel
  gioco e ricarica come sempre.": sotto la riga che dice perché la copia non si
  è fatta;
- "ATTENZIONE: dopo il ricaricamento le classifiche della slave non sono quelle
  scritte. Non giocare: chiudi il gioco e ripristina la copia n. …": la coppia
  resta ferma finché non ripristini quella copia;
- "ATTENZIONE: dopo il ricaricamento le classifiche del gioco non si trovano in
  memoria, quindi quelle scritte non si possono controllare. …": come sopra.

## Affari tra i due club

Un affare tra i tuoi due club (cessione, scambio con conguaglio, prestito di 6
mesi o di 1 anno, con o senza diritto di riscatto) si fa dalla finestra di
DualML, con la master caricata: pulsante «Affare tra i due club». In alto c'è
l'elenco degli affari della coppia («Affari della coppia»), con il numero, il
tipo, il giocatore e a che punto è; sotto, il modulo per un affare nuovo
(«Nuovo affare»). Il modulo compare solo quando i due mondi sono alla stessa
data, la rosa del club B è già stata riportata nella master, il mercato è
aperto (il riscatto si può esercitare a qualunque data) e non c'è un altro
affare in corso; altrimenti al suo posto c'è il motivo.

Un affare si fa in due pressioni di «Esegui passaggio»: la prima lo scrive
nella master e lo controlla, la seconda lo porta nella slave e lo controlla.
Fra le due non avanzare in nessuno dei due mondi e non cambiare niente nella
rosa del club B: se la rosa nella slave cambia, l'affare non si porta più e
DualML dice quale copia ripristinare.

Un affare registrato e non ancora scritto si toglie con «Annulla l'affare». Il
riscatto di un prestito si esercita con «Esercita il riscatto»; 30 giorni prima
della fine del prestito lo ricorda una riga sotto il consiglio. Gli anni di
contratto se riscattato li scegli tu: la finestra mostra la data che verrà
scritta.

Gli importi si scrivono in yen, come li mostra il gioco (per esempio 46012500
oppure 46.012.500): accanto a ogni campo la finestra mostra l'importo che ha
letto («= ¥46.012.500»). Il gioco conta il denaro a multipli di ¥12.500: un
importo che non lo è (per esempio «46» scritto per 46 milioni) viene rifiutato,
con gli importi validi più vicini, e l'affare non si registra. Il costo di
trasferimento può essere 0 (il giocatore passa senza costo); un ingaggio no.

Per ora ogni tipo di affare è spento: nella finestra, sotto «Tipi di affare»,
compare in grigio con la scritta «non ancora provato sul gioco» e «Conferma»
resta spento. Si accende un tipo alla
volta, dopo la sua prova sul gioco. Costo di rescissione, bonus e solidarietà
restano a «No»: DualML non li sa ancora scrivere.

Se ripristini una copia di sicurezza, gli affari scritti dopo quella copia
vengono tolti dall'elenco, e il Registro lo dice; un affare solo registrato
(non ancora scritto) viene tolto da ogni ripristino, anche da «Recupera slot»;
un affare già portato nella slave dopo quella copia torna «scritto nella
master» e si porta di nuovo nella slave con «Esegui passaggio». Se la copia non
permette di capire quali affari contiene, DualML si ferma e dice quale copia
ripristinare.

Durante questo fermo, e solo allora, nel riquadro «Passaggio tra mondi» compare
anche il pulsante «Dimentica gli affari»: è l'altra uscita, al posto del
ripristino. Chiede conferma ed elenca gli affari con quello che DualML ne
sapeva; con «Sì» DualML toglie quegli affari dal suo elenco e riprende, e il
Registro scrive una riga per ogni affare dimenticato. Non li annulla nei
salvataggi: quello che un affare ha già scritto in un mondo resta lì, e se un
affare è in un mondo e non nell'altro DualML non lo porta più nell'altro. Usalo
solo se nel gioco ogni affare c'è in tutti e due i mondi o in nessuno dei due;
altrimenti ripristina un'altra copia. Se più avanti ripristini una copia fatta
prima di aver dimenticato gli affari, DualML può rimetterli nell'elenco, e il
Registro lo dice. «Recupera slot» di una copia fatta prima di aver dimenticato
gli affari viene invece rifiutato, perché DualML non sa più in quali mondi ci
sono; lo stesso vale per le copie fatte dopo, fino a quando ripristini con
«Ripristina» una copia di prima di aver dimenticato gli affari. Il messaggio
dice da quale copia in poi si può recuperare un solo slot. Altrimenti
ripristina tutta una copia con «Ripristina»: torna a quella copia anche l'altro
slot, e quello che hai giocato dopo in quel mondo si perde. Da riga di comando
è `python -m dualml.syncstep affare dimentica`.

Ogni ripristino che toglie o cambia degli affari è ricordato da DualML insieme
alla sua copia «prima del ripristino»: se ripristini con «Ripristina» proprio
quella copia, gli affari tornano com'erano prima di quel ripristino. «Recupera
slot» di una copia di prima di un ripristino che ha cambiato degli affari viene
rifiutato: ripristina tutta la copia con «Ripristina».

I fermi di un affare e cosa fare. Nessuno di questi scrive niente; il motivo è
nella finestra degli affari o nel consiglio, e nel Registro.

- «Affare n. … registrato: premi «Esegui passaggio» per scriverlo nella
  master.» e «Affare n. … scritto nella master: premi «Esegui passaggio» per
  portarlo nella slave.»: non sono fermi, sono le due pressioni. Premi «Esegui
  passaggio» e non avanzare.
- «L'affare n. … è stato registrato il …, ma … ora è a un'altra data»: l'affare
  non si può più scrivere. Toglilo con «Annulla l'affare» e, se vuoi,
  registralo di nuovo.
- «L'affare n. … (…) non si scrive dalla finestra: la funzione non è ancora
  provata sul gioco.»: toglilo con «Annulla l'affare».
- «L'affare n. … non si può scrivere: la rosa di … occupa già tutti i 40
  posti …» o «… una delle tabelle che DualML scrive per chi arriva non ha più
  posti liberi», alla prima pressione (nella master): cedi o svincola un
  giocatore di quel club e premi di nuovo «Esegui passaggio», oppure toglilo con
  «Annulla l'affare».
- «… DualML non riesce a riconoscere con certezza un posto da liberare …» o «…
  ha ancora delle righe nella rosa di …», alla prima pressione (nella master):
  toglilo con «Annulla l'affare».
- Uno di questi fermi alla seconda pressione (nella slave): l'affare è già
  scritto nella master; chiudi il gioco, ripristina la copia che il messaggio
  indica (di prima che l'affare fosse scritto nella master) e registralo di
  nuovo.
- «L'affare n. … è scritto nella master, ma la master e la slave non sono più
  insieme alla data dell'affare …»: non avanzare in nessuno dei due mondi;
  chiudi il gioco, ripristina la copia che il messaggio indica (di prima che
  l'affare fosse scritto nella master) e registralo di nuovo.
- «L'affare n. … risulta scritto nella master, ma il mondo della master non
  contiene la sua scrittura …»: nella slave non si scrive nulla; chiudi il
  gioco, ripristina la copia che il messaggio indica (di prima che l'affare
  fosse scritto nella master) e registralo di nuovo.
- «L'affare n. … è scritto nella master e aspetta la slave, ma intanto la IA
  della master ha spostato giocatori di …»: chiudi il gioco e ripristina la
  copia di sicurezza di prima che l'affare fosse scritto nella master.
- «Il prestito di … da … non è uguale nella master e nella slave»: un affare non
  ancora portato nella slave, o un riscatto fatto nei menu del gioco. Chiudi il
  gioco e ripristina una copia di sicurezza di prima dell'affare o del
  riscatto.
- «… la rosa di … nella slave non è più quella che la master ha visto …»: chiudi
  il gioco, ripristina la copia che il messaggio indica e registra di nuovo
  l'affare.
- «Recupero non eseguito, niente è stato toccato. La copia n. … è di prima
  dell'affare n. …»: «Recupera slot» rimetterebbe la master a prima dell'affare
  e lascerebbe la slave com'è. Ripristina tutta la copia con «Ripristina».
- «Recupero non eseguito, niente è stato toccato. La copia di sicurezza n. … è
  di prima di un ripristino che ha cambiato l'affare n. …»: lo slot recuperato e
  l'altro non sarebbero d'accordo su quell'affare. Ripristina tutta la copia con
  «Ripristina».
- «ATTENZIONE: la copia ripristinata non dice se contiene gli affari n. …»:
  chiudi il gioco e ripristina con «Ripristina» la copia di sicurezza che il
  messaggio indica (quella «prima del ripristino» rimette gli affari com'erano).
- «Il prestito di … doveva finire il …, ma in un mondo non è finito»: chiudi il
  gioco e ripristina una copia di sicurezza di prima di quella data, come dice
  il messaggio.

## Ripristino di un dump

Regola: il ripristino è un ultimo rimedio, da usare solo con un dump **della
stessa data** del mondo caricato nel gioco. È il caso per cui serve: dopo
l'ultimo salvataggio hai cambiato qualcosa nei menu, senza "avanti", e un
passaggio è uscito senza salvare. Con un dump di un'altra data non usarlo su
una carriera a cui tieni. In ogni caso tieni una copia dei salvataggi.

Cosa è stato provato, sul gioco vero, il 29/11/2026, sulle carriere di prova
(i dettagli sono in `docs/re-notes.md`, "Prova del ripristino di un dump" e
"Prova finale della fase 2c"):

- in tutte le prove il blocco in memoria è diventato identico al dump (nella
  prova finale tranne gli 8 byte descritti sotto) in circa un secondo e il
  gioco non si è bloccato;
- **stessa data: ha funzionato, ma due prove non sono una garanzia.**
  Prima prova in AS Roma, con tre modifiche di tipo diverso: portiere
  titolare, modulo, giocatore messo nella lista dei trasferimenti. Sono
  tornate tutte e il resto del mondo non è cambiato; salvate dal gioco,
  c'erano ancora dopo il ricaricamento, e un "avanti" dopo non ha mostrato
  niente di rotto. Seconda prova (prova finale) in Frosinone, con il comando
  nella versione che conserva gli 8 byte: il modulo cambiato era andato perso
  con un passaggio partito dal consiglio di caricamento; ripristinato il dump
  di quel passaggio, il modulo è tornato, è stato salvato dal gioco e c'era
  ancora dopo il ricaricamento (nessun "avanti" dopo). Non provati: rinnovi
  di contratto, acquisti e cessioni conclusi, allenamento;
- **altra data (in mezzo c'è stato un "avanti"): non affidabile.** Provato
  due volte (AS Roma e Frosinone). Il mondo che ne esce è misto: calendario,
  risultati, rosa e messaggi tornano quelli del dump, ma la classifica del
  campionato resta quella del mondo che avevi caricato prima del ripristino,
  anche nella posizione dell'avversario mostrata in "Programma". Se salvi,
  questo stato misto finisce nel file dello slot e si ricarica così. La
  classifica è tornata coerente solo dopo un altro "avanti" con una giornata
  di campionato, e non si sa cos'altro resti indietro (trattative, bilancio,
  statistiche e coppe non sono stati controllati).

Cosa non torna con il ripristino:

- la classifica del campionato, quando le date sono diverse;
- le trattative in corso: non stanno nel blocco;
- tutto quello che il gioco tiene fuori dal blocco della Master League.

Rimette nella memoria del gioco uno dei dump della cartella `predump` (vedi
"Dump prima del passaggio"). È un comando da terminale, non un pulsante: la
finestra non lo usa. Il gioco gira come
amministratore, quindi apri il terminale come amministratore, nella cartella
di DualML:

    python -m dualml.restoredump

senza argomenti elenca i dump, una riga per dump: numero, mondo, data del
mondo e ora del dump.

    python -m dualml.restoredump 3

ripristina il dump n. 3. Al posto del numero puoi dare il percorso di un file
`NNNNNN.bin.z` copiato altrove, con il suo `NNNNNN.json` accanto. Con `--si`
in più il comando non chiede la conferma (serve per le prove).

Come si usa: carica nel gioco la Master League del dump, fermati sul menu della
Master League, poi lancia il comando. DualML può restare aperto, ma non deve
essere in corso un passaggio automatico.

Prima di scrivere controlla tutto, in quest'ordine; al primo controllo che non
va si ferma, non scrive nulla e dice perché:

- il gioco è avviato: altrimenti "Il gioco non è avviato.";
- il gioco si può leggere: altrimenti "Avvia questo comando come
  amministratore.";
- nel gioco c'è una sola Master League caricata (il menu principale non
  basta): altrimenti "Nessuna Master League caricata, oppure più di una:
  carica il mondo giusto e fermati sul menu.";
- il dump si legge ed è intatto (la sua impronta corrisponde): altrimenti
  "Dump n. 3 non leggibile o alterato.";
- il dump è dello stesso club caricato nel gioco: altrimenti "Il dump è di …,
  nel gioco c'è …: carica il mondo giusto.";
- il menu della Master League è pronto: altrimenti "Il menu della Master
  League non è pronto.". Se il menu non si riesce a leggere questo controllo
  non si fa, e tocca a te essere sul menu (il comando si ferma solo se più
  avanti il menu risulta non pronto). Se invece alla prima lettura il menu
  era pronto, deve risultare pronto anche dopo la conferma e subito prima di
  scrivere: un menu che a quel punto non si riesce a leggere basta per
  fermarsi;
- DualML non sta eseguendo un passaggio automatico: altrimenti "DualML sta
  eseguendo un passaggio automatico: aspetta che finisca.". Durante un
  passaggio (dal clic, prima del dump) DualML tiene nella sua cartella il
  file `auto.lock` e lo cancella alla fine, o subito se il passaggio non
  parte; se DualML si chiude male il file resta, ma dopo 5 minuti non
  blocca più (se l'orologio del PC è stato portato indietro, 5 minuti
  dopo l'ora scritta nel file; in caso di dubbio cancella `auto.lock` a
  mano con DualML chiuso).

Poi mostra il mondo e la data nel gioco e nel dump, per esempio:

    Nel gioco: AS Roma al 05/08/2026
    Nel dump:  AS Roma al 12/08/2026

e chiede di scrivere `ripristina`. Prima di rispondere leggi le due righe e
confronta le date:

- stessa data: scrivi `ripristina`;
- date diverse: il comando scrive anche "ATTENZIONE: le date sono diverse.
  Dopo il ripristino la classifica resterà quella della data caricata nel
  gioco fino al prossimo «avanti».". Oltre alla classifica non si sa
  cos'altro resti indietro (vedi sopra). Scrivi qualsiasi altra cosa (per
  esempio `no`) per annullare, a meno che tu non accetti un mondo misto.

Qualsiasi risposta diversa da `ripristina`: "Annullato." e non scrive nulla.
Con `--si` l'avviso sulle date compare lo stesso, ma il comando non aspetta la
risposta. Dopo la conferma rifà tutti i controlli; se nel frattempo il gioco è
cambiato dice "Il gioco è cambiato mentre aspettavo la conferma: non scrivo
nulla.".

Prima di scrivere salva il blocco che c'è adesso nel gioco come nuovo dump
("Blocco attuale salvato come dump n. 8."); se non ci riesce non scrive nulla.
Questo salvataggio non cancella mai il dump che stai ripristinando, anche se è
il più vecchio: per questo in `predump` possono restare 11 dump fino al dump
successivo. Subito prima di scrivere controlla ancora che nel gioco ci sia lo
stesso blocco, dello stesso club e alla stessa data, che non sia partito un
passaggio automatico e che il menu sia ancora pronto (come sopra); se no si
ferma senza scrivere (il dump appena salvato resta).

Poi scrive il dump al posto del blocco della Master League, lo rilegge e lo
confronta. Solo 8 byte, che il gioco riscrive a ogni caricamento, restano come
il gioco li ha in quel momento; il confronto finale controlla tutto il resto.
Questa scelta è stata aggiunta dopo le prime prove, che hanno scritto anche
quegli 8 byte, ed è stata provata sul gioco vero nella prova finale del
29/11/2026 (una volta, alla stessa data): dopo il ripristino la memoria era
uguale al dump tranne quegli 8 byte, rimasti quelli del gioco, e il gioco ha
continuato per 3 minuti tra menu, salvataggio, uscita e ricaricamento senza
problemi (dettagli in `docs/re-notes.md`, "Prova finale della fase 2c").
Alla fine dice una di queste righe:

- tutto uguale e stessa data: "Ripristino completato. Controlla il menu del
  gioco, poi salva dal gioco nello slot giusto.". Controlla calendario e
  rosa, salva dal gioco nello slot giusto, poi esci e ricarica prima di
  giocare;
- tutto uguale ma date diverse: "Ripristino completato. Le date erano
  diverse: la classifica è rimasta quella di prima. Non salvare se tieni a
  questa carriera.". Se tieni a quella carriera non salvare: esci senza
  salvare e ricarica, perché il salvataggio scriverebbe nello slot il mondo
  misto;
- in entrambi i casi "completato" vuol dire solo che il blocco in memoria è
  uguale al dump tranne quegli 8 byte, non che il mondo sia tornato tutto
  com'era (vedi "Cosa non torna con il ripristino" sopra). Finché non salvi
  dal gioco il ripristino sta solo in memoria: se esci senza salvare il gioco
  torna all'ultimo salvataggio;
- scrittura fallita o rilettura diversa: "Ripristino NON riuscito: la memoria
  non corrisponde al dump. Per tornare indietro: ripristina il dump n. 8,
  oppure esci senza salvare e ricarica.". Il comando non riprova da solo.

Limiti:

- scrive solo il blocco della Master League (25 MB), tutto intero tranne
  quegli 8 byte, e niente fuori da quel blocco;
- il gioco non sa di essere stato riscritto: subito dopo il ripristino la
  schermata del menu mostra ancora il mondo di prima, finché non apri e chiudi
  un menu. Per questo controlla calendario e classifica prima di salvare;
- nella prova (blocco letto a menu fermo ogni 30 s, per 90 s e per 30 s) il
  gioco non ha cambiato da solo nessun byte del blocco, quindi il confronto
  dopo la scrittura non dà falsi "NON riuscito".
