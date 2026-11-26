# Dual Master League

Programma di appoggio per tenere due Master League (due salvataggi) in
SP Football Life 2027. Questa è la fase 1: base e sicurezza.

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

Se avvii DualML senza i diritti di amministratore, la finestra mostra il
messaggio "gioco avviato come amministratore: avvia DualML come
amministratore" e non può leggere il gioco.

Serve Python 3.13 installato. Non serve installare altro.

## Dove stanno le copie

Nella cartella `backups` accanto a `DualML.pyw`. Ogni copia ha una
cartella numerata con i file dei salvataggi.

## Il gioco non viene toccato

Il programma legge soltanto la memoria del gioco e non ci scrive mai.
Scrive solo nella sua cartella (`dualml.json`, `backups`) e, quando premi
"Ripristina" a gioco chiuso, nei file di salvataggio.
