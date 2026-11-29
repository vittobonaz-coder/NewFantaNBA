"""
Allinea le partite NBA FUTURE della tabella nba_games al calendario ESPN (fonte già usata dal cron).

  python tools/allinea_calendario_nba.py              # prova: mostra le differenze, non scrive nulla
  python tools/allinea_calendario_nba.py --applica    # scrive su Supabase e aggiorna lo snapshot delle app

Serve quando l'NBA cambia il calendario dopo il caricamento iniziale (setup_fanta_championship.py), per esempio
i turni a eliminazione della NBA Cup: squadre dei quarti, semifinali, partite di recupero, cambi d'orario.
Il cron non basta: aggiorna solo le date appena giocate (daily) e quelle della giornata che sta per iniziare
(rollover), e non cancella mai le partite che ESPN ha tolto.

Cosa fa con --applica:
- aggiunge le partite nuove e aggiorna data, orario, squadre e stato di quelle cambiate (upsert su game_id,
  giornata assegnata come fa il cron: data italiana = data NBA + 1);
- cancella le partite che ESPN non ha più, solo se non ancora giocate (nessun punteggio);
- registra un run "manual" in cron_runs e rigenera lo snapshot (RPC record_run): webapp e app installate
  scaricano il calendario nuovo al prossimo accesso, senza una nuova versione.
Non tocca matchups (date delle giornate), punteggi, formazioni né market_windows.

Opzioni:
  --da AAAA-MM-GG   prima data NBA (fuso di New York) da controllare; di default oggi (data italiana),
                    così le partite già giocate e i loro risultati restano al cron
  --a AAAA-MM-GG    ultima data NBA; di default la fine dell'ultima giornata
  --applica         scrive davvero (serve la chiave segreta SUPABASE_SECRET_KEY nel .env)
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from api_nba import NbaDataManager  # noqa: E402
from supabase_manager import SupabaseSync  # noqa: E402
from time_manager import ITA_TZ, TimeManager  # noqa: E402

CAMPI = ("nba_date", "start_time", "home_team", "away_team", "status", "gameweek")
MAX_CANCELLAZIONI = 10  # oltre questa soglia probabilmente ESPN ha risposto male: meglio fermarsi


def descrivi(g: dict) -> str:
    """Partita in una riga: data NBA, ora italiana, trasferta @ casa, giornata."""
    ora = datetime.fromisoformat(g["start_time"]).astimezone(ITA_TZ).strftime("%d/%m %H:%M") if g["start_time"] else "?"
    return f"{g['game_id']}  NBA {g['nba_date']}  (ita {ora})  {g['away_team']} @ {g['home_team']}  GW {g['gameweek']}"


def uguale(campo: str, a, b) -> bool:
    """Confronto di un campo; gli orari si confrontano come istanti (il formato del DB può essere diverso)."""
    if campo == "start_time" and a and b:
        return datetime.fromisoformat(str(a)) == datetime.fromisoformat(str(b))
    return str(a) == str(b)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # la console di Windows non stampa tutti i caratteri
    parser = argparse.ArgumentParser(description="Allinea le partite NBA future di nba_games a ESPN")
    parser.add_argument("--da", help="prima data NBA da controllare (AAAA-MM-GG), default oggi")
    parser.add_argument("--a", help="ultima data NBA da controllare (AAAA-MM-GG), default fine stagione")
    parser.add_argument("--applica", action="store_true", help="scrive su Supabase (senza: solo prova)")
    args = parser.parse_args()

    sync = SupabaseSync(admin=True)
    ranges = sync.get_gameweek_ranges()
    if not ranges:
        print("Nessuna giornata in matchups: niente da fare.")
        return 1
    first = args.da or datetime.now(ITA_TZ).date().isoformat()
    last = args.a or TimeManager.italian_date_to_nba_date(ranges[-1]["end_date"])
    print(f"Controllo delle partite NBA dal {first} al {last} (date NBA) - {'APPLICA' if args.applica else 'PROVA'}")

    def giornata(nba_date: str) -> int | None:
        ita = TimeManager.nba_date_to_italian_date(nba_date)
        return next((r["gameweek"] for r in ranges if r["start_date"] <= ita <= r["end_date"]), None)

    # ESPN: solo le partite che cadono in una giornata (come push_nba_games)
    espn = {}
    for g in NbaDataManager.fetch_season_games(first, last):
        gw = giornata(g["nba_date"])
        if gw is not None:
            espn[g["game_id"]] = {**g, "gameweek": gw}
    db = {g["game_id"]: g for g in sync.pull_nba_games() if first <= str(g["nba_date"]) <= last}
    print(f"Partite nell'intervallo: database {len(db)}, ESPN {len(espn)}\n")
    if not espn:
        print("ESPN non ha restituito partite: mi fermo (meglio non toccare nulla).")
        return 1

    nuove = sorted((g for k, g in espn.items() if k not in db), key=lambda g: g["start_time"])
    cambiate = []
    for k in sorted(set(espn) & set(db), key=lambda k: espn[k]["start_time"]):
        diff = {c: (db[k][c], espn[k][c]) for c in CAMPI if not uguale(c, db[k][c], espn[k][c])}
        if diff:
            cambiate.append((espn[k], diff))
    tolte = sorted((g for k, g in db.items() if k not in espn), key=lambda g: g["start_time"] or "")
    giocate = [g for g in tolte if g["home_score"] is not None or g["status"] == "final"]
    tolte = [g for g in tolte if g not in giocate]

    print(f"Da aggiungere: {len(nuove)}")
    for g in nuove:
        print("  +", descrivi(g))
    print(f"Da aggiornare: {len(cambiate)}")
    for g, diff in cambiate:
        print("  ~", descrivi(g))
        for c, (prima, dopo) in diff.items():
            print(f"        {c}: {prima} -> {dopo}")
    print(f"Da cancellare (ESPN non le ha più, non giocate): {len(tolte)}")
    for g in tolte:
        print("  -", descrivi(g))
    if giocate:
        print(f"Attenzione: {len(giocate)} partite con risultato non sono più su ESPN, le lascio:")
        for g in giocate:
            print("  !", descrivi(g))

    if not (nuove or cambiate or tolte):
        print("\nCalendario già allineato: niente da fare.")
        return 0
    if len(tolte) > MAX_CANCELLAZIONI:
        print(f"\nPiù di {MAX_CANCELLAZIONI} partite da cancellare: ESPN potrebbe aver risposto male. Mi fermo.")
        return 1
    if not args.applica:
        print("\nProva: nessuna modifica. Per scrivere rilancia con --applica.")
        return 0

    scritte = sync.push_nba_games(nuove + [g for g, _ in cambiate]) if (nuove or cambiate) else 0
    if tolte:
        sync.supabase.table("nba_games").delete().in_("game_id", [g["game_id"] for g in tolte]).execute()
    print(f"\nScritte {scritte} partite, cancellate {len(tolte)}.")
    if not sync.mark_data_changed():
        print("ATTENZIONE: snapshot non aggiornato. Nello SQL Editor: select public.record_run('manual', true);")
        return 1
    print("Fatto: le app scaricano il calendario nuovo al prossimo accesso.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
