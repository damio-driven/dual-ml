# Dual Master League

Programma di appoggio per tenere due Master League (due salvataggi) in
SP Football Life 2027. Copre la base e la sicurezza (stato del gioco, copie
di sicurezza) e il passaggio guidato tra i due mondi.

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

Il programma legge soltanto la memoria del gioco e non ci scrive mai.
Scrive solo nella sua cartella e, quando premi
"Ripristina" a gioco chiuso, nei file di salvataggio. Nella sua cartella ci
sono `dualml.json` (le impostazioni), `backups` (le copie di sicurezza),
`stato.json` (cosa contiene ogni slot e l'ultimo salvataggio giusto di ogni
mondo) e `snapshots\` (le copie del mondo salvato).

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
