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
