"""
Carica in public.player_stats le statistiche di tutti i giocatori dall'inizio della stagione (recupero una
tantum per la tabella Giocatori, sql/2026-12_tabella_giocatori.sql). Poi ci pensa il cron giornaliero.

Uso (dalla cartella del progetto, dopo aver eseguito la migrazione):
    .venv\\Scripts\\python carica_statistiche.py --dry-run     # scarica e conta, non scrive
    .venv\\Scripts\\python carica_statistiche.py               # scrive e ricalcola la tabella
Opzioni: --dal / --al (date NBA, YYYY-MM-DD; default dal 2026-10-20 a ieri).
Rilanciarlo non crea doppioni: le righe hanno chiave giocatore + partita.
"""
import argparse
import sys
from datetime import date, datetime, timedelta

from api_nba import ESPN_TO_NBA_TEAM, NbaDataManager
from statistiche import stat_rows
from supabase_manager import SupabaseSync

SEASON_START = "2026-10-20"


def nba_dates(start: str, end: str) -> list[str]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # La console di Windows (cp1252) non stampa nomi come Jokić
    yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()
    parser = argparse.ArgumentParser(description="Statistiche stagionali di tutti i giocatori in player_stats")
    parser.add_argument("--dal", default=SEASON_START, help=f"prima data NBA (default {SEASON_START})")
    parser.add_argument("--al", default=yesterday, help="ultima data NBA (default ieri)")
    parser.add_argument("--dry-run", action="store_true", help="scarica e conta, non scrive su Supabase")
    args = parser.parse_args()

    sync = SupabaseSync(admin=True)
    manager = NbaDataManager(player_ids=[])  # nessun filtro: tutta la NBA
    for nba_id, espn_id in sync.get_player_espn_ids().items():
        manager.nba_to_espn_map.setdefault(str(nba_id), espn_id)
        manager.espn_to_nba_map.setdefault(espn_id, str(nba_id))
    known_ids = {int(p["id"]) for p in sync.get_nba_players()}

    rows: list[dict] = []
    failed: list[str] = []
    for nba_date in nba_dates(args.dal, args.al):
        try:
            boxscores = manager.fetch_boxscores(nba_date, only_completed=True, strict=True)
        except Exception as e:
            print(f"{nba_date}: ESPN non risponde ({e})")
            failed.append(nba_date)
            continue
        day_rows = stat_rows(boxscores, known_ids, ESPN_TO_NBA_TEAM)
        print(f"{nba_date}: {len(day_rows)} prestazioni")
        rows += day_rows

    players = len({r["player_id"] for r in rows})
    print(f"\nTotale: {len(rows)} prestazioni di {players} giocatori.")
    if failed:
        print(f"Date non scaricate (rilancia con --dal/--al): {', '.join(failed)}")
    if args.dry_run:
        print("Dry-run: niente scritto.")
        return
    sync.push_player_stats(rows)
    print(f"Scritte {len(rows)} righe. Tabella Giocatori versione {sync.refresh_players_table()}.")


if __name__ == "__main__":
    main()
