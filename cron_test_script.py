"""
Cron job dei punteggi (GitHub Actions, lanciato da Supabase pg_cron).

  python cron_test_script.py daily      ogni mattina alle 8 italiane: scarica i tabellini e aggiorna i punteggi
                                        (lanciato alle 06, 07 e 08 UTC; alle 9 riprova solo se serve, vedi daily_due)
  python cron_test_script.py rollover   ogni sera alle 23:59 italiane: se domani inizia una nuova
                                        giornata, chiude quella di oggi e azzera la successiva
                                        (lanciato alle 21:59 e alle 22:59 UTC, prosegue solo dalle 23:59)
  python cron_test_script.py injuries   ogni sera (21:10 e 22:10 UTC): aggiorna gli infortuni da ESPN

Sostituzione automatica (al massimo una per squadra: un titolare o il sesto uomo mai scesi in campo
  sostituito dal primo giocatore della tribuna, in ordine di slot, che ha giocato ed è compatibile):
  eseguite dal daily che elabora l'ultima data NBA della giornata (se tutte le partite di quella data
  sono concluse), così gli utenti vedono subito formazione e punteggio finali; la chiusura della
  giornata le ripete comunque (senza effetto se già fatte).
Chiusura di una giornata (rollover, oppure il daily successivo se il rollover non ci è riuscito):
  ricalcolo delle ultime due date NBA, sostituzioni automatiche, totali, modulo, was_played = True.

Opzioni per test e recuperi:
  --date YYYY-MM-DD   (daily) data NBA da elaborare al posto di ieri
  --days N            (daily) quante date NBA elaborare all'indietro (default: 2, oppure 1 con --date)
  --gw N              (daily) rielabora tutte le date NBA già giocate della giornata N (dalla prima)
  --today YYYY-MM-DD  data italiana da considerare come oggi (salta il controllo dell'orario del rollover)
  --force             (daily, rollover) esegue subito, senza controllare orario e run precedenti
  --dry-run           calcola e stampa senza scrivere su Supabase
"""
import argparse
import sys
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Callable

from api_nba import NbaDataManager, NBA_TO_ESPN_TEAM, ESPN_TO_NBA_TEAM, normalize_name
from fanta_obj import Player, Team, ROLE_MULTIPLIERS, ROSTER_SIZE, DEFAULT_LINEUP, LINEUP_ROLES, STARTER_SLOTS, \
    SIXTH_SLOT, RESERVE_SLOTS, find_auto_substitutions, infer_lineup
from statistiche import stat_rows
from supabase_manager import SupabaseSync
from time_manager import TimeManager, ITA_TZ

ROLE_CONFIGS = {role: {"mult": mult} for role, mult in ROLE_MULTIPLIERS.items()}
FETCH_ATTEMPTS = 3
DAILY_FIRST_RUN_ITA = dtime(8, 0)  # primo daily della mattina (ora italiana); vedi daily_due


def shift_date(date_str: str, days: int) -> str:
    return (datetime.strptime(date_str, "%Y-%m-%d").date() + timedelta(days=days)).isoformat()


_boxscores_cache: dict[str, list[dict]] = {}  # data NBA -> tabellini: punteggi e statistiche li scaricano una volta


def fetch_boxscores(manager: NbaDataManager, nba_date: str) -> list[dict]:
    """Tabellini definitivi (solo partite concluse, DNP inclusi) di tutta la NBA.
    Solleva un'eccezione se ESPN non risponde: meglio fallire che scrivere punteggi sbagliati."""
    if nba_date in _boxscores_cache:
        return _boxscores_cache[nba_date]
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            _boxscores_cache[nba_date] = manager.fetch_boxscores(nba_date, only_completed=True, include_dnp=True,
                                                                 strict=True)
            return _boxscores_cache[nba_date]
        except Exception as e:
            print(f"Tentativo {attempt}/{FETCH_ATTEMPTS} fallito per {nba_date}: {e}")
            if attempt == FETCH_ATTEMPTS:
                raise
            time.sleep(30)


def compute_player_scores(rows: list[dict], boxscores: list[dict], nba_date: str,
                          nba_to_espn_map: dict) -> tuple[dict[int, float | None], list[str]]:
    """
    Fanta-punteggio di ogni giocatore schierato, per la data NBA indicata:
    - a referto in una partita conclusa -> punteggio calcolato (0.0 se DNP)
    - non a referto, ma la sua squadra NBA ha giocato -> 0.0
    - la sua squadra NBA non ha giocato (o la partita non è conclusa) -> None
    """
    listed_ids = {b["PLAYER_ID"] for b in boxscores}
    teams_played = {b["TEAM"] for b in boxscores}
    errors = []

    player_ids = [int(r["nba_player_id"]) for r in rows]
    scores = Player.calculate_scores([p for p in player_ids if p in listed_ids], boxscores, target_date=nba_date)

    for row in rows:
        p_id = int(row["nba_player_id"])
        if p_id in scores:
            continue
        if str(p_id) not in nba_to_espn_map:
            # Senza ID ESPN il giocatore non compare mai nei tabellini: dargli 0.0 sarebbe sbagliato
            errors.append(f"{row['player_name']} ({p_id}) non è nella mappa NBA->ESPN: punteggio non calcolato")
            scores[p_id] = None
            continue
        nba_team = (row.get("nba_players") or {}).get("nba_team", "")
        scores[p_id] = 0.0 if NBA_TO_ESPN_TEAM.get(nba_team, nba_team) in teams_played else None

    return scores, errors


def sync_nba_teams(sync: SupabaseSync, rows: list[dict], boxscores: list[dict], dry_run: bool) -> None:
    """Allinea nba_players.nba_team alla squadra con cui il giocatore è a referto (scambi, firme di svincolati)."""
    team_by_player = {b["PLAYER_ID"]: ESPN_TO_NBA_TEAM.get(b["TEAM"], b["TEAM"]) for b in boxscores}
    for row in rows:
        p_id = int(row["nba_player_id"])
        new_team = team_by_player.get(p_id)
        old_team = (row.get("nba_players") or {}).get("nba_team", "")
        if new_team and new_team != old_team:
            print(f"  {row['player_name']}: squadra {old_team} -> {new_team}")
            if not dry_run:
                sync.update_nba_player_team(p_id, new_team)


def update_team_scores(sync: SupabaseSync, gameweek: int, rows: list[dict], dry_run: bool) -> None:
    """Ricalcola il punteggio di ogni fanta-squadra della giornata dai punteggi dei suoi 15 giocatori."""
    teams: dict[str, Team] = {}
    for row in rows:
        team = teams.setdefault(row["fanta_team_id"], Team(name=row["fanta_team_id"]))
        score = float(row["score"]) if row["score"] is not None else None
        team.add_player(Player(id=int(row["nba_player_id"]), score=score), row["role"])

    for team_id, team in teams.items():
        total = round(team.calculate_total_score(ROLE_CONFIGS), 2)
        print(f"  Squadra {team_id}: {total}")
        if not dry_run:
            sync.update_team_score_for_gameweek(team_id, gameweek, total)


def process_nba_date(sync: SupabaseSync, manager: NbaDataManager, nba_date: str, dry_run: bool,
                     rows_cache: dict[int, list[dict]] | None = None) -> list[str]:
    """
    Aggiorna lineup_players e matchups con le partite della data NBA indicata. Restituisce gli errori.
    rows_cache ({giornata: righe}) va condiviso tra più date della stessa elaborazione: le righe si leggono
    una volta sola e punteggi ed entered_game passano da una data all'altra anche in dry-run (senza,
    ogni data rileggerebbe da Supabase lo stato di prima dell'elaborazione).
    """
    ita_date = TimeManager.nba_date_to_italian_date(nba_date)
    gameweek = sync.get_gameweek_by_date(ita_date, before_start_as_first=False)
    if gameweek is None:
        print(f"[{nba_date}] Nessuna giornata per la data italiana {ita_date}: niente da fare.")
        return []
    if sync.get_gameweek_info(gameweek)["was_played"]:
        print(f"[{nba_date}] GW {gameweek} già chiusa: punteggi non modificati.")
        return []

    if rows_cache is not None and gameweek in rows_cache:
        rows = rows_cache[gameweek]
    else:
        rows = sync.get_lineup_rows_for_gameweek(gameweek)
        if rows_cache is not None:
            rows_cache[gameweek] = rows
    if not rows:
        return [f"GW {gameweek}: nessuna riga in lineup_players"]

    # Giocatori assenti dalla mappa NBA->ESPN (es. rookie): li cerca per nome nei roster ESPN.
    # Va fatto prima di scaricare i tabellini, che usano la mappa per convertire gli ID.
    manager.map_missing_players({
        int(r["nba_player_id"]): (r.get("nba_players") or {}).get("full_name") or r["player_name"]
        for r in rows
    })
    boxscores = fetch_boxscores(manager, nba_date)

    new_scores, errors = compute_player_scores(rows, boxscores, nba_date, manager.nba_to_espn_map)
    sync_nba_teams(sync, rows, boxscores, dry_run)

    # Per il log: chi è a referto ed è entrato in campo, chi è a referto ma DNP
    played_ids = {b["PLAYER_ID"] for b in boxscores if not b.get("DNP")}
    dnp_ids = {b["PLAYER_ID"] for b in boxscores if b.get("DNP")}

    # Ogni giocatore tiene la prestazione migliore tra le partite in cui è sceso in campo:
    # - partita giocata: si scrive se non c'era un punteggio, se quello salvato era solo un DNP
    #   (entered_game False) o se è migliore; entered_game diventa True
    # - DNP / non a referto: 0.0 solo se non c'era ancora nessun punteggio, altrimenti non conta
    #   (es. DNP lunedì e -2 mercoledì -> -2; -2 lunedì e DNP mercoledì -> -2)
    # Nel log compaiono tutti i giocatori schierati la cui squadra NBA ha giocato,
    # anche quelli il cui punteggio non cambia.
    updated = 0
    for row in rows:
        p_id = int(row["nba_player_id"])
        new_score = new_scores[p_id]
        if new_score is None:
            continue  # la sua squadra NBA non ha giocato (o la partita non è conclusa)
        new_score = round(new_score, 2)
        old_score = float(row["score"]) if row["score"] is not None else None
        old_entered = bool(row.get("entered_game"))
        entered = p_id in played_ids

        if entered:
            note = ""
            improves = old_score is None or not old_entered or new_score > old_score
        else:
            note = " [DNP]" if p_id in dnp_ids else " [non a referto]"
            improves = old_score is None

        if not improves:
            if entered:
                esito = "invariato" if new_score == old_score else "non migliorato"
            else:
                esito = "non conta" if old_entered else "invariato"
            print(f"  {row['player_name']}: {old_score} (questa data {new_score}{note}, {esito})")
            continue

        print(f"  {row['player_name']}: {old_score} -> {new_score}{note}")
        row["score"] = new_score
        row["entered_game"] = old_entered or entered
        updated += 1
        if not dry_run and not sync.update_lineup_player_score(gameweek, new_score, nba_player_id=p_id,
                                                               entered_game=row["entered_game"]):
            errors.append(f"Scrittura fallita per {row['player_name']} (GW {gameweek})")

    print(f"[{nba_date}] GW {gameweek}: {len(boxscores)} tabellini, {updated} punteggi aggiornati.")
    update_team_scores(sync, gameweek, rows, dry_run)
    return errors


def apply_substitutions(sync: SupabaseSync, gameweek: int, dry_run: bool, rows: list[dict] | None = None) -> list[str]:
    """
    Sostituzione automatica di fine giornata (fanta_obj.find_auto_substitutions), squadra per squadra:
    al massimo un cambio, tra un titolare o il sesto uomo mai scesi in campo e il primo giocatore della
    tribuna (in ordine di slot) che ha giocato ed è compatibile. Il modulo non cambia.
    Scrive solo la giornata indicata. Restituisce gli errori.
    Rilanciarla non fa nulla: con un cambio già fatto (auto_sub) la squadra viene saltata.
    rows: righe già lette (rows_cache di process_nba_date); vengono aggiornate con slot, ruoli e auto_sub
    nuovi, così i totali calcolati subito dopo sono quelli giusti anche in dry-run.
    """
    if rows is None:
        rows = sync.get_lineup_rows_for_gameweek(gameweek)
    lineups = sync.get_team_lineups(gameweek)
    names = {t["id"]: t["name"] for t in sync.get_all_teams()}
    by_team: dict[str, list[dict]] = {}
    for row in rows:
        by_team.setdefault(row["fanta_team_id"], []).append(row)

    errors = []
    for team_id, team_rows in by_team.items():
        name = names.get(team_id, team_id)
        team_rows.sort(key=lambda r: r["slot"])
        roles = [r["role"] for r in team_rows]
        if [r["slot"] for r in team_rows] != list(range(1, ROSTER_SIZE + 1)) \
                or any(roles[i] != "STARTER" for i in STARTER_SLOTS) or roles[SIXTH_SLOT] != "SIXTH" \
                or any(roles[i] != "RESERVE" for i in RESERVE_SLOTS):
            errors.append(f"GW {gameweek}, {name}: slot o ruoli inattesi, sostituzione automatica saltata")
            continue

        players = [Player(id=int(r["nba_player_id"]), name=r["player_name"],
                          position=(r.get("nba_players") or {}).get("position", ""),
                          entered_game=bool(r.get("entered_game")), auto_sub=r.get("auto_sub"))
                   for r in team_rows]
        if any(p.auto_sub for p in players):
            continue  # cambio già fatto (es. dal daily dell'ultima data): uno solo per giornata

        # Modulo della giornata: quello salvato se i titolari lo rispettano, altrimenti ricavato da loro
        lineup = infer_lineup(players[:len(STARTER_SLOTS)], lineups.get(team_id) or DEFAULT_LINEUP)
        if lineup is None:
            errors.append(f"GW {gameweek}, {name}: i titolari non rispettano nessun modulo, sostituzione saltata")
            continue

        result = find_auto_substitutions(players, lineup)
        absent = [players[i].name for i in (*STARTER_SLOTS, SIXTH_SLOT) if not players[i].entered_game]
        if result is None:
            if absent:
                print(f"GW {gameweek}, {name}: mai scesi in campo {absent}, nessun giocatore compatibile in tribuna")
            continue

        out_i, in_i = result["out"], result["in"]
        where = f"titolare, slot {LINEUP_ROLES[lineup][out_i]}" if out_i in STARTER_SLOTS else "sesto uomo"
        print(f"GW {gameweek}, {name}: esce {players[out_i].name} ({where}), entra {players[in_i].name} dalla tribuna")

        changes = [
            {"nba_player_id": players[in_i].id, "slot": out_i + 1, "role": roles[out_i], "auto_sub": "IN"},
            {"nba_player_id": players[out_i].id, "slot": in_i + 1, "role": roles[in_i], "auto_sub": "OUT"},
        ]
        row_by_id = {int(r["nba_player_id"]): r for r in team_rows}
        for c in changes:
            row_by_id[c["nba_player_id"]].update(slot=c["slot"], role=c["role"], auto_sub=c["auto_sub"])
        if dry_run:
            continue
        try:
            sync.apply_gameweek_substitutions(team_id, gameweek, changes)
        except Exception as e:
            errors.append(f"GW {gameweek}, {name}: sostituzione automatica non scritta ({e})")
    return errors


def close_gameweek(sync: SupabaseSync, gameweek: int, dry_run: bool) -> list[str]:
    """
    Chiude la giornata: ricalcola le sue ultime due date NBA (recupera un daily fallito), applica le
    sostituzioni automatiche, ricalcola i totali, allinea il modulo e imposta was_played = True.
    Se i tabellini non sono disponibili la giornata resta aperta: la richiude il prossimo daily.
    """
    print(f"Chiusura GW {gameweek}...")
    manager = NbaDataManager(player_ids=[])
    errors = []
    rows_cache: dict[int, list[dict]] = {}
    try:
        for nba_date in sync.get_gameweek_nba_dates(gameweek)[-2:]:
            errors += process_nba_date(sync, manager, nba_date, dry_run, rows_cache)
    except Exception as e:
        return errors + [f"GW {gameweek} NON chiusa: tabellini delle ultime date non disponibili ({e}). "
                         f"Verrà chiusa dal prossimo daily"]

    rows = rows_cache.get(gameweek) or sync.get_lineup_rows_for_gameweek(gameweek)
    errors += apply_substitutions(sync, gameweek, dry_run, rows)
    update_team_scores(sync, gameweek, rows, dry_run)
    # Storico dei moduli: quello della giornata chiusa deve corrispondere ai titolari che hanno giocato
    sync.align_lineups_with_starters(gameweek, dry_run)
    if not dry_run:
        sync.set_gameweek_played(gameweek)
    warn_tied_matchups(sync, gameweek)
    return errors


def tied_matchups(matchups: list[dict]) -> list[str]:
    """Sfide finite in parità (stesso punteggio al centesimo), come "Casa - Trasferta 306.93"."""
    tied = []
    for m in matchups:
        home, away = m.get("home_score"), m.get("away_score")
        if home is not None and away is not None and float(home) > 0 and round(float(home), 2) == round(float(away), 2):
            names = [(m.get(k) or {}).get("name", "?") for k in ("home_team", "away_team")]
            tied.append(f"{names[0]} - {names[1]} {float(home):.2f}")
    return tied


def warn_tied_matchups(sync: SupabaseSync, gameweek: int) -> None:
    """
    Sfida in parità: la classifica (v_standings) non la assegna a nessuno; per regolamento vince la squadra più
    indietro in classifica a inizio giornata, con una rettifica manuale (sql/procedura_parita.sql). Qui solo l'avviso
    nel log: non è un errore del run (il mercato aspetta un daily riuscito).
    """
    try:
        for match in tied_matchups(sync.get_matchups_for_gameweek(gameweek)):
            print(f"AVVISO: GW {gameweek} sfida in parità {match}: serve la rettifica manuale "
                  f"(sql/procedura_parita.sql)")
    except Exception as e:
        print(f"AVVISO: controllo delle parità della GW {gameweek} non riuscito ({e})")


def close_overdue_gameweeks(sync: SupabaseSync, today: str, dry_run: bool) -> list[str]:
    """Chiude le giornate già finite (end_date prima di oggi) rimaste aperte perché il rollover non ci è riuscito."""
    errors = []
    for r in sync.get_gameweek_ranges():
        if r["end_date"] < today and not sync.get_gameweek_info(r["gameweek"])["was_played"]:
            print(f"GW {r['gameweek']} finita il {r['end_date']} ma ancora aperta: la chiudo ora.")
            errors += close_gameweek(sync, r["gameweek"], dry_run)
    return errors


def run_injuries(sync: SupabaseSync, dry_run: bool) -> list[str]:
    """Aggiorna player_injuries con gli infortuni ESPN dei giocatori presenti in nba_players."""
    manager = NbaDataManager(player_ids=[])
    injuries = NbaDataManager.fetch_injuries()
    known = sync.get_nba_players()
    ids = {int(p["id"]) for p in known}
    by_name = {normalize_name(p["full_name"]): int(p["id"]) for p in known if p.get("full_name")}

    rows: dict[int, dict] = {}
    for inj in injuries:
        nba_id = manager.espn_to_nba_map.get(inj["espn_id"]) if inj["espn_id"] else None
        nba_id = int(nba_id) if nba_id else by_name.get(normalize_name(inj["name"]))
        if nba_id is None or nba_id not in ids:
            continue  # non è in nessuna fanta-squadra
        rows[nba_id] = {
            "nba_player_id": nba_id,
            "status": inj["status"],
            "fantasy_status": inj["fantasy_status"],
            "injury_type": inj["injury_type"],
            "return_date": inj["return_date"],
        }
        print(f"  {inj['name']}: {inj['status']} ({inj['fantasy_status']}) {inj['injury_type']} "
              f"rientro {inj['return_date'] or '-'}")

    print(f"Infortuni ESPN: {len(injuries)}, di giocatori delle fanta-squadre: {len(rows)}.")
    if not dry_run:
        sync.replace_injuries(list(rows.values()))
    return []


def all_games_completed(nba_date: str) -> bool:
    """True se tutte le partite NBA della data sono concluse (o rinviate): nessun titolare può più scendere in campo."""
    games = NbaDataManager.fetch_scoreboard_games(nba_date.replace("-", ""))
    pending = [f"{g['away_team']}@{g['home_team']}" for g in games if g["status"] not in ("final", "postponed")]
    if pending:
        print(f"[{nba_date}] Partite non ancora concluse: {pending}")
    return not pending


def substitute_after_last_date(sync: SupabaseSync, nba_date: str, dry_run: bool,
                               rows_cache: dict[int, list[dict]]) -> list[str]:
    """
    Se nba_date è l'ultima data NBA di una giornata ancora aperta e le sue partite sono tutte concluse,
    esegue subito le sostituzioni automatiche e ricalcola i totali: gli utenti vedono formazione e
    punteggio finali senza aspettare il rollover (la giornata resta aperta fino ad allora).
    """
    gameweek = sync.get_gameweek_by_date(TimeManager.nba_date_to_italian_date(nba_date), before_start_as_first=False)
    if gameweek is None or sync.get_gameweek_info(gameweek)["was_played"]:
        return []
    gw_dates = sync.get_gameweek_nba_dates(gameweek)
    if not gw_dates or nba_date != gw_dates[-1]:
        return []
    try:
        if not all_games_completed(nba_date):
            print(f"GW {gameweek}: sostituzioni automatiche rimandate alla chiusura della giornata.")
            return []
    except Exception as e:
        print(f"GW {gameweek}: stato delle partite non disponibile ({e}), sostituzioni rimandate alla chiusura.")
        return []

    print(f"GW {gameweek}: ultima data elaborata, sostituzioni automatiche...")
    rows = rows_cache.get(gameweek) or sync.get_lineup_rows_for_gameweek(gameweek)
    errors = apply_substitutions(sync, gameweek, dry_run, rows)
    update_team_scores(sync, gameweek, rows, dry_run)
    sync.align_lineups_with_starters(gameweek, dry_run)
    return errors


def add_db_espn_ids(sync: SupabaseSync, manager: NbaDataManager) -> set[int]:
    """
    Completa la mappa NBA <-> ESPN con gli ID salvati in nba_players (carica_giocatori.py): così i tabellini
    hanno l'ID NBA anche per chi manca dai dati statici (rookie). Restituisce gli ID NBA noti al database.
    Senza la colonna espn_id (migrazione del mercato non eseguita) restituisce solo gli ID.
    """
    try:
        espn_ids = sync.get_player_espn_ids()
    except Exception as e:
        print(f"AVVISO: ID ESPN non letti da nba_players ({e})")
        espn_ids = {}
    for nba_id, espn_id in espn_ids.items():
        manager.nba_to_espn_map.setdefault(str(nba_id), espn_id)
        manager.espn_to_nba_map.setdefault(espn_id, str(nba_id))
    try:
        return {int(p["id"]) for p in sync.get_nba_players()}
    except Exception as e:
        print(f"AVVISO: giocatori non letti da nba_players ({e})")
        return set(espn_ids)


def save_player_stats(sync: SupabaseSync, manager: NbaDataManager, nba_dates: list[str], known_ids: set[int],
                      dry_run: bool) -> None:
    """
    Salva in player_stats i tabellini di tutti i giocatori delle date elaborate e ricalcola la tabella Giocatori
    (sql/2026-12_tabella_giocatori.sql). Non solleva eccezioni e non produce errori del run: serve all'app,
    non ai punteggi; un problema qui compare solo come AVVISO nel log.
    """
    rows: list[dict] = []
    for nba_date in nba_dates:
        try:
            rows += stat_rows(fetch_boxscores(manager, nba_date), known_ids, ESPN_TO_NBA_TEAM)
        except Exception as e:
            print(f"AVVISO: statistiche del {nba_date} non salvate ({e})")
    if dry_run:
        print(f"Statistiche: {len(rows)} prestazioni da salvare (dry-run, niente scritto).")
        return
    try:
        sync.push_player_stats(rows)
        version = sync.refresh_players_table()
        print(f"Statistiche: {len(rows)} prestazioni salvate, tabella Giocatori versione {version}.")
    except Exception as e:
        print(f"AVVISO: tabella Giocatori non aggiornata ({e})")


def run_daily(sync: SupabaseSync, nba_dates: list[str], today: str, dry_run: bool) -> list[str]:
    manager = NbaDataManager(player_ids=[])  # nessun filtro: tabellini di tutta la NBA
    known_ids = add_db_espn_ids(sync, manager)
    errors = []
    rows_cache: dict[int, list[dict]] = {}
    for nba_date in nba_dates:
        errors += process_nba_date(sync, manager, nba_date, dry_run, rows_cache)
        errors += substitute_after_last_date(sync, nba_date, dry_run, rows_cache)
    errors += close_overdue_gameweeks(sync, today, dry_run)

    # Tabella Giocatori: mai errori del run (la chiusura del mercato aspetta un daily riuscito)
    save_player_stats(sync, manager, nba_dates, known_ids, dry_run)

    # Calendario NBA: risultati delle stesse date (non influisce sui punteggi)
    if dry_run:
        print("Calendario NBA non aggiornato (dry-run).")
    else:
        try:
            sync.sync_nba_games(nba_dates)
        except Exception as e:
            errors.append(f"Calendario NBA non aggiornato: {e}")
    return errors


def daily_due(now: datetime, last_run: dict | None, unfinished: Callable[[], list[str]]) -> tuple[bool, str]:
    """
    Decide se il daily lanciato da pg_cron deve lavorare. pg_cron lo lancia alle 06, 07 e 08 UTC: con l'ora
    solare sono le 7, 8 e 9 italiane, con l'ora legale le 8, 9 e 10. Regola:
    - prima delle 8 italiane: si salta (con l'ora solare è il lancio delle 7);
    - il primo lancio dalle 8 in poi lavora sempre (oggi non c'è ancora un daily riuscito);
    - i lanci successivi lavorano solo se serve: il daily di oggi è fallito, oppure al suo termine c'erano
      partite della notte non ancora concluse (es. supplementari sulla West Coast). Altrimenti si salta.
    unfinished: partite non concluse secondo l'ultimo daily (letta solo se serve). Restituisce (lavora, motivo).
    """
    now_ita = now.astimezone(ITA_TZ)
    first_run = datetime.combine(now_ita.date(), DAILY_FIRST_RUN_ITA, tzinfo=ITA_TZ)
    if now_ita < first_run:
        return False, f"sono le {now_ita:%H:%M} italiane, il primo daily è alle {DAILY_FIRST_RUN_ITA:%H:%M}"
    if not last_run or last_run["finished_at"] < first_run:
        return True, "primo daily di oggi"
    if not last_run["ok"]:
        return True, "il daily precedente di oggi non è riuscito"
    pending = unfinished()
    if pending:
        return True, f"al daily precedente non erano concluse: {', '.join(pending)}"
    return False, "daily di oggi già riuscito con tutte le partite concluse"


def rollover_due(sync: SupabaseSync, today: str) -> bool:
    """
    pg_cron lancia il rollover alle 21:59 e alle 22:59 UTC: alle 23:59 italiane cade il run delle 22:59 UTC
    con l'ora solare e quello delle 21:59 UTC con l'ora legale. Si prosegue quindi solo dalle 23:59 italiane
    in poi e una volta sola al giorno: se il rollover di oggi è già riuscito, il run successivo viene saltato.
    Con l'ora legale il run delle 22:59 UTC cade alle 00:59, ma today è ancora il giorno prima
    (TimeManager.rollover_day), quindi fa da secondo tentativo se il primo è fallito.
    """
    rollover = TimeManager.rollover_instant(date.fromisoformat(today))
    now = datetime.now(timezone.utc)
    if now < rollover:
        print(f"Sono le {now.astimezone(ITA_TZ):%H:%M} italiane, il rollover è alle "
              f"{rollover.astimezone(ITA_TZ):%H:%M}: run saltato.")
        return False
    last_run = sync.get_cron_run("rollover")
    if last_run and last_run["ok"] and last_run["finished_at"] >= rollover:
        print("Rollover di oggi già eseguito: run saltato.")
        return False
    return True


def run_rollover(sync: SupabaseSync, today: str, dry_run: bool) -> list[str]:
    """
    Lanciato ogni giorno alle 23:59 italiane, agisce solo se domani inizia una nuova giornata
    (la giornata di domani comprende anche le partite che iniziano stasera, data NBA = oggi):
    - chiude la giornata di oggi (close_gameweek): ricalcolo delle ultime date, sostituzioni automatiche,
      totali, modulo e was_played = True
    - azzera la giornata di domani: score dei giocatori NULL, punteggi delle squadre 0.0
    - allinea ai titolari il modulo in matchups della giornata di domani (i cambi ora sono chiusi)
    - riscarica le partite NBA della giornata di domani (rinvii e cambi d'orario)
    """
    current_gw = sync.get_gameweek_by_date(today, before_start_as_first=False)
    next_gw = sync.get_gameweek_by_date(shift_date(today, 1), before_start_as_first=False)
    if next_gw is None or next_gw == current_gw:
        print(f"[{today}] Nessun cambio di giornata: niente da fare.")
        return []

    errors = []
    if current_gw is not None and not sync.get_gameweek_info(current_gw)["was_played"]:
        errors += close_gameweek(sync, current_gw, dry_run)

    if sync.get_gameweek_info(next_gw)["was_played"]:
        return errors + [f"GW {next_gw} risulta già giocata: azzeramento annullato"]

    print(f"Azzeramento GW {next_gw}...")
    if not dry_run:
        sync.reset_lineup_scores_for_gameweek(next_gw)
        sync.reset_matchup_scores_for_gameweek(next_gw)
    sync.align_lineups_with_starters(next_gw, dry_run)
    if not dry_run:
        try:
            sync.sync_nba_games(sync.get_gameweek_nba_dates(next_gw))
        except Exception as e:
            errors.append(f"Calendario NBA della GW {next_gw} non aggiornato: {e}")
    return errors


def main():
    # La console di Windows (cp1252) non stampa nomi come Jokić
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Cron job punteggi FantaNBA")
    parser.add_argument("mode", nargs="?", default="daily", choices=["daily", "rollover", "injuries"])
    parser.add_argument("--date", help="(daily) data NBA da elaborare, YYYY-MM-DD")
    parser.add_argument("--days", type=int, help="(daily) quante date NBA elaborare all'indietro")
    parser.add_argument("--gw", type=int, help="(daily) rielabora tutte le date NBA già giocate della giornata")
    parser.add_argument("--today", help="data italiana da considerare come oggi, YYYY-MM-DD")
    parser.add_argument("--force", action="store_true",
                        help="(daily, rollover) esegue senza controllare orario e run precedenti")
    parser.add_argument("--dry-run", action="store_true", help="non scrive su Supabase")
    args = parser.parse_args()

    sync = SupabaseSync(admin=True)  # chiave segreta: segreto GitHub SUPABASE_SECRET_KEY
    if args.today:
        today = args.today
    elif args.mode == "rollover":
        today = TimeManager.rollover_day(datetime.now(timezone.utc)).isoformat()
    else:
        today = TimeManager.get_today_str()
    print(f"=== Cron {args.mode} | oggi (ITA) {today} | dry-run: {args.dry_run} ===")

    # Dei due lanci giornalieri del rollover ne lavora uno solo (i run manuali con --today o --force sempre).
    # Il run saltato non viene registrato in cron_runs, così l'app non riscarica dati inutilmente.
    if args.mode == "rollover" and not (args.today or args.force) and not rollover_due(sync, today):
        return
    # Daily: pg_cron lo lancia tre volte al mattino, lavora solo quando serve (daily_due). I run con
    # opzioni (--date, --days, --gw, --today, --force) lavorano sempre.
    if args.mode == "daily" and not (args.date or args.days or args.gw or args.today or args.force):
        def unfinished() -> list[str]:
            try:
                return sync.get_unfinished_nba_games(TimeManager.italian_date_to_nba_date(today))
            except Exception as e:  # nel dubbio si rielabora
                return [f"stato non leggibile ({e})"]

        due, reason = daily_due(datetime.now(timezone.utc), sync.get_cron_run("daily"), unfinished)
        print(f"Daily {'eseguito' if due else 'saltato'}: {reason}.")
        if not due:
            return

    errors = None  # resta None se il run si interrompe con un'eccezione
    try:
        if args.mode == "rollover":
            errors = run_rollover(sync, today, args.dry_run)
        elif args.mode == "injuries":
            errors = run_injuries(sync, args.dry_run)
        else:
            last_nba_date = args.date or TimeManager.italian_date_to_nba_date(today)
            if args.gw:
                # Dalla più vecchia: con la regola "conta la migliore partita giocata" il risultato è quello giusto
                nba_dates = [d for d in sync.get_gameweek_nba_dates(args.gw) if d <= last_nba_date]
            else:
                days = args.days or (1 if args.date else 2)
                nba_dates = [shift_date(last_nba_date, -i) for i in reversed(range(days))]  # dalla più vecchia
            errors = run_daily(sync, nba_dates, today, args.dry_run)
    finally:
        # Anche un run fallito può aver scritto qualcosa: si registra e si rigenera lo snapshot delle app,
        # che cambia versione (e si riscarica) solo nelle parti con dati davvero diversi
        if not args.dry_run:
            sync.record_cron_run(args.mode, ok=errors == [])

    if errors:
        print("\nERRORI:")
        for err in errors:
            print(f"- {err}")
        sys.exit(1)  # il run risulta fallito su GitHub, che manda una mail
    print("\nCompletato senza errori.")


if __name__ == "__main__":
    main()
