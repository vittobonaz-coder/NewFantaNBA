# Allineare il calendario NBA (`tools/allinea_calendario_nba.py`)

## A cosa serve

Le partite NBA della stagione sono state caricate una volta sola in `nba_games` da `setup_fanta_championship.py`
(26/10/2026). Il cron le aggiorna solo in parte:
- il *daily* aggiorna le date appena giocate;
- il *rollover* aggiorna le date della giornata che sta per iniziare;
- nessuno dei due cancella le partite che ESPN ha tolto.

Quando l'NBA cambia il calendario futuro, per esempio con i turni a eliminazione della NBA Cup, partite di
recupero o cambi d'orario, si lancia questo script. Confronta `nba_games` con ESPN (la stessa fonte del cron),
dalla data di oggi a fine stagione, e corregge le differenze.

Come arriva alle app: `nba_games` → parte `calendar` dello snapshot (`app_snapshot`, rigenerata da `record_run`)
→ webapp e app installate. Le app la riscaricano quando trovano in `cron_runs` un run più recente dei loro dati.
Quindi **non serve una nuova versione dell'app**.

Lo script non tocca le date delle giornate (`matchups`), i punteggi, le formazioni né `market_windows`.

## Procedura

1. **Prova.** Lancia:
   ```powershell
   python tools/allinea_calendario_nba.py
   ```
   - **Cosa fa:** legge il database e ESPN, non scrive nulla.
   - **Cosa vedrai:** tre elenchi, con giornata fantasy (GW) e orario italiano per ogni partita.
     - `+`: partite da aggiungere;
     - `~`: partite da aggiornare, con il campo prima → dopo;
     - `-`: partite da cancellare.
   - **Se va storto:** con "ESPN non ha restituito partite" o "Più di 10 partite da cancellare", ESPN ha
     probabilmente risposto male. Riprova più tardi.
2. **Applica.** Se gli elenchi ti tornano, lancia:
   ```powershell
   python tools/allinea_calendario_nba.py --applica
   ```
   - **Cosa fa:**
     - scrive le partite nuove e quelle cambiate (upsert: inserisce o aggiorna in base a `game_id`);
     - cancella le partite non più su ESPN, ma solo se non ancora giocate;
     - registra un run `manual` e rigenera lo snapshot.
   - **Serve:** la chiave segreta nel `.env`.
   - **Cosa vedrai:** "Scritte N partite, cancellate M", poi "Snapshot per le app aggiornato: {...}" e "Fatto".
   - **Se va storto:**
     - se compare "snapshot non aggiornato", esegui nello SQL Editor `select public.record_run('manual', true);`;
     - se la scrittura fallisce a metà, rilancia: l'upsert si può ripetere senza danni.
3. **Verifica.** Rilancia la prova del passo 1: deve dire "Calendario già allineato". Poi apri l'app (web o
   installata), Campionato → giornata 7 e 8, e controlla le partite nuove.

## NBA Cup 2026 (stagione 2026-27)

Decisione della lega (29/11/2026): **la finale della Cup conta per i punteggi fantasy**, anche se per l'NBA non
conta nelle statistiche di stagione. Il cron prende tutti i tabellini della data, quindi non serve cambiarlo.

Quando rilanciare lo script (prova, poi `--applica`):
- **subito:** 11 partite di recupero nella GW 7, 11 nella GW 8, squadre dei quarti, 2 semifinali al posto del
  vecchio segnaposto, 4 cambi d'orario;
- **domenica 6/12, dopo i quarti:** squadre delle semifinali (le date NBA possibili sono l'8 e il 9/12, sempre
  nella GW 8), prima della scadenza dei cambi della GW 8 (8/12 alle 23:59);
- **giovedì 10/12, dopo le semifinali:** squadre della finale (11/12 NBA, GW 8).
