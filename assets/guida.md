<!--
Guida di Bonkest: mostrata in Impostazioni → Guida (SettingsView in ui_court.py).
Ogni titolo "## " diventa una sezione apribile; il testo è Markdown.
La riga [[TABELLE_PUNTEGGI]] viene sostituita dalle tabelle di assets/rules.json.
Quando cambia una regola (codice o database), aggiorna anche questa pagina.
-->

## Il campionato

Bonkest è una lega privata di fantabasket NBA a **8 squadre**.

- **Stagione:** 24 giornate, dal 21 ottobre al 12 aprile, cioè la regular season NBA. Non ci sono playoff:
  vince chi è primo in classifica alla fine dell'ultima giornata.
- **Giornata:** di solito una settimana, **dal mercoledì al martedì** (date italiane). Le partite NBA si
  giocano di notte per noi: una partita del martedì americano conta per il mercoledì italiano.
- **Sfide:** ogni giornata la tua squadra affronta un'altra squadra. Vince chi fa il punteggio di squadra più alto.
- **Classifica:**
  - **+1** punto per ogni sfida vinta;
  - **+0,2** punti alla squadra (o alle squadre, a pari merito) con il miglior punteggio della giornata (**MP**).
- Colonne della classifica: **Pt** punti classifica, **V** vittorie, **P** sconfitte, **MP** giornate con il
  miglior punteggio, **PF** punti fatti, **PS** punti subiti.
- A pari punti in classifica non c'è uno spareggio: con i decimali dei punteggi è quasi impossibile.
- **Sfida in parità** (stesso punteggio, decimali compresi): la vittoria va alla squadra **più indietro in
  classifica** all'inizio della giornata.
- **Quota e premi:** iscrizione **20 €** a testa. Premi: **100 €** al primo, **40 €** al secondo,
  **20 €** al terzo.

## Punteggi

Ogni giocatore prende un **fanta-punteggio** per ogni partita NBA, calcolato dal suo tabellino:

[[TABELLE_PUNTEGGI]]

- **Dalla giornata 8** rubata e stoppata valgono **+2** (prima +2,5) e la palla persa **-2** (prima -1,5).
  Le giornate 1-7 restano con i punteggi di allora. La tabella *Giocatori* e il punteggio di ogni partita usano
  i valori nuovi per tutta la stagione, così i giocatori si confrontano con le regole di oggi.

- **Bonus a scaglioni:**
  - triple: da 3 triple in su prendi un punto per tripla (3 triple +3, 4 triple +4…);
  - punti: da 30 punti in su prendi un punto ogni 10 (30 punti +3, 40 punti +4…).
- **Doppie doppie:** contano punti, rimbalzi, assist, rubate e stoppate a quota 10 o più. Vale solo il bonus
  più alto: una tripla doppia dà +10, non +5 e +10.
- **Ordine del calcolo:** il **+5%** della vittoria si applica a tutto il punteggio della partita, bonus compresi.
  Il **-5** dei 6 falli si toglie dopo.
- **Più partite in una giornata:** conta solo la **migliore partita** del giocatore, non la somma.
- **Punteggio della squadra:** somma dei punteggi dei giocatori, ciascuno moltiplicato per il suo ruolo:

| Ruolo | Posti | Vale |
|---|---|---|
| Titolari | 5 | ×1 |
| Sesto uomo | 1 | ×1 |
| Panchina | 4 | ×0,75 |
| Tribuna | 5 | ×0 (non conta) |

- **Quando si aggiornano:** i punteggi arrivano **ogni mattina verso le 8**, quando sono finite le partite
  della notte. Se una partita finisce molto tardi, l'aggiornamento si ripete alle 9.

## La formazione

- **Rosa:** **15 giocatori**. Ogni giornata li dividi in 5 titolari, il sesto uomo, 4 in panchina e 5 in tribuna.
- **Moduli:** i 5 titolari seguono un modulo, scritto come guardie-ali-centri:
  - **2-2-1** (quello di partenza);
  - **3-1-1**, **1-3-1**, **2-1-2**, **1-2-2**.
- **Ruoli:** un giocatore con due ruoli (per esempio guardia-ala) può occupare il posto di tutti e due. Il sesto
  uomo, la panchina e la tribuna possono avere qualsiasi ruolo.
- **Scadenza dei cambi:** puoi cambiare la formazione della **giornata successiva** fino alle **23:59 della
  vigilia** del suo inizio (di solito il martedì sera). Durante la giornata la formazione è bloccata.
  - Il salvataggio vale anche per le giornate dopo, finché non la cambi di nuovo.
- **Sostituzione automatica:** a fine giornata, se un titolare o il sesto uomo **non è mai sceso in campo**,
  entra al suo posto un giocatore della **tribuna**:
  - al massimo **una** sostituzione per squadra e per giornata;
  - entra il **primo** giocatore della tribuna, nell'ordine in cui li hai messi, che ha giocato almeno una
    partita nella giornata ed è **compatibile**;
  - compatibile con un titolare: ha il ruolo richiesto da quel posto del modulo. Compatibile con il sesto uomo:
    ha almeno un ruolo in comune con lui;
  - i giocatori in panchina non vengono sostituiti;
  - **conviene ordinare la tribuna** mettendo per primi i giocatori che vuoi far entrare.
- Nella card del giocatore, una **freccia verde** indica chi entra, una **rossa** chi esce. Durante la giornata
  le frecce mostrano la sostituzione prevista con i dati del momento.

## Come si usa l'app

- **Squadra:** la tua formazione della giornata con il punteggio totale.
  - Ogni card mostra ruolo, squadra NBA, un pallino per partita (pieno = giocata, ambra = in corso,
    vuoto = da giocare) e il punteggio già moltiplicato per il ruolo. Per la tribuna il punteggio è tra
    parentesi e non conta.
  - Il badge **OUT** (rosso) o **DTD** (giallo, "day-to-day": in dubbio) indica un infortunio.
  - **Tocca una card** per vedere le partite della giornata: risultato, orario e punteggio di ogni partita.
    In ambra la partita migliore, quella che conta. **N.G.** = non ha giocato. Il pulsante **Tabellini** apre
    le statistiche di ogni partita della stagione (vedi *Tabellini* qui sotto).
  - Quando i cambi sono aperti: scegli il **modulo** dal menu e usa il pulsante in alto a sinistra della card per
    scambiare due giocatori. Poi premi **Salva** (o **Annulla** per tornare all'ultimo salvataggio).
- **Calendario:**
  - *Calendario Lega*: le sfide di ogni giornata con i risultati. **Tocca una sfida** (giornata in corso o già
    giocata) per vedere formazione e punteggi delle due squadre in quella giornata. In alto scegli la giornata
    e la sfida; nel risultato tocca il nome di una squadra per vederne il campo. Cambiando giornata resti sulla
    squadra che stavi guardando. La freccia torna al calendario. Le formazioni delle giornate future restano nascoste;
  - *Calendario NBA*: le partite NBA giorno per giorno, con orari italiani e risultati.
- **Classifica:** la classifica del campionato.
- **Ricerca:**
  - *Giocatori*: tutti i giocatori NBA con le statistiche della stagione. Tocca un'intestazione per
    ordinare, usa i filtri per nome, ruolo e free agent. Il pulsante **?** spiega le colonne. Tocca un nome
    per le azioni: **Tabellini** o **Offerta**;
  - *Mercato*: le offerte di scambio (vedi la sezione Mercato).
- **Impostazioni:** *Gestione Profilo* (nome utente, password, nome della squadra, uscita) e questa *Guida*.
- **Tabellini:** le statistiche di ogni partita della stagione di un giocatore, in due pagine. *Partite*: la tabella
  delle partite raggruppate per giornata (dalla più recente), con l'intestazione ferma. *Riepilogo*: le medie, l'FP medio in casa e in trasferta, il **punteggio di giornata** medio (la partita migliore di ogni giornata conclusa, anche diviso per numero di partite nella giornata) e il grafico dell'FP partita per
  partita (divisori e etichette G1, G2… per le giornate; tocca un punto per data, avversario e FP esatto; con tante partite il grafico scorre di lato), con la linea della media delle ultime 5 partite; il cerchio ambra segna in ogni giornata la partita migliore, quella che conta per il punteggio di giornata. **DNP** = partita della sua squadra in cui non è
  sceso in campo. *Tutte le colonne* aggiunge risultato, rubate, stoppate, palle perse, tiri e +/-.
  L'FP usa i pesi di punteggio attuali: nelle giornate 1-7 può differire da quello usato allora.

## Mercato

- **Finestre:** si apre una finestra di mercato ogni due giornate, alla fine delle giornate **6, 8, 10, …, 22**.
  La finestra chiude il **martedì alle 20:00**, l'ultimo giorno della giornata. I nuovi giocatori giocano dalla
  giornata successiva.
- **Offerta:** "cedo un giocatore della mia rosa, prendo un **free agent**", cioè un giocatore che non è in
  nessuna rosa.
  - Il modo più rapido: in *Ricerca → Giocatori* tocca il nome di un free agent → **Offerta**. Si apre il
    Mercato con il nome già scritto e scegli solo chi cedere.
  - Puoi fare fino a **9 offerte** per finestra (numero di squadre + 1). Puoi annullarle finché la finestra è
    aperta.
- **Ordine di preferenza:** le offerte valgono nell'ordine in cui le hai fatte, la prima è la preferita.
- **Alla chiusura:**
  - si parte dall'**ultima squadra in classifica** e si sale fino alla prima;
  - ogni squadra ottiene la sua **prima offerta ancora possibile**, e **al massimo uno scambio per finestra**;
  - un'offerta non è più possibile se il free agent è già stato preso da una squadra venuta prima, oppure se
    dopo lo scambio la rosa non avrebbe almeno una guardia, un'ala e un centro (tre giocatori diversi).
- **Segretezza:** le offerte sono segrete fino alla chiusura. Dopo vedi i tuoi esiti e gli scambi di tutti.
- **Scambi tra squadre:** sono previsti ma non ancora disponibili. In arrivo.

## Domande frequenti

**Il punteggio di un giocatore è "-". Perché?**
La sua squadra NBA non ha ancora giocato nella giornata. Dopo la partita, il punteggio arriva con
l'aggiornamento delle 8 del mattino.

**Un giocatore ha 0 punti ma la sua squadra ha giocato.**
Non è sceso in campo (era infortunato o non è stato fatto entrare). Se era titolare o sesto uomo, a fine
giornata può scattare la sostituzione automatica.

**Ho salvato la formazione ma non vedo i cambi nella giornata in corso.**
I cambi valgono dalla giornata **successiva**: quella in corso è bloccata.

**I dati non sono aggiornati.**
L'app scarica i dati all'avvio. Chiudila e riaprila; senza connessione mostra gli ultimi dati scaricati.

**Ho dimenticato la password.**
Non si può recuperare: chiedi all'amministratore della lega di impostarne una temporanea, poi cambiala da
*Impostazioni → Gestione Profilo*.
