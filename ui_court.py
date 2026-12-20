import flet as ft
import os
import glob
import json
import asyncio
from datetime import datetime
from typing import Awaitable, Callable
from fanta_obj import Player, Team, has_played, ROLE_MULTIPLIERS, LINEUP_ROLES, find_starter_assignment, infer_lineup, \
    find_auto_substitutions, STARTER_SLOTS, SIXTH_SLOT
from time_manager import TimeManager, ITA_TZ
import app_paths
import foto
import league_cache
import supabase_rest as rest
import versione
from supabase_rest import RpcError
from mercato import MarketService
from ui_mercato import MarketView
from giocatori import PlayersTableStore
from ui_giocatori import PlayersView
from punteggi_partita import GameScores, GameScoresStore, game_lines
from sfide import LeagueRounds, Matchup, MatchupLineupsStore, can_open
from ui_sfida import MatchupView
from tabellini import PlayerGamesStore
from ui_tabellini import BoxScoresView
from guida import SCORE_TABLES, load_guide

# Punteggi per partita del dettaglio giocatore: uno store per processo (dati uguali per tutti); la cache vale
# fino al prossimo aggiornamento dei dati dell'app (ora dell'ultima sincronizzazione)
GAME_SCORES = GameScoresStore(rest.rpc, league_cache.last_sync)
BOX_SCORES = PlayerGamesStore(rest.rpc, league_cache.last_sync)  # Tabellini dei giocatori (ui_tabellini)


ROLE_CONFIGS = {
    "STARTER": {"width": 100, "height": 142, "avatar": 55, "font": 15, "opacity": 1.0, "mult": ROLE_MULTIPLIERS["STARTER"], "button_size": 20, "button_left": -5, "button_top": -5},
    "SIXTH": {"width": 100, "height": 142, "avatar": 55, "font": 15, "opacity": 1.0, "mult": ROLE_MULTIPLIERS["SIXTH"], "button_size": 20, "button_left": -5, "button_top": -5},
    "BENCH": {"width": 80, "height": 122, "avatar": 40, "font": 13, "opacity": 1.0, "mult": ROLE_MULTIPLIERS["BENCH"], "button_size": 15, "button_left": -8, "button_top": -8},
    "RESERVE": {"width": 80, "height": 122, "avatar": 40, "font": 13, "opacity": 0.6, "mult": ROLE_MULTIPLIERS["RESERVE"], "button_size": 15, "button_left": -8, "button_top": -8},
}

WIDE_COURT_MIN = 760   # Da questa larghezza (dp) titolari a sinistra e panchina/riserve a destra
WIDE_LABELS_MIN = 600  # Da questa larghezza etichette della barra dei tab più grandi


class Layout:
    """
    Larghezza della pagina condivisa dalle viste di una dashboard (sul web una per sessione: niente globali).
    desktop: mouse e tastiera (PC, anche dal browser), per le frecce accanto alle barre scorrevoli.
    """
    def __init__(self, width: float | None = None, desktop: bool = False):
        self.width = width or 0
        self.desktop = desktop
        self.courts: list["Court"] = []
        # Apre i Tabellini di un giocatore (MainDashboard.open_box_scores): (id, nome, sottotitolo, al ritorno)
        self.open_box_scores: Callable[..., Awaitable[None]] | None = None

    @property
    def wide(self) -> bool:
        return self.width >= WIDE_COURT_MIN


def max_width(content: ft.Control, width: int) -> ft.Column:
    """Contenuto centrato largo al massimo width (più stretto se la pagina è più stretta), alto quanto la pagina."""
    return ft.Column([ft.Container(content=content, width=width, expand=True)], expand=True, spacing=0,
                     horizontal_alignment=ft.CrossAxisAlignment.CENTER)


_schedules_cache: dict = {}  # (giornata, mtime del calendario) -> partite per squadra NBA

def load_team_schedules(gameweek: int | None) -> dict[str, list[dict]]:
    """
    Partite NBA della giornata per ogni squadra NBA, in ordine di data, viste dalla parte della squadra
    (avversario, casa/trasferta, punteggi propri e avversari). Dal calendar.json scaricato al login;
    in cache finché il file non cambia, così le formazioni delle altre squadre non lo rileggono.
    """
    calendar_path = league_cache.calendar_path()
    if gameweek is None or not calendar_path.exists():
        return {}
    key = (gameweek, os.path.getmtime(calendar_path))
    if key in _schedules_cache:
        return _schedules_cache[key]

    with open(calendar_path, "r", encoding="utf-8") as f:
        calendar = json.load(f)
    round_data = next((r for r in calendar if r.get("round_number") == gameweek), None) or {}
    games_by_date = round_data.get("nba_games") or {}

    schedules: dict[str, list[dict]] = {}
    for ita_date in sorted(games_by_date):
        for g in games_by_date[ita_date]:
            for side, other in (("home", "away"), ("away", "home")):
                schedules.setdefault(g[f"{side}_team"], []).append({
                    "date": ita_date,
                    "time": g.get("time"),
                    "status": g.get("status"),
                    "home": side == "home",
                    "opponent": g[f"{other}_team"],
                    "own_score": g.get(f"{side}_score"),
                    "opp_score": g.get(f"{other}_score"),
                })

    _schedules_cache[key] = schedules
    return schedules

class PlayerCard(ft.Container):
    """Classe per le cards dei giocatori"""

    def __init__(self, player: Player, score: float | None, role_type: str, slot_index: int, show_swap: bool = True,
                 schedules: dict[str, list[dict]] | None = None, injuries: dict[str, dict] | None = None,
                 sub_hints: dict[int, str] | None = None):
        super().__init__()
        self.player = player
        self.score = score
        self.role_type = role_type
        self.slot_index = slot_index
        self.show_swap = show_swap  # False nelle formazioni in sola lettura (squadre avversarie)
        self.schedules = schedules or {}  # Partite NBA della giornata per squadra (load_team_schedules)
        self.injuries = injuries or {}    # Infortuni attuali per ID NBA (load_injuries)
        self.sub_hints = sub_hints or {}  # Sostituzioni automatiche per ID NBA: "IN"/"OUT" (Court.compute_sub_hints)
        self.ink = True  # Al tocco il Court apre il dettaglio delle partite (Court.handle_card_click)
        # Swap Button
        self.swap_button = ft.PopupMenuButton(
            icon=ft.Icons.SWAP_VERT_CIRCLE, icon_color="white", bgcolor="black"
        )
        
        # Setup UI
        self.setup_ui()

    def setup_ui(self):
        """Costruisce la card una volta; poi update_data cambia solo i valori dei controlli (Fase 4)."""
        conf = ROLE_CONFIGS.get(self.role_type, ROLE_CONFIGS["STARTER"])
        self.conf = conf
        self.configure_container(conf)
        is_reserve = self.role_type == "RESERVE"
        size = conf["avatar"]
        # Foto: una sola sorgente scelta in Python (foto.source: inclusa, scaricata o CDN), segnaposto se manca
        self.avatar = ft.Image(src="avatar_placeholder.png", width=size, height=size,
                               error_content=ft.Image(src="avatar_placeholder.png", width=size, height=size))
        self.name_text = ft.Text("", size=conf["font"], weight="bold", no_wrap=True)
        self.team_text = ft.Text("", size=9, color="grey")
        self.games_row = ft.Row([], spacing=3, alignment=ft.MainAxisAlignment.CENTER, height=12)
        # Le riserve non contribuiscono al totale (mult 0), ma mostriamo il punteggio
        # grezzo tra parentesi per aiutare l'allenatore a decidere se schierarle
        self.score_text = ft.Text("", size=conf["font"], weight="normal" if is_reserve else "bold",
                                  italic=is_reserve, color="grey" if is_reserve else None)
        # Sostituzione automatica di fine giornata (fatta o prevista): freccina accanto al punteggio
        self.hint_icon = ft.Icon(ft.Icons.ARROW_UPWARD, size=conf["font"] - 2, visible=False)
        score_row = ft.Row([self.score_text, self.hint_icon], spacing=1,
                           alignment=ft.MainAxisAlignment.CENTER, tight=True)
        # Infortunio: piccolo badge nell'angolo in alto a destra (il pulsante di scambio è a sinistra)
        self.badge_text = ft.Text("", size=8, weight="bold", color="white")
        # Non "self.badge": in Flet 0.82 badge è una proprietà dei controlli (pallino in alto a destra)
        self.injury_badge = ft.Container(content=self.badge_text, border_radius=3, visible=False,
                                  padding=ft.Padding.symmetric(horizontal=3, vertical=0), right=0, top=0)
        btn_container = ft.Container(content=self.swap_button, left=conf["button_left"], top=conf["button_top"])

        self.content = ft.Stack(
            alignment=ft.alignment.Alignment.TOP_CENTER,
            controls=[
                ft.Column(
                    spacing=0,
                    horizontal_alignment="center",
                    controls=[self.avatar, self.name_text, self.team_text, self.games_row, score_row],
                ),
            ] + ([btn_container] if self.show_swap else []) + [self.injury_badge]
        )
        self._fill()

    def configure_container(self, conf):
        self.border_radius = 12
        self.bgcolor = ft.Colors.GREY_900
        self.border = ft.Border.all(2, ft.Colors.GREY)
        self.padding = 5
        self.width = conf["width"]
        self.height = conf["height"]
        self.opacity = conf["opacity"]

    def _fill(self):
        """Valori dei controlli per il giocatore e il punteggio attuali (nessun controllo nuovo, salvo i pallini)."""
        conf, p = self.conf, self.player
        name_parts = p.name.split()
        self.name_text.value = f"{name_parts[0][0]}. {' '.join(name_parts[1:])}" if name_parts else ""
        self.team_text.value = f"{p.team_abbreviation} | {p.position}"

        self.avatar.src = foto.source(p.id)

        if not has_played(self.score):
            self.score_text.value = "-"
        elif self.role_type == "RESERVE":
            self.score_text.value = f"({self.score:.2f})"
        else:
            self.score_text.value = f"{self.score * conf['mult']:.2f}"
        hint = self.sub_hints.get(p.id)
        self.hint_icon.visible = hint in ("IN", "OUT")
        if self.hint_icon.visible:
            self.hint_icon.icon = ft.Icons.ARROW_UPWARD if hint == "IN" else ft.Icons.ARROW_DOWNWARD
            self.hint_icon.color = ft.Colors.GREEN_400 if hint == "IN" else ft.Colors.RED_400

        label = injury_label(self.injuries.get(str(p.id)))
        self.injury_badge.visible = bool(label)
        if label:
            self.badge_text.value = label
            self.injury_badge.bgcolor = INJURY_COLORS[label]

        games = [g["status"] for g in self.games]
        if games != getattr(self, "_games_shown", None):  # Stessa squadra NBA: pallini invariati
            self._games_shown = games
            self.games_row.controls = self.build_games_indicator()

    @property
    def games(self) -> list[dict]:
        """Partite della squadra NBA del giocatore nella giornata."""
        return self.schedules.get(self.player.team_abbreviation, [])

    def build_games_indicator(self) -> list[ft.Control]:
        """Un pallino per partita (pieno = giocata, ambra = in corso, vuoto = da giocare) e il numero di partite."""
        def dot(status):
            if status == "final":
                return ft.Container(width=6, height=6, border_radius=3, bgcolor=ft.Colors.GREY_300)
            if status == "in_progress":
                return ft.Container(width=6, height=6, border_radius=3, bgcolor="amber")
            # Da giocare (o rinviata, più tenue)
            color = ft.Colors.GREY_700 if status == "postponed" else ft.Colors.GREY_300
            return ft.Container(width=6, height=6, border_radius=3, border=ft.Border.all(1, color))

        games = self.games
        return [dot(g["status"]) for g in games] + [ft.Text(f"{len(games)}G", size=9, color="grey")]

    def show_games(self, scores: GameScores | None, loading: bool = False,
                   on_box_scores: Callable[..., Awaitable[None]] | None = None) -> ft.AlertDialog:
        """
        Dettaglio aperto al tocco della card: le partite NBA del giocatore nella giornata, con risultato o orario
        e punteggio fanta grezzo di ogni partita (in evidenza la migliore, che è quella che conta).
        scores None con loading: punteggi in arrivo (Court.handle_card_click chiama poi fill_game_scores).
        on_box_scores: apre i Tabellini (pulsante accanto a Chiudi); tornando indietro il dettaglio si riapre.
        """
        def game_row(g, score_text):
            day = datetime.strptime(g["date"], "%Y-%m-%d")
            own, opp = g["own_score"], g["opp_score"]
            if g["status"] in ("final", "in_progress") and own is not None and opp is not None:
                outcome = ("V " if own > opp else "S ") if g["status"] == "final" else ""
                result = f"{outcome}{own}-{opp}" + (" (in corso)" if g["status"] == "in_progress" else "")
            elif g["status"] == "postponed":
                result = "Rinviata"
            else:
                result = g.get("time") or "-"
            # Larghezze per stare nel popup di un telefono stretto (~245 dp utili) anche col carattere ingrandito
            # di Android: data senza giorno della settimana, margine per i punteggi a 2 decimali. Una partita in
            # corso non ha punteggio: il risultato prende anche lo spazio della colonna punteggi
            live = g["status"] == "in_progress"
            return ft.Row([
                ft.Text(f"{day:%d/%m}", size=13, color="grey", width=42, no_wrap=True),
                ft.Text(f"{'vs' if g['home'] else '@'} {g['opponent']}", size=13, weight="bold", width=50,
                        no_wrap=True),
                ft.Text(result, size=13, width=112 if live else 68, no_wrap=True),
            ] + ([] if live else [score_text]), spacing=6)

        games = self.games
        # Colonna dei punteggi: controlli creati una volta, fill_game_scores ne cambia solo i valori
        self._score_texts = [ft.Text("", size=13, width=44, text_align=ft.TextAlign.RIGHT) for _ in games]
        self._score_note = ft.Text("In ambra la partita migliore: è quella che conta", size=11, color="grey",
                                   visible=False)
        self._fill_score_texts(scores, loading)
        async def open_box_scores(e):  # Coroutine function (non lambda): Flet la attende come gestore async
            page = self.page
            page.pop_dialog()
            await on_box_scores(self.player.id, self.player.name,
                                f"{self.player.team_abbreviation} · {self.player.position}",
                                lambda: page.show_dialog(dialog))

        count = f"{len(games)} partit{'a' if len(games) == 1 else 'e'}"
        dialog = ft.AlertDialog(
            title=ft.Text(self.player.name, size=18, weight="bold"),
            content=ft.Column(
                [ft.Text(f"{self.player.team_abbreviation} · {count}", size=12, color="grey")]
                + self.injury_rows()
                + ([game_row(g, t) for g, t in zip(games, self._score_texts)]
                   or [ft.Text("Nessuna partita in questa giornata", color="grey")])
                + [self._score_note],
                tight=True, spacing=8,
            ),
            actions=([ft.TextButton("Tabellini", icon=ft.Icons.QUERY_STATS, on_click=open_box_scores)]
                     if on_box_scores else [])
                    + [ft.TextButton("Chiudi", on_click=lambda _: self.page.pop_dialog())],
        )

        self.page.show_dialog(dialog)
        return dialog

    def _fill_score_texts(self, scores: GameScores | None, loading: bool = False):
        """Valori della colonna punteggi: "…" sulle partite concluse finché i punteggi non arrivano."""
        player_scores = None if scores is None else scores.get(self.player.id, {})
        lines = game_lines(self.games, self.player.team_abbreviation, player_scores)
        for text, line in zip(self._score_texts, lines):
            waiting = loading and line.game.get("status") == "final"
            text.value = "…" if waiting else line.label
            text.weight = "bold" if line.best else None
            text.color = "amber" if line.best else ("grey" if line.did_not_play or waiting else None)
        self._score_note.visible = any(line.best for line in lines)

    def fill_game_scores(self, dialog: ft.AlertDialog, scores: GameScores | None):
        """Punteggi arrivati dopo l'apertura del dettaglio; niente se nel frattempo è stato chiuso."""
        self._fill_score_texts(scores)
        try:
            if dialog.open:
                dialog.update()
        except RuntimeError:  # Dettaglio già chiuso: il controllo non è più sulla pagina
            pass

    def injury_rows(self) -> list[ft.Control]:
        """Riga dell'infortunio nel dettaglio: stato, tipo e (solo per gli OUT) rientro stimato."""
        injury = self.injuries.get(str(self.player.id))
        label = injury_label(injury)
        if not label:
            return []
        parts = ["Out" if label == "OUT" else "Day-to-day"]
        if injury.get("injury_type"):
            parts.append(injury["injury_type"])
        if label == "OUT" and injury.get("return_date"):
            try:
                parts.append(f"rientro stimato {datetime.strptime(injury['return_date'], '%Y-%m-%d'):%d/%m/%Y}")
            except ValueError:
                pass
        return [ft.Text(" · ".join(parts), size=13, weight="bold", color=INJURY_COLORS[label])]

    def update_data(self, new_player: Player, new_score: float | None):
        """Nuovo giocatore nella card: cambia solo i valori dei controlli esistenti (patch piccola)."""
        self.player = new_player
        self.score = new_score
        self._fill()

class LoadingOverlay(ft.Container):
    """Velo semitrasparente con spinner sopra la schermata: la formazione resta visibile sotto."""
    PAINT_DELAY = 0.05  # Secondi lasciati al client per disegnare il velo prima del lavoro pesante

    def __init__(self):
        super().__init__(
            content=ft.ProgressRing(color="amber"),
            alignment=ft.alignment.Alignment.CENTER,
            bgcolor=ft.Colors.with_opacity(0.55, ft.Colors.BLACK),
            left=0, top=0, right=0, bottom=0,  # Copre tutto lo Stack
            visible=False,
            on_click=lambda e: None,  # Assorbe i tocchi: niente doppi click durante il caricamento
        )

    async def show(self):
        """
        Mostra il velo e lascia libero il loop per un attimo: i gestori di Flet girano nel suo
        loop asyncio, quindi senza questa pausa il velo arriverebbe al client insieme al resto.
        """
        self.visible = True
        self.update()
        await asyncio.sleep(self.PAINT_DELAY)

    def hide(self):
        self.visible = False
        self.update()


_injuries_cache: dict = {}  # mtime del file -> infortuni

def load_injuries() -> dict[str, dict]:
    """Infortuni attuali {nba_player_id (str): {...}} dal file scaricato al login (in cache finché non cambia)."""
    injuries_path = league_cache.injuries_path()
    if not injuries_path.exists():
        return {}
    key = os.path.getmtime(injuries_path)
    if key not in _injuries_cache:
        try:
            with open(injuries_path, "r", encoding="utf-8") as f:
                _injuries_cache.clear()
                _injuries_cache[key] = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}
    return _injuries_cache[key]

def injury_label(injury: dict | None) -> str | None:
    """'OUT' (anche fuori per la stagione), 'DTD' (day-to-day / game-time decision) oppure None."""
    if not injury:
        return None
    if injury.get("fantasy_status") in ("OUT", "OFS") or injury.get("status") == "Out":
        return "OUT"
    if injury.get("fantasy_status") == "GTD" or injury.get("status") == "Day-To-Day":
        return "DTD"
    return None

INJURY_COLORS = {"OUT": ft.Colors.RED_700, "DTD": ft.Colors.AMBER_700}


class Court(ft.Column):
    def __init__(self, team_instance: Team, gameweek: int, edit_deadline: datetime | None = None,
                 read_only: bool = False, token: str | None = None, layout: Layout | None = None,
                 past: bool = False):
        super().__init__()
        self.wide = bool(layout and layout.wide)  # Titolari e panchina affiancati (PC)
        self.layout = layout
        if layout is not None:
            layout.courts.append(self)
        self.horizontal_alignment = "center"
        self.scroll = ft.ScrollMode.AUTO
        self.expand = True
        self.spacing = 0
        self.team = team_instance
        self.gameweek = gameweek            # Giornata mostrata, a cui si applicano anche i cambi
        self.edit_deadline = edit_deadline  # Chiusura dei cambi (UTC); None = cambi chiusi
        self.read_only = read_only          # Formazione di un'altra squadra: niente modulo né scambi
        self.past = past                    # Giornata conclusa: niente infortuni di oggi né sostituzioni previste
        self.editable = not read_only and edit_deadline is not None and TimeManager.now() < edit_deadline
        self.loading: LoadingOverlay | None = None  # Velo di caricamento, assegnato da TeamView
        self.lineup = self.team.lineup if self.team.lineup in LINEUP_ROLES else "2-2-1"
        self.token = token  # Token di sessione dell'utente: il salvataggio vale per la sua squadra

        # Nome squadra sopra il punteggio (solo nella propria squadra: tra le altre c'è già nella tab)
        self.team_name_text = ft.Text(self.team.name, size=18, weight="bold", visible=not read_only)
        # Testo UI legato al campo 'score' del Team
        self.total_score_text = ft.Text(
            f"TOTAL SCORE: {self.team.score:.2f}",
            size=20, weight="bold", color="amber"
        )
        self.status_text = ft.Text("", size=12, color="grey")

        # CARDS (con le partite NBA della giornata, mostrate sotto la squadra e al tocco)
        schedules = load_team_schedules(gameweek)
        injuries = {} if past else load_injuries()
        sub_hints = self.compute_sub_hints(schedules, injuries)
        self.cards = []
        ordered_players = self.team.players
        for i, p in enumerate(ordered_players):
            card = PlayerCard(
                player=p,
                score=p.score,
                role_type=self.team.roles_map[p.id],
                slot_index=i,
                show_swap=not read_only,
                schedules=schedules,
                injuries=injuries,
                sub_hints=sub_hints
            )
            card.on_click = self.handle_card_click
            self.cards.append(card)

        # MODULI DISPONIBILI: solo quelli che la rosa riesce a schierare
        # (calcolati una volta sola: gli scambi non cambiano i giocatori della rosa)
        self.available_lineups = [
            l for l in LINEUP_ROLES
            if find_starter_assignment(LINEUP_ROLES[l], self.team.players) is not None
        ] or [self.lineup]  # nessun modulo possibile: lasciamo quello salvato

        # MODULO INIZIALE: quello salvato in matchups (arriva col file della giornata), verificato sui
        # titolari; se non lo rispettano si ricava dai giocatori. I titolari vengono
        # riorganizzati solo se nessun modulo combacia e i cambi sono aperti: a formazione bloccata
        # si mostra esattamente quella su Supabase, con cui il cron calcola il punteggio.
        inferred = infer_lineup(self.team.players, self.lineup)
        if inferred:
            self.lineup = inferred
        elif self.editable:
            if self.lineup not in self.available_lineups:
                self.lineup = self.available_lineups[0]
            self.auto_fix_starters(self.lineup)

        # Popoliamo lo stato iniziale dopo aver creato le cards
        self._capture_current_state()

        # DROPDOWN FORMAZIONE
        self.lineup_dd = ft.Dropdown(
            width=110, height=50, text_size=12, value=self.lineup,
            options=[ft.dropdown.Option(x) for x in self.available_lineups],
            filled=True, fill_color="#1a1a1a", border_color="grey",
            on_select=self.change_lineup
        )
        
        self.starters_container = ft.Container(width=320, height=450)

        # 2. BOTTONI SALVA / ANNULLA
        self.btn_save = ft.ElevatedButton(
            "Salva", icon=ft.Icons.SAVE,
            bgcolor=ft.Colors.GREEN_700, color="white",
            on_click=self.handle_save
        )
        self.btn_cancel = ft.ElevatedButton(
            "Annulla", icon=ft.Icons.UNDO,
            bgcolor=ft.Colors.RED_700, color="white",
            on_click=self.handle_cancel
        )
        self.controls_bar = ft.Row(
            [self.btn_cancel, self.btn_save], 
            alignment=ft.MainAxisAlignment.CENTER,
            visible=False # Nascosti all'inizio
        )

        self.apply_lock()
        self.setup_static_ui()
        self.update_starters_layout()
        self.refresh_menus()
        self.refresh_ui_and_data()


    def compute_sub_hints(self, schedules: dict[str, list[dict]], injuries: dict[str, dict]) -> dict[int, str]:
        """
        Frecce della sostituzione automatica di fine giornata (al massimo una): {ID NBA: "IN"/"OUT"}.
        - Già eseguita dal cron (dopo l'ultima data della giornata): auto_sub salvato in lineup_players.
        - Giornata in corso (cambi chiusi): sostituzione programmata, con la regola del cron sui dati attuali.
          Assente: titolare o sesto uomo mai sceso in campo che ha un DNP (punteggio 0.0) oppure è OUT; col
          punteggio "-" (squadra non ancora scesa in campo) e senza OUT non è assente. Candidati della tribuna: chi ha già giocato e
          anche chi deve ancora giocare (ha partite rimaste nella giornata), tranne chi è OUT.
          Le frecce cambiano o spariscono ai successivi aggiornamenti (l'assente gioca, il candidato non gioca...).
        Nessuna freccia nella formazione ancora modificabile.
        """
        saved = {p.id: p.auto_sub for p in self.team.players if p.auto_sub in ("IN", "OUT")}
        if saved or self.editable or self.past:
            return saved

        def has_games_left(p: Player) -> bool:
            return any(g.get("status") not in ("final", "postponed") for g in schedules.get(p.team_abbreviation, []))

        def can_enter(p: Player) -> bool:
            if p.entered_game:
                return True
            return has_games_left(p) and not is_out(p)

        def is_out(p: Player) -> bool:
            return injury_label(injuries.get(str(p.id))) == "OUT"

        # Titolare / sesto uomo assente: mai sceso in campo e con un DNP oppure OUT (anche col punteggio "-")
        absent_slots = (*STARTER_SLOTS, SIXTH_SLOT)
        preview = [Player(id=p.id, team_abbreviation=p.team_abbreviation, position=p.position,
                          entered_game=p.entered_game
                          or (i in absent_slots and not has_played(p.score) and not is_out(p)))
                   for i, p in enumerate(self.team.players)]
        lineup = infer_lineup(preview[:len(STARTER_SLOTS)], self.lineup) or self.lineup
        result = find_auto_substitutions(preview, lineup, can_enter=can_enter)
        if result is None:
            return {}
        return {preview[result["out"]].id: "OUT", preview[result["in"]].id: "IN"}

    def _capture_current_state(self):
        """Memorizza la posizione attuale dei giocatori e la formazione."""
        self.initial_state = [(c.player, c.score) for c in self.cards]
        self.initial_lineup = self.lineup

    def toggle_buttons(self, visible: bool, update: bool = True):
        """Mostra o nasconde la barra dei comandi (update=False se il chiamante aggiorna già il campo)."""
        self.controls_bar.visible = visible
        if update:
            self.update()

    def status_message(self) -> str:
        if self.read_only:
            return f"Giornata {self.gameweek}"
        if self.editable:
            deadline = self.edit_deadline.astimezone(ITA_TZ)
            return f"Giornata {self.gameweek} · cambi aperti fino al {deadline:%d/%m} alle {deadline:%H:%M}"
        return f"Giornata {self.gameweek} · formazione bloccata"

    def apply_lock(self):
        """Disattiva dropdown e bottoni di scambio quando i cambi sono chiusi."""
        self.lineup_dd.disabled = not self.editable
        for card in self.cards:
            card.swap_button.disabled = not self.editable
        if not self.editable:
            self.controls_bar.visible = False
        self.status_text.value = self.status_message()

    def show_message(self, text: str, color: str):
        # In Flet 0.82 la SnackBar va aperta con show_dialog: aggiunta a page.overlay non compare
        self.page.show_dialog(ft.SnackBar(ft.Text(text), bgcolor=color))

    async def handle_save(self, e):
        """Salva su Supabase (dalla giornata self.gameweek in poi) e in locale, poi nasconde i bottoni."""
        # I cambi potrebbero essersi chiusi mentre l'app era aperta (decide comunque il database)
        if TimeManager.now() >= self.edit_deadline:
            self.close_edits("Cambi chiusi: formazione non salvata")
            return

        # Aggiorniamo i dati nel team (incluso l'ordine dei giocatori)
        self.refresh_ui_and_data()

        # Solo le chiamate di rete vanno nel thread: gli update della UI restano nel loop di Flet
        if self.loading:
            await self.loading.show()
        try:
            error, code = await asyncio.to_thread(self._push_lineup)
        finally:
            if self.loading:
                self.loading.hide()
        if code == "CAMBI_CHIUSI":
            self.close_edits(error)
            return
        if error:
            self.show_message(error, "red")
            return

        self.team.save_to_json()
        # Il nuovo stato corrente diventa il punto di ripristino per futuri cambi
        self._capture_current_state()
        self.toggle_buttons(False)
        self.show_message(f"Formazione di {self.team.name} salvata!", "green")

    def close_edits(self, message: str):
        """Cambi chiusi: ripristina l'ultima formazione salvata e blocca scambi e modulo."""
        self.editable = False
        self.apply_lock()
        self.restore_saved_state()  # Aggiorna anche il campo: un solo update()
        self.show_message(message, "red")

    def _push_lineup(self) -> tuple[str | None, str | None]:
        """
        Scrive rosa, formazione e modulo su Supabase con la RPC save_lineup: una richiesta, una transazione,
        dalla giornata modificabile in poi. Il database controlla anche la scadenza dei cambi.
        Eseguito in un thread: niente UI qui.
        Restituisce (None, None) se il salvataggio è riuscito, altrimenti (messaggio d'errore, codice).
        """
        if not self.token:
            return "Sessione scaduta, rifai l'accesso", "SESSIONE_SCADUTA"
        try:
            rest.misura_inizio("salvataggio")
            rest.save_lineup(self.token, self.team, self.gameweek)
            rest.misura_fine("salvataggio")
            return None, None
        except RpcError as err:
            if err.code == "ROSA_CAMBIATA":
                # La rosa su Supabase è cambiata (es. swap_players.py): niente scritture, si cancella la copia
                # locale, così al prossimo caricamento viene riscaricata
                print(f"Rosa di {self.team.name} non aggiornata (GW {self.gameweek}): {err}")
                try:
                    os.remove(self.team.filename)
                except OSError:
                    pass
            return str(err), err.code
        except Exception as ex:
            print(f"Errore durante il salvataggio della formazione: {ex}")
            if rest.is_network_error(ex):
                return "Senza connessione: formazione non salvata, riprova quando torna la rete", None
            return "Errore nel salvataggio della formazione, riprova", None

    async def handle_card_click(self, e):
        """
        Dettaglio delle partite del giocatore toccato: si apre subito (senza velo); i punteggi per partita,
        se non sono già in memoria, arrivano dopo con una richiesta per tutta la giornata.
        """
        card: PlayerCard = e.control
        scores = GAME_SCORES.cached(self.gameweek)
        dialog = card.show_games(scores, loading=scores is None,
                                 on_box_scores=self.layout.open_box_scores if self.layout else None)
        if scores is None and card.games:
            scores = await asyncio.to_thread(GAME_SCORES.get, self.gameweek)
            card.fill_game_scores(dialog, scores)

    async def handle_cancel(self, e):
        """Ripristina l'ultimo salvataggio (senza velo: nessuna rete)."""
        self.restore_saved_state()

    def restore_saved_state(self):
        """Ripristina i dati all'ultimo salvataggio."""
        # Ripristina Giocatori nelle card
        for i, (old_p, old_s) in enumerate(self.initial_state):
            self.cards[i].update_data(old_p, old_s)
        
        # Ripristina Formazione
        self.lineup = self.initial_lineup
        self.lineup_dd.value = self.lineup
        
        self.update_starters_layout()
        self.refresh_ui_and_data()
        self.refresh_menus()
        self.toggle_buttons(False, update=False)
        self.update()
    
    def set_team_name(self, name: str):
        """Dopo un cambio nome dalle Impostazioni: aggiorna titolo e file locale della formazione."""
        self.team.name = name
        self.team.filename = Team(name, gameweek=self.team.gameweek).filename
        self.team_name_text.value = name

    def refresh_ui_and_data(self):
        """Sincronizza i ruoli nel Team in base alla posizione delle cards e ricalcola."""
        new_ordered_players = []
        # 1. Aggiorna la roles_map nel Team in base a dove si trovano i giocatori ora
        for card in self.cards:
            self.team.roles_map[card.player.id] = card.role_type
            new_ordered_players.append(card.player)

        # Cruciale: aggiorniamo la lista players del Team con l'ordine delle cards
        self.team.players = new_ordered_players
        self.team.lineup = self.lineup # Salviamo il modulo nel team
        
        # 2. Chiedi al Team di ricalcolare il suo punteggio interno
        new_total = self.team.calculate_total_score(ROLE_CONFIGS)
        
        # 3. Aggiorna la UI
        self.total_score_text.value = f"TOTAL SCORE: {new_total:.2f}"
    
    def change_lineup(self, e):
        """Cambio modulo"""
        new_val = self.lineup_dd.value
        if new_val == self.lineup:
            return
        # 1. Correggi i giocatori incompatibili (sui dati)
        self.auto_fix_starters(new_val)
        # 2. Aggiorna la variabile di stato della formazione
        self.lineup = new_val
        self.toggle_buttons(True, update=False)
        # 3. Sposta fisicamente le righe dell'interfaccia
        self.update_starters_layout()
        # 4. Ricalcola tutti i menu a tendina per gli scambi futuri
        self.refresh_menus()
        # 5. Manda TUTTO a schermo in un colpo solo
        self.refresh_ui_and_data()
        self.update()
    
    def set_wide(self, wide: bool):
        """Cambia la disposizione (una colonna / titolari e panchina affiancati) quando cambia la larghezza."""
        if wide == self.wide:
            return
        self.wide = wide
        self.setup_static_ui()

    def has_unsaved_changes(self) -> bool:
        """True se la formazione ha scambi o modulo cambiati e non ancora salvati (barra Salva/Annulla visibile)."""
        return not self.read_only and self.controls_bar.visible

    def setup_static_ui(self):
        header = [
            # Nome squadra
            self.team_name_text,
            # Punteggio Squadra
            self.total_score_text,
            # Giornata e stato dei cambi
            self.status_text,
        ]
        starters = [
            # Dropdown formazione (nascosto in sola lettura)
            ft.Container(
                content=ft.Row([self.lineup_dd], alignment=ft.MainAxisAlignment.START),
                width=330, height=80,
                visible=not self.read_only
            ),
            # Titolari
            self.starters_container,

            self.controls_bar, # Barra Salva/Annulla
        ]
        others = [
            # Panchina
            ft.Container(
                content= ft.Column(
                    controls=[
                        ft.Row(controls=[self.cards[5], self.cards[6], self.cards[7]], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                        ft.Row(controls=[ft.Container(width=110, height=110), self.cards[8], self.cards[9]], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
                    ]
                ),
                width=290, height=300
            ),
            # Riserve
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Row(controls=[self.cards[10], self.cards[11], self.cards[12]], alignment="center"),
                        ft.Row(controls=[self.cards[13], self.cards[14]], alignment="center"),
                    ]
                )
            )
        ]
        if self.wide:
            self.controls = header + [ft.Row(
                [ft.Column(starters, horizontal_alignment="center", spacing=0),
                 ft.Column(others, horizontal_alignment="center", spacing=10)],
                alignment=ft.MainAxisAlignment.CENTER, vertical_alignment=ft.CrossAxisAlignment.START, spacing=40,
            )]
        else:
            self.controls = header + starters + others

    def update_starters_layout(self):
        """
        Dispone i titolari nel rettangolo secondo il modulo, con righe NUOVE a ogni cambio.
        Non riusare le righe spostando le card dall'una all'altra: in Flet 0.82 una card tolta da una lista e
        aggiunta a un'altra nella stessa patch può essere smontata dal client dopo lo spostamento, e la patch
        si interrompe (modulo sbagliato a video, barra Salva/Annulla bloccata): visto il 18/11 su Android e Windows.
        """
        # Il modulo è Guardie-Ali-Centri, le righe vanno dall'alto: Centri, Ali, Guardie
        row_sizes = [int(n) for n in reversed(self.lineup.split('-'))]
        rows = []
        start = 0
        for size in row_sizes:
            row_cards = self.cards[start:start + size]
            start += size
            if size == 1:
                rows.append(ft.Row(controls=row_cards, alignment=ft.MainAxisAlignment.CENTER))
            elif size == 3:
                rows.append(ft.Row(controls=row_cards, alignment=ft.MainAxisAlignment.SPACE_BETWEEN, spacing=8))
            else:
                rows.append(ft.Row(controls=row_cards, alignment=ft.MainAxisAlignment.SPACE_EVENLY))

        self.starters_container.content = ft.Column(controls=rows)

    def get_starter_roles(self, lineup_str):
        """Restituisce solo la mappa dei ruoli per i primi 5 slot (Titolari)"""
        return LINEUP_ROLES[lineup_str]

    def auto_fix_starters(self, new_lineup):
        """
        Riorganizza i titolari perché rispettino il nuovo modulo, cercando
        i sostituti tra sesto uomo, panchina e riserve con il minor numero di scambi.
        """
        roles = self.get_starter_roles(new_lineup)
        current = [(c.player, c.score) for c in self.cards]
        players = [p for p, _ in current]

        assignment = find_starter_assignment(roles, players)
        if assignment is None:
            return  # Modulo impossibile (non dovrebbe succedere: il dropdown li esclude)

        new_state = list(current)
        # I titolari scelti vanno negli slot 0-4
        for slot, src in enumerate(assignment):
            new_state[slot] = current[src]
        # I titolari esclusi prendono i posti lasciati liberi in panchina/riserve
        displaced = [i for i in range(len(roles)) if i not in assignment]
        vacated = [i for i in assignment if i >= len(roles)]
        for slot, src in zip(vacated, displaced):
            new_state[slot] = current[src]

        for card, (p, s) in zip(self.cards, new_state):
            if card.player is not p:
                card.update_data(p, s)

    def handle_swap(self, origin_idx: int, target_idx: int):
        """Logica di scambio"""
        origin_card = self.cards[origin_idx]
        target_card = self.cards[target_idx]
        old_player, old_score = origin_card.player, origin_card.score

        old_player = origin_card.player
        old_score = origin_card.score

        origin_card.update_data(target_card.player, target_card.score)
        target_card.update_data(old_player, old_score)

        self.toggle_buttons(True, update=False)
        # Ricalcola le opzioni valide per tutti visto che il campo è cambiato
        self.refresh_ui_and_data()
        self.refresh_menus()
        self.update()
    
    def refresh_menus(self):
        """
        Rigenera i menu di scambio applicando solo il vincolo di slot
        dei titolari (le posizioni richieste dal modulo per gli slot 0-4).
        """
        if not self.editable:
            for card in self.cards:
                card.swap_button.items = []
            return

        starter_roles = self.get_starter_roles(self.lineup)
        players = [c.player for c in self.cards]
        # Voci riusate tra un refresh e l'altro: {(card, destinazione): voce}. Cambiano solo testo ed elenco,
        # così la patch di uno scambio non ricrea ~150 voci (Fase 4)
        cache: dict[tuple[int, int], ft.PopupMenuItem] = self.__dict__.setdefault("_menu_items", {})

        for i, card in enumerate(self.cards):
            valid_items = []

            for j, other_card in enumerate(self.cards):
                if i == j: continue

                # Simuliamo lo scambio
                temp_players = list(players)
                temp_players[i], temp_players[j] = temp_players[j], temp_players[i]

                # Vincolo di Posizione Individuale (Solo per i Titolari 0-4)
                if any(starter_roles[idx] not in temp_players[idx].position.split('/') for idx in range(5)):
                    continue

                # Se passa il test, lo scambio è legale
                label = other_card.player.name.split()[-1]
                item = cache.get((i, j))
                if item is None:
                    item = cache[(i, j)] = ft.PopupMenuItem(
                        content=ft.Text(label),
                        on_click=lambda e, f=i, t=j: self.handle_swap(f, t)
                    )
                elif item.content.value != label:
                    item.content.value = label
                valid_items.append(item)
            if [id(x) for x in card.swap_button.items or []] != [id(x) for x in valid_items]:
                card.swap_button.items = valid_items


WEEKDAYS_IT = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]

class RoundTabs(ft.Tabs):
    """
    Una tab per elemento (giornata o squadra); build_round costruisce il contenuto di ciascuna.
    Con lazy=True un elemento si costruisce solo alla prima apertura: il calendario NBA completo
    sono migliaia di controlli, troppi da spedire al browser tutti insieme.
    In quel caso i contenuti non stanno in un TabBarView (il client non ridisegna le pagine già
    create) ma in un unico contenitore, a cui si cambia il contenuto quando cambia la tab,
    con il velo di caricamento sopra finché il nuovo contenuto non è stato spedito al browser.
    initial_index: tab selezionata all'apertura (es. la giornata in corso).
    labels: etichette delle tab (default: numero della giornata).
    build_initial: con lazy, costruisce subito la tab iniziale (visibile appena la vista compare).
    loading: velo di caricamento da usare (default: uno nuovo), se serve già dentro build_round.
    """
    def __init__(self, rounds: list, build_round, lazy: bool = False, initial_index: int = 0,
                 labels: list[str] | None = None, scrollable: bool = False, build_initial: bool = False,
                 loading: "LoadingOverlay | None" = None, arrows: bool = False):
        super().__init__(content=None, length=len(rounds))
        initial_index = initial_index if 0 <= initial_index < len(rounds) else 0
        self.selected_index = initial_index
        self.expand = True
        self.rounds = rounds
        self.build_round = build_round
        self.lazy = lazy
        self.current = initial_index  # Tab selezionata
        self.built_views = {}  # Tab già costruite (solo lazy), per indice
        self.loading = loading or LoadingOverlay()

        if lazy:
            self.on_change = self.handle_change
            self.body = ft.Container(left=0, top=0, right=0, bottom=0)  # Riempie lo Stack
            if build_initial and rounds:
                self.body.content = self.built_views[initial_index] = build_round(rounds[initial_index])
            body_area = ft.Stack([self.body, self.loading], expand=True)
        else:
            body_area = self.body = ft.TabBarView(expand=True, controls=[build_round(r) for r in rounds])

        tab_bar = ft.TabBar(
            scrollable=scrollable,
            label_text_style=ft.TextStyle(size=20),
            unselected_label_text_style=ft.TextStyle(size=17),
            label_color=ft.Colors.ORANGE,           # Colore testo selezionato
            unselected_label_color=ft.Colors.GREY,  # Colore testo non selezionato
            indicator_color=ft.Colors.ORANGE,       # Colore della linea sotto la tab
            tabs=[ft.Tab(label=label) for label in (labels or [f"{r['round_number']}" for r in rounds])]
        )
        if arrows and scrollable:
            # Col mouse una barra scorrevole non si trascina: frecce per la tab precedente / successiva
            tab_bar.expand = True
            header = ft.Row([
                ft.IconButton(ft.Icons.CHEVRON_LEFT, data=-1, on_click=self.handle_arrow, tooltip="Precedente"),
                tab_bar,
                ft.IconButton(ft.Icons.CHEVRON_RIGHT, data=1, on_click=self.handle_arrow, tooltip="Successiva"),
            ], spacing=0)
        else:
            header = tab_bar
        self.content = ft.Column(expand=True, controls=[header, body_area])

    async def show_current(self):
        """
        Mostra la giornata selezionata, costruendola se serve. Il velo resta sopra la giornata
        precedente finché la nuova non è stata spedita al browser.
        """
        if not self.lazy or not self.rounds:
            return
        view = self.built_views.get(self.current)
        if view is not None:
            if self.body.content is not view:  # Già costruita: si mostra subito, senza velo
                self.body.content = view
                self.body.update()
            return
        await self.loading.show()  # Velo solo alla prima costruzione
        try:
            view = self.built_views[self.current] = self.build_round(self.rounds[self.current])
            self.body.content = view
            self.body.update()
        finally:
            self.loading.hide()

    async def handle_change(self, e):
        self.current = int(e.data)  # e.data = indice della tab selezionata
        await self.show_current()

    async def handle_arrow(self, e):
        """Frecce (PC): tab precedente o successiva."""
        await self.select(self.current + e.control.data)

    async def select(self, index: int) -> None:
        """Seleziona la tab indicata (es. dalle frecce o tornando dalla schermata della sfida)."""
        if not 0 <= index < len(self.rounds) or index == self.current:
            return
        self.current = self.selected_index = index
        self.update()
        await self.show_current()


class CalendarView(ft.Tabs):
    """
    Calendario: scontri diretti della lega e partite NBA, divisi per giornata.
    Si apre sulla giornata indicata (quella in corso) e costruisce solo le giornate aperte.
    Le sfide della giornata in corso (current_gw) e di quelle passate si toccano: on_open_matchup(Matchup)
    apre la schermata della sfida (CalendarPanel).
    """
    def __init__(self, gameweek: int | None = None, arrows: bool = False, current_gw: int | None = None,
                 on_open_matchup=None):
        super().__init__(content=None, length=2)
        self.current_gw = current_gw
        self.on_open_matchup = on_open_matchup  # Coroutine function (Matchup) -> None; None = sfide non cliccabili
        self.expand = True # Permette alla dashboard di occupare tutto lo spazio
        self.selected_index = 0
        self.animation_duration = 300

        calendar_data = self.calendar_data = self.load_calendar() or []
        self.league_tabs: RoundTabs | None = None
        if not calendar_data:
            league_view = nba_view = ft.Text("Calendario non trovato.")
        else:
            initial = next((i for i, r in enumerate(calendar_data) if r.get("round_number") == gameweek), 0)
            # Calendario Lega visibile subito: si costruisce solo la giornata iniziale
            # Barre delle giornate scorrevoli: 24 numeri non stanno nella larghezza di un telefono
            league_view = self.league_tabs = RoundTabs(calendar_data, self.build_league_round, lazy=True,
                                    initial_index=initial, scrollable=True, build_initial=True, arrows=arrows)
            # Le giornate NBA si costruiscono solo quando si apre il Calendario NBA (vedi RoundTabs)
            nba_view = self.nba_tabs = RoundTabs(calendar_data, self.build_nba_round, lazy=True,
                                                 initial_index=initial, scrollable=True, arrows=arrows)
            self.on_change = self.handle_change

        self.content = ft.Column(
            expand=True,
            controls=[
                ft.TabBar(
                    label_color=ft.Colors.ORANGE,
                    unselected_label_color=ft.Colors.GREY,
                    indicator_color=ft.Colors.ORANGE,
                    tabs=[ft.Tab(label="Calendario Lega"), ft.Tab(label="Calendario NBA")]
                ),
                ft.TabBarView(expand=True, controls=[league_view, nba_view]),
            ],
        )

    async def show_gameweek(self, gameweek: int) -> None:
        """Porta il Calendario Lega sulla giornata indicata (es. l'ultima vista nella schermata della sfida)."""
        index = next((i for i, r in enumerate(self.calendar_data) if r.get("round_number") == gameweek), None)
        if self.league_tabs is not None and index is not None:
            await self.league_tabs.select(index)

    async def handle_change(self, e):
        """All'apertura del Calendario NBA mostra (e alla prima volta costruisce) la giornata selezionata."""
        if int(e.data) == 1:
            await self.nba_tabs.show_current()

    def load_calendar(self) -> list[dict] | None:
        cal_path = league_cache.calendar_path()
        if not cal_path.exists():
            return None
        with open(cal_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def build_league_round(self, round_data: dict) -> ft.Column:
        """Scontri diretti della giornata; nella giornata in corso e in quelle passate si toccano."""
        gw = round_data["round_number"]
        clickable = self.on_open_matchup is not None and can_open(gw, self.current_gw)
        col = ft.Column(
            controls=[
                ft.Text(f"{round_data['start_date']} - {round_data['end_date']}", size=16, weight="bold", color="amber"),
            ] + ([ft.Text("Tocca una sfida per vedere formazioni e punteggi", size=12, color="grey")]
                 if clickable else []) + [ft.Divider()]
        )
        for m in round_data["matchups"]:
            matchup = Matchup.from_calendar(gw, m)
            col.controls.append(
                ft.Container(
                    content=ft.Row([
                        # Squadra di casa
                        ft.Text(matchup.home, expand=True, text_align="right", size=14),

                        # Punteggio centrale
                        ft.Container(
                            # Largo abbastanza per due punteggi a 3 cifre sulla stessa riga
                            content=ft.Text(matchup.score_text, weight="bold", color="amber", no_wrap=True),
                            width=125,
                            alignment=ft.alignment.Alignment.CENTER
                        ),

                        # Squadra in trasferta
                        ft.Text(matchup.away, expand=True, text_align="left", size=14),
                    ]),
                    padding=10,
                    bgcolor=ft.Colors.GREY_900,
                    border_radius=8,
                    # Gestore async senza lambda: la sfida va in data
                    data=matchup,
                    ink=clickable,
                    on_click=self.handle_matchup_click if clickable else None,
                )
            )
        return col

    async def handle_matchup_click(self, e):
        await self.on_open_matchup(e.control.data)

    def build_nba_round(self, round_data: dict) -> ft.ListView:
        """Partite NBA della giornata, raggruppate per data italiana (ospiti a sinistra, casa a destra)."""
        games_by_date = round_data.get("nba_games") or {}
        view = ft.ListView(expand=True, spacing=6, controls=[
            ft.Text(f"{round_data['start_date']} - {round_data['end_date']}", size=16, weight="bold", color="amber"),
            ft.Divider()
        ])
        if not games_by_date:
            view.controls.append(ft.Text("Nessuna partita NBA disponibile", color="grey"))
            return view

        for ita_date in sorted(games_by_date):
            day = datetime.strptime(ita_date, "%Y-%m-%d")
            view.controls.append(
                ft.Text(f"{WEEKDAYS_IT[day.weekday()]} {day:%d/%m}", size=14, weight="bold", color=ft.Colors.ORANGE)
            )
            for g in games_by_date[ita_date]:
                view.controls.append(self.build_nba_game(g))
        return view

    def build_nba_game(self, g: dict) -> ft.Container:
        status = g.get("status")
        played = status in ("final", "in_progress") and g.get("home_score") is not None
        if played:
            center = f"{g['away_score']} - {g['home_score']}"
        elif status == "postponed":
            center = "Rinviata"
        else:
            center = g.get("time") or "vs"

        # A partita finita la vincente è in grassetto, la perdente in grigio
        def team_text(team, own, other, align):
            won = status == "final" and own is not None and other is not None and own > other
            lost = status == "final" and own is not None and other is not None and own < other
            return ft.Text(team, expand=True, text_align=align, size=14,
                           weight="bold" if won else None, color="grey" if lost else None)

        return ft.Container(
            content=ft.Row([
                team_text(g["away_team"], g.get("away_score"), g.get("home_score"), "right"),
                ft.Container(
                    content=ft.Column([
                        ft.Text(center, weight="bold", color="amber", no_wrap=True),
                    ] + ([ft.Text("in corso", size=10, color="grey")] if status == "in_progress" else []),
                        spacing=0, horizontal_alignment="center"),
                    width=125,
                    alignment=ft.alignment.Alignment.CENTER
                ),
                team_text(f"@ {g['home_team']}", g.get("home_score"), g.get("away_score"), "left"),
            ]),
            padding=8,
            bgcolor=ft.Colors.GREY_900,
            border_radius=8
        )


class CalendarPanel(ft.Container):
    """
    Tab Calendario: il calendario oppure, dopo il tocco su una sfida, la sua schermata (ui_sfida.MatchupView).
    Il calendario resta in memoria; tornando indietro si apre sull'ultima giornata vista nella sfida.
    """
    def __init__(self, calendar_gw: int | None, current_gw: int | None, store: MatchupLineupsStore,
                 layout: Layout | None = None, arrows: bool = False):
        super().__init__(expand=True)
        self.current_gw = current_gw
        self.store = store
        self.layout = layout
        self.arrows = arrows
        self.calendar = CalendarView(calendar_gw, arrows=arrows, current_gw=current_gw,
                                     on_open_matchup=self.open_matchup)
        self.matchup_view: MatchupView | None = None
        self.content = self.calendar

    def build_court(self, team: Team, gameweek: int) -> Court:
        """Campo in sola lettura di una squadra della sfida (nelle giornate passate senza infortuni di oggi)."""
        return Court(team, gameweek, read_only=True, layout=self.layout,
                     past=self.current_gw is not None and gameweek < self.current_gw)

    async def open_matchup(self, matchup: Matchup) -> None:
        rounds = LeagueRounds(self.calendar.calendar_data, self.current_gw)
        self.matchup_view = MatchupView(rounds, matchup, self.store, self.build_court, self.close_matchup,
                                        arrows=self.arrows)
        self.content = self.matchup_view
        self.update()
        await self.matchup_view.load()

    async def close_matchup(self) -> None:
        """
        Torna al calendario, sulla giornata vista per ultima; i campi della sfida escono dalla lista dei campi
        da adattare alla larghezza.
        """
        view = self.matchup_view
        if view is None:
            return
        if self.layout is not None:
            closed = list(view.courts.values())
            self.layout.courts = [c for c in self.layout.courts if c not in closed]
        self.matchup_view = None
        self.content = self.calendar
        self.update()
        await self.calendar.show_gameweek(view.gameweek)


class StandingsView(ft.Column):
    def __init__(self, json_path: str | None = None):
        super().__init__()
        self.json_path = json_path or str(league_cache.standings_path())
        self.expand = True
        self.scroll = ft.ScrollMode.AUTO
        self.horizontal_alignment = ft.CrossAxisAlignment.CENTER
        
        self.setup_ui()

    def load_standings_data(self) -> list:
        """Carica la classifica dal file JSON e la ordina per vittorie descrescenti."""
        if not os.path.exists(self.json_path):
            return []

        try:
            with open(self.json_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Ordina: prima per Punti classifica (vittorie + bonus miglior punteggio), in caso di parità per Punti Fatti (total_score)
            data.sort(key=lambda x: (float(x.get("standing_points", x.get("wins", 0))), x.get("total_score", 0.0)), reverse=True)
            return data
        except Exception as err:
            print(f"Errore durante il caricamento della classifica: {err}")
            return []

    def setup_ui(self):
        standings_data = self.load_standings_data()

        if not standings_data:
            self.controls = [
                ft.Container(
                    content=ft.Text("Nessun dato classifica disponibile.", size=16, color="grey"),
                    padding=20
                )
            ]
            return

        # Costruzione righe della DataTable (Posizione + Campi JSON filtrati)
        data_rows = []
        for pos, team in enumerate(standings_data, start=1):
            data_rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(f"{pos}", weight="bold", color="amber" if pos <= 3 else "white")),
                        ft.DataCell(ft.Text(team.get("team_name", "-"), weight="bold")),
                        ft.DataCell(ft.Text(f"{float(team.get('standing_points', team.get('wins', 0))):.1f}", weight="bold", color="amber")),
                        ft.DataCell(ft.Text(str(team.get("wins", 0)), color="green_400")),
                        ft.DataCell(ft.Text(str(team.get("losses", 0)), color="red_400")),
                        ft.DataCell(ft.Text(str(team.get("best_scores", 0)))),
                        ft.DataCell(ft.Text(f"{team.get('total_score', 0.0):.1f}")),
                        ft.DataCell(ft.Text(f"{team.get('total_points_against', 0.0):.1f}")),
                    ]
                )
            )

        # Tabella reattiva Flet (spazi e font ridotti per far stare tutte le colonne su telefono)
        standings_table = ft.DataTable(
            bgcolor=ft.Colors.GREY_900,
            border_radius=10,
            column_spacing=10,
            horizontal_margin=10,
            heading_row_height=45,
            heading_text_style=ft.TextStyle(size=13),
            data_text_style=ft.TextStyle(size=13),
            columns=[
                ft.DataColumn(ft.Text("#", weight="bold")),
                ft.DataColumn(ft.Text("Squadra", weight="bold")),
                ft.DataColumn(ft.Text("Pt", weight="bold", color="amber"), numeric=True),
                ft.DataColumn(ft.Text("V", weight="bold", color="green_400")),
                ft.DataColumn(ft.Text("P", weight="bold", color="red_400")),
                ft.DataColumn(ft.Text("MP", weight="bold"), numeric=True),
                ft.DataColumn(ft.Text("PF", weight="bold"), numeric=True),
                ft.DataColumn(ft.Text("PS", weight="bold"), numeric=True),
            ],
            rows=data_rows
        )

        self.controls = [
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text("Classifica Campionato", size=20, weight="bold", color="amber"),
                        ft.Divider(color="grey_800"),
                        # Scroll orizzontale di riserva se la tabella non entra comunque nello schermo
                        ft.Row([standings_table], alignment=ft.MainAxisAlignment.CENTER, scroll=ft.ScrollMode.AUTO)
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER
                ),
                padding=4
            )
        ]


class SearchView(ft.Tabs):
    """
    Tab Ricerca: Giocatori e Mercato, che scaricano i dati solo alla prima apertura (Giocatori all'ingresso
    nella tab, con open). players_view_factory riceve la funzione "Offerta" (apre il Mercato col nome) e
    crea la vista.
    """
    def __init__(self, market_view: MarketView, players_view_factory):
        super().__init__(content=None, length=2)
        self.expand = True
        self.selected_index = 0
        self.market_view = market_view
        self.players_view = players_view_factory(self.open_offer)
        self.on_change = self.handle_change
        self.content = ft.Column(expand=True, controls=[
            ft.TabBar(tabs=[ft.Tab(label="Giocatori", icon=ft.Icons.PERSON_SEARCH),
                            ft.Tab(label="Mercato", icon=ft.Icons.SWAP_HORIZ)],
                      label_color=ft.Colors.ORANGE, unselected_label_color=ft.Colors.GREY,
                      indicator_color=ft.Colors.ORANGE),
            ft.TabBarView(expand=True, controls=[self.players_view, market_view]),
        ])

    async def open(self) -> None:
        """Ingresso nella tab Ricerca: carica la sotto-tab visibile (alla prima volta i Giocatori)."""
        await self.load(self.selected_index)

    async def load(self, index: int) -> None:
        await (self.players_view if index == 0 else self.market_view).load()

    async def handle_change(self, e):
        await self.load(int(e.data))

    async def open_offer(self, player_name: str) -> None:
        """Azione "Offerta" della tabella Giocatori: passa al Mercato con il nome già scritto."""
        self.market_view.prefill(player_name)
        self.selected_index = 1
        self.update()
        await self.load(1)


def players_context(next_gw: int | None):
    """Colonne calcolate della tabella Giocatori dalla cache locale: infortuni, fanta-squadre, partite (NEXT)."""
    injuries = {int(pid): label for pid, info in load_injuries().items() if (label := injury_label(info))}
    return injuries, league_cache.owners_by_player(), league_cache.games_per_team(next_gw)


class ProfileView(ft.Stack):
    """
    Gestione Profilo: cambio di username, nome squadra e password, confermati dalla password attuale.
    Durante ogni operazione il velo di caricamento copre il modulo, come per il salvataggio della formazione.
    """
    def __init__(self, user: dict, team_row: dict, on_team_renamed=None, on_logout=None):
        super().__init__(expand=True)
        self.user = user                        # {"id", "username", "token"}: token della sessione
        self.team_row = team_row                # {"id", "name"}
        self.on_team_renamed = on_team_renamed  # (vecchio nome, nuovo nome) -> None
        self.on_logout = on_logout              # async (token) -> None: torna alla schermata di login

        def field(label, value="", password=False):
            return ft.TextField(label=label, value=value, password=password,
                                can_reveal_password=password, bgcolor="#1a1a1a")

        self.current_password = field("Password attuale", password=True)
        self.username_field = field("Username", user["username"])
        self.team_name_field = field("Nome squadra", team_row["name"])
        self.new_password = field("Nuova password", password=True)
        self.confirm_password = field("Conferma nuova password", password=True)

        def section(title, fields, on_save):
            return ft.Column([
                ft.Text(title, size=14, weight="bold", color=ft.Colors.ORANGE),
                *fields,
                ft.ElevatedButton("Salva", icon=ft.Icons.SAVE, bgcolor=ft.Colors.GREEN_700,
                                  color="white", on_click=on_save),
            ])

        form = ft.ListView(
            padding=15, spacing=10,
            left=0, top=0, right=0, bottom=0,  # Riempie lo Stack
            controls=[
                ft.Text("Ogni modifica va confermata con la password attuale", size=12, color="grey"),
                self.current_password,
                ft.Divider(color="grey_800"),
                section("Username", [self.username_field], self.save_username),
                section("Nome squadra", [self.team_name_field], self.save_team_name),
                section("Password", [
                    # Avviso: una password riusata, se trapelasse, esporrebbe anche gli altri account
                    ft.Row([
                        ft.Icon(ft.Icons.WARNING_AMBER, color="amber", size=18),
                        ft.Text("Non usare assolutamente una password che usi anche altrove "
                                "(email, banca, social...): scegline una solo per Bonkest.",
                                size=12, color="amber", expand=True),
                    ], vertical_alignment=ft.CrossAxisAlignment.START),
                    self.new_password, self.confirm_password,
                ], self.save_password),
                ft.Divider(color="grey_800"),
                ft.ElevatedButton("Esci", icon=ft.Icons.LOGOUT, bgcolor=ft.Colors.RED_700,
                                  color="white", on_click=self.handle_logout),
                # Versione installata (Fase 5): utile per l'assistenza e per sapere se aggiornare
                ft.Text(versione.descrizione(app_paths.is_native()), size=11, color="grey_500"),
            ],
        )
        self.loading = LoadingOverlay()
        self.controls = [form, self.loading]

    def show_message(self, text: str, color: str):
        # In Flet 0.82 la SnackBar va aperta con show_dialog: aggiunta a page.overlay non compare
        self.page.show_dialog(ft.SnackBar(ft.Text(text), bgcolor=color))

    async def _run(self, action, success: str) -> bool:
        """
        Esegue action(token, password attuale) in un thread: la RPC verifica la password e applica la modifica
        in una sola richiesta. True se è andato tutto bene.
        """
        if not self.current_password.value:
            self.show_message("Inserisci la password attuale", "red")
            return False
        # Il velo assorbe i tocchi: niente doppi click durante l'operazione
        await self.loading.show()
        try:
            await asyncio.to_thread(self._checked, action)
        except ValueError as err:
            self.show_message(str(err), "red")
            return False
        except Exception as err:
            print(f"Errore durante l'aggiornamento del profilo: {err}")
            self.show_message("Serve la connessione: modifica non salvata" if rest.is_network_error(err)
                              else "Errore nel salvataggio, riprova", "red")
            return False
        finally:
            self.loading.hide()
        self.current_password.value = ""
        self.update()
        self.show_message(success, "green")
        return True

    def _checked(self, action):
        """Eseguito in un thread: niente UI qui. Gli errori previsti (RpcError) sono ValueError."""
        if not self.user.get("token"):
            raise ValueError("Sessione scaduta, rifai l'accesso")
        action(self.user["token"], self.current_password.value)

    async def save_username(self, e):
        new = (self.username_field.value or "").strip()
        if new == self.user["username"]:
            return
        if await self._run(lambda token, pwd: rest.change_username(token, pwd, new), "Username aggiornato"):
            self.user["username"] = new

    async def save_team_name(self, e):
        old, new = self.team_row["name"], (self.team_name_field.value or "").strip()
        if new == old:
            return

        def action(token, pwd):
            rest.change_team_name(token, pwd, new)
            # Calendario, classifica e formazioni in cache hanno il vecchio nome: il database ha già
            # rigenerato lo snapshot, si scaricano solo le parti cambiate
            try:
                league_cache.apply_snapshot(rest.get_snapshot(league_cache.local_versions()))
            except Exception as err:
                print(f"Calendario/classifica non aggiornati dopo il cambio nome: {err}")

        if await self._run(action, "Nome squadra aggiornato"):
            self.team_row["name"] = new
            if self.on_team_renamed:
                self.on_team_renamed(old, new)

    async def save_password(self, e):
        new = self.new_password.value or ""
        if new != self.confirm_password.value:
            self.show_message("Le due password non coincidono", "red")
            return
        def action(token, pwd):
            # Gli altri dispositivi con "Ricordami" devono rifare l'accesso con la nuova password (lo fa la RPC)
            rest.change_password(token, pwd, new)

        if await self._run(action, "Password aggiornata"):
            self.new_password.value = self.confirm_password.value = ""
            self.update()

    async def handle_logout(self, e):
        # Niente hide: al termine la pagina passa alla schermata di login
        await self.loading.show()
        await self.on_logout(self.user.get("token"))


class SettingsView(ft.Tabs):
    def __init__(self, user: dict, team_row: dict, on_team_renamed=None, on_logout=None):
        super().__init__(content=None, length=0)
        self.expand = True
        self.length = 5
        self.selected_index = 0
        self.animation_duration = 300

        self.profile_view = ProfileView(user, team_row, on_team_renamed, on_logout)
        self.rules_filepath = str(app_paths.resource("assets/rules.json"))  # Incluso nel pacchetto
        self.guide_view = self._build_guide_view()

        tabs = [ft.Tab(label="Gestione Profilo", icon=ft.Icons.SPORTS_BASKETBALL),
                ft.Tab(label="Guida", icon=ft.Icons.MENU_BOOK)]
        views = [ft.Container(content=self.profile_view, padding=0),
                 ft.Container(content=self.guide_view, padding=ft.Padding.symmetric(horizontal=4))]
        self.length = len(tabs)

        self.content = ft.Column(
            expand=True,
            controls=[
                ft.TabBar(tabs=tabs),
                ft.TabBarView(expand=True, controls=views),
            ],
        )

    def _load_json_rules(self, filepath: str):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _build_guide_view(self) -> ft.Control:
        """
        Guida: una sezione apribile (ExpansionTile) per ogni titolo di assets/guida.md, testo in Markdown;
        nella sezione dei punteggi le tabelle di assets/rules.json al posto del segnaposto.
        """
        sections = load_guide(app_paths.resource("assets/guida.md"))
        if not sections:
            return ft.Text("Guida non disponibile.", color=ft.Colors.RED)
        tiles = []
        for section in sections:
            controls: list[ft.Control] = []
            for part in section.parts:
                if part == SCORE_TABLES:
                    controls += self._score_tables(self.rules_filepath)
                else:
                    controls.append(ft.Markdown(part, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB))
            tiles.append(ft.ExpansionTile(
                title=ft.Text(section.title, size=16, weight=ft.FontWeight.BOLD),
                controls=controls,
                controls_padding=ft.Padding.only(left=16, right=12, bottom=12),
                expanded_cross_axis_alignment=ft.CrossAxisAlignment.START,
                text_color=ft.Colors.AMBER,
                icon_color=ft.Colors.AMBER,
            ))
        return ft.ListView(expand=True, controls=tiles, padding=ft.Padding.only(bottom=20))

    def _score_tables(self, filepath: str) -> list[ft.Control]:
        """Tabelle dei punteggi e della classifica da rules.json (stesse di prima della Guida)."""
        data = self._load_json_rules(filepath)
        if not data:
            return [ft.Text("Errore di caricamento delle regole.", color=ft.Colors.RED)]

        view_controls = []

        for category_name, rows in data.items():
            view_controls.append(
                ft.Text(category_name.replace("_", " ").upper(), size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.ORANGE)
            )
            
            data_rows = []
            for item in rows:
                score = str(item["punteggio"])
                score_color = ft.Colors.GREEN_400 if not score.startswith("-") else ft.Colors.RED_400
                data_rows.append(
                    ft.DataRow(cells=[
                        # Font leggermente ingrandito a 13
                        ft.DataCell(ft.Text(item["azione"], size=13)),
                        ft.DataCell(ft.Text(score, size=13, weight=ft.FontWeight.BOLD, color=score_color))
                    ])
                )

            table = ft.DataTable(
                border=ft.border.all(1, ft.Colors.GREY_800),
                border_radius=6,
                # Linee di divisione verticali e orizzontali per una griglia pulita
                vertical_lines=ft.border.BorderSide(1, ft.Colors.GREY_800),
                horizontal_lines=ft.border.BorderSide(1, ft.Colors.GREY_800),
                columns=[
                    # Diamo più spazio alla colonna di sinistra impostando una larghezza fissa (es. 190 pixel)
                    ft.DataColumn(ft.Text("Azione", weight=ft.FontWeight.BOLD)),
                    # Rimozione di numeric=True per evitare lo shift sull'ultima riga testuale
                    ft.DataColumn(ft.Text("Punti", weight=ft.FontWeight.BOLD)),
                ],
                rows=data_rows,
            )
            view_controls.append(table)
            view_controls.append(ft.Divider(height=15, color=ft.Colors.TRANSPARENT))

        return view_controls


class TeamView(ft.Column):
    """
    Schermata Squadra: la giornata in corso con i punteggi e, nella finestra dei cambi,
    la formazione modificabile della giornata successiva (selezionabili con due pulsanti).
    """
    def __init__(self, current_team: Team | None, current_gw: int | None,
                 edit_team: Team | None = None, edit_gw: int | None = None,
                 edit_deadline: datetime | None = None, token: str | None = None, layout: Layout | None = None):
        super().__init__()
        self.expand = True
        self.horizontal_alignment = "center"

        self.courts: list[tuple[str, Court]] = []
        if current_team is not None:
            self.courts.append((f"Giornata {current_gw}",
                                Court(current_team, current_gw, token=token, layout=layout)))
        if edit_team is not None:
            self.courts.append((f"Formazione G{edit_gw}",
                                Court(edit_team, edit_gw, edit_deadline, token=token, layout=layout)))

        # Velo di caricamento sopra le formazioni (solo Salva: è l'unica operazione con la rete)
        self.loading = LoadingOverlay()
        for _, court in self.courts:
            court.loading = self.loading

        # Gestore async senza lambda (Flet riconosce come async solo le coroutine function): l'indice va in data
        self.switch_buttons = [
            ft.ElevatedButton(label, data=i, on_click=self.handle_switch_click)
            for i, (label, _) in enumerate(self.courts)
        ]
        content = ft.Column(expand=True, horizontal_alignment="center", left=0, top=0, right=0, bottom=0)
        content.controls = ([ft.Row(self.switch_buttons, alignment=ft.MainAxisAlignment.CENTER)]
                            if len(self.courts) > 1 else [])
        content.controls += [court for _, court in self.courts]
        self.controls = [ft.Stack([content, self.loading], expand=True)]
        self.show_court(0, refresh=False)

    def has_unsaved_changes(self) -> bool:
        return any(court.has_unsaved_changes() for _, court in self.courts)

    async def handle_switch_click(self, e):
        await self.switch_court(e.control.data)

    async def switch_court(self, index: int):
        """Passa all'altra formazione (senza velo: è già costruita, cambia solo la visibilità)."""
        if self.courts[index][1].visible:
            return
        self.show_court(index)

    def show_court(self, index: int, refresh: bool = True):
        """Mostra solo la formazione selezionata (le altre restano in memoria con le loro modifiche)."""
        for i, (_, court) in enumerate(self.courts):
            court.visible = i == index
        for i, button in enumerate(self.switch_buttons):
            button.bgcolor = "amber" if i == index else ft.Colors.GREY_800
            button.color = "black" if i == index else "white"
        if refresh:
            self.update()

    def rename_team(self, old_name: str, new_name: str):
        """
        Aggiorna le formazioni col nuovo nome e cancella i file locali col vecchio: se la squadra
        tornasse al nome precedente, si caricherebbero formazioni non più aggiornate.
        """
        for _, court in self.courts:
            court.set_team_name(new_name)
        key = os.path.basename(Team(old_name).filename).removesuffix("_state.json")
        for path in glob.glob(os.path.join(glob.escape(str(app_paths.data_dir())), f"{glob.escape(key)}_gw*_state.json")):
            os.remove(path)
        self.update()


class MainDashboard(ft.Tabs):
    def __init__(self, user: dict, team_row: dict,
                 current_team: Team | None, current_gw: int | None,
                 edit_team: Team | None = None, edit_gw: int | None = None,
                 edit_deadline: datetime | None = None, on_logout=None,
                 width: float | None = None, desktop: bool = False):
        super().__init__(content=None, length=0)
        self.expand = True # Permette alla dashboard di occupare tutto lo spazio
        self.length = 5
        self.selected_index=0
        self.animation_duration=300
        self.on_change = self.handle_tab_change
        # Larghezza della pagina: campo affiancato ed etichette più grandi sul PC (apply_width a ogni resize)
        self.layout = Layout(width, desktop)
        self.layout.open_box_scores = self.open_box_scores
        self.current_gw = current_gw  # Per i Tabellini: la giornata in corso non conta nei punteggi di giornata
        self.box_scores_return: Callable[[], None] | None = None  # Al ritorno dai Tabellini (es. riapre il dettaglio)

        # Subito solo la Squadra (la prima vista). Le altre si costruiscono alla prima apertura del tab:
        # al login si spediscono al browser meno controlli.
        self.team_view = TeamView(current_team, current_gw, edit_team, edit_gw, edit_deadline,
                                  token=user.get("token"), layout=self.layout)
        self.calendar_panel: CalendarPanel | None = None  # Costruito alla prima apertura del Calendario
        calendar_gw = current_gw if current_gw is not None else edit_gw  # Pre-campionato: la prima giornata
        # Prossima giornata per la colonna NEXT dei Giocatori: quella della formazione da schierare
        next_gw = edit_gw if edit_gw is not None else (current_gw + 1 if current_gw is not None else None)
        def build_calendar() -> CalendarPanel:
            store = MatchupLineupsStore(rest.rpc, league_cache.last_sync, league_cache.load_team, current_gw)
            self.calendar_panel = CalendarPanel(calendar_gw, current_gw, store, layout=self.layout, arrows=desktop)
            return self.calendar_panel

        self.lazy_builders = {
            1: build_calendar,
            2: StandingsView,
            3: lambda: SearchView(
                MarketView(
                    MarketService(user["token"], rest.rpc) if user.get("token") else None,
                    # Chi si può cedere: la rosa della formazione più recente (stessi giocatori in tutte le giornate)
                    lambda: (edit_team or current_team).players if (edit_team or current_team) else []),
                lambda on_offer: PlayersView(
                    PlayersTableStore(league_cache.players_table_path(), rest.rpc,
                                      league_cache.read_json, league_cache.write_json).load,
                    lambda: players_context(next_gw), next_gw,
                    on_offer=on_offer if user.get("token") else None,
                    on_box_scores=self.open_box_scores)),
            4: lambda: SettingsView(user, team_row, on_team_renamed=self.team_view.rename_team, on_logout=on_logout),
        }
        self.lazy_containers = {i: ft.Container() for i in self.lazy_builders}
        max_widths = {1: 900, 2: 900, 3: 900, 4: 600}  # Larghezza massima dei contenuti sugli schermi larghi

        self.tab_bar = ft.TabBar(
            # In Flet 0.82 scrollable è True di default (tab larghi quanto l'etichetta): così si dividono la larghezza
            scrollable=False,
            label_padding=ft.Padding.symmetric(horizontal=2),  # "Impostazioni" sta anche in 80 dp (telefono da 320)
            label_color=ft.Colors.ORANGE,           # Colore testo selezionato
            unselected_label_color=ft.Colors.GREY,  # Colore testo non selezionato
            indicator_color=ft.Colors.ORANGE,       # Colore della linea sotto la tab
            tabs=[
                ft.Tab(label="Squadra", icon=ft.Icons.SPORTS_BASKETBALL),
                ft.Tab(label="Calendario", icon=ft.Icons.CALENDAR_MONTH),
                ft.Tab(label="Classifica", icon=ft.Icons.EMOJI_EVENTS),
                ft.Tab(label="Ricerca", icon=ft.Icons.SEARCH),
                ft.Tab(label="Impostazioni", icon=ft.Icons.SETTINGS),
            ]
        )
        self._set_label_sizes()
        # Livello a tutto schermo sopra tab e contenuti, per i Tabellini (open_box_scores)
        self.box_layer = ft.Container(left=0, top=0, right=0, bottom=0, visible=False, bgcolor=ft.Colors.SURFACE)
        tabs_area = ft.Column(
            expand=True,
            controls=[
                self.tab_bar,
                ft.TabBarView(
                    expand=True,
                    controls=[
                        # Squadra (campo centrato dal Court; affiancato sopra WIDE_COURT_MIN)
                        self.team_view,
                        # Calendario, Classifica, Ricerca, Impostazioni (riempiti alla prima apertura)
                        *(max_width(self.lazy_containers[i], max_widths[i]) for i in (1, 2, 3, 4)),
                    ],
                ),
            ],
        )
        self.content = ft.Stack([tabs_area, self.box_layer], expand=True)

    def _set_label_sizes(self) -> None:
        """Etichette dei tab: piccole sul telefono (5 tab in 320-360 dp), leggibili sugli schermi larghi."""
        wide = self.layout.width >= WIDE_LABELS_MIN
        self.tab_bar.label_text_style = ft.TextStyle(size=14 if wide else 11)
        self.tab_bar.unselected_label_text_style = ft.TextStyle(size=13 if wide else 10)

    def apply_width(self, width: float | None) -> None:
        """
        Nuova larghezza della pagina (resize della finestra, rotazione): aggiorna solo se cambia una soglia
        (campo affiancato, etichette), così trascinare il bordo della finestra non ridisegna di continuo.
        """
        old_wide, old_labels = self.layout.wide, self.layout.width >= WIDE_LABELS_MIN
        self.layout.width = width or 0
        if self.layout.wide == old_wide and (self.layout.width >= WIDE_LABELS_MIN) == old_labels:
            return
        self._set_label_sizes()
        for court in self.layout.courts:
            court.set_wide(self.layout.wide)
        self.update()

    def has_unsaved_changes(self) -> bool:
        """Formazione con modifiche non salvate (per Indietro e aggiornamento silenzioso)."""
        return self.team_view.has_unsaved_changes()

    async def select_tab(self, index: int) -> None:
        """Seleziona un tab da codice (Indietro, ricostruzione dopo un aggiornamento), costruendolo se serve."""
        if index == self.selected_index:
            return
        self.selected_index = index
        self.update()
        await self.open_tab(index)

    async def open_box_scores(self, player_id: int, name: str, subtitle: str,
                              on_return: Callable[[], None] | None = None) -> None:
        """Tabellini del giocatore a tutto schermo; on_return al ritorno (es. riapre il dettaglio della card)."""
        view = self.box_view = BoxScoresView(player_id, name, subtitle, BOX_SCORES, self.close_box_scores,
                                                 current_gw=self.current_gw)
        self.box_scores_return = on_return
        self.box_layer.content = max_width(view, 900)
        self.box_layer.visible = True
        self.box_layer.update()
        await view.load()

    async def close_box_scores(self) -> None:
        if not self.box_layer.visible:
            return
        self.box_view.closed = True
        self.box_layer.visible = False
        self.box_layer.content = None
        self.box_layer.update()
        on_return, self.box_scores_return = self.box_scores_return, None
        if on_return is not None:
            on_return()

    async def handle_back(self) -> bool:
        """
        Indietro (Android): chiude i Tabellini o la schermata di una sfida aperta. False se non c'era niente
        da chiudere.
        """
        if self.box_layer.visible:
            await self.close_box_scores()
            return True
        panel = self.calendar_panel
        if self.selected_index == 1 and panel is not None and panel.matchup_view is not None:
            await panel.close_matchup()
            return True
        return False

    async def handle_tab_change(self, e):
        await self.open_tab(int(e.data))  # e.data = indice del tab selezionato

    async def open_tab(self, index: int) -> None:
        """Al primo ingresso in una tab costruisce la vista; Ricerca carica i dati della sotto-tab visibile."""
        if index in self.lazy_builders:
            container = self.lazy_containers[index]
            container.content = self.lazy_builders.pop(index)()
            container.update()
        view = self.lazy_containers[index].content if index in self.lazy_containers else None
        if isinstance(view, SearchView):
            await view.open()

class LoginView(ft.Column):
    def __init__(self, page: ft.Page, on_login_success, client: dict | None = None):
        super().__init__()
        self.app_page = page
        self.on_login_success = on_login_success
        self.client = client  # Chi accede, per client_usage (aggiornamenti.client_info, Fase 6)
        self.alignment = ft.MainAxisAlignment.CENTER
        self.horizontal_alignment = ft.CrossAxisAlignment.CENTER
        
        self.expand = True  # Centrata in verticale nell'area sicura

        # Invio nello username passa alla password, Invio nella password accede (PC)
        self.username_field = ft.TextField(label="Username", width=280, bgcolor="#1a1a1a",
                                           on_submit=self._focus_password)
        self.password_field = ft.TextField(label="Password", width=280, password=True, can_reveal_password=True,
                                           bgcolor="#1a1a1a", on_submit=self._check_login)
        self.remember_checkbox = ft.Checkbox(label="Ricordami", value=False)
        self.error_text = ft.Text("", color="red")
        self.login_button = ft.ElevatedButton("Entra", on_click=self._check_login, bgcolor="amber", color="black")

        self.controls = [
            ft.Icon(ft.Icons.SPORTS_BASKETBALL, size=80, color="amber"),
            ft.Text("Bonkest", size=24, weight="bold"),
            self.username_field,
            self.password_field,
            ft.Container(content=self.remember_checkbox, width=280),  # Allineata ai campi
            self.error_text,
            self.login_button
        ]

    async def _focus_password(self, e):
        await self.password_field.focus()

    async def _check_login(self, e):
        if self.login_button.disabled:
            return  # Accesso già in corso (doppio Invio)
        # Niente doppi click mentre si verificano le credenziali e si caricano i dati
        self.login_button.disabled = True
        self.update()
        try:
            # Una richiesta: profilo, token, contesto della lega e dati cambiati rispetto alla cache locale
            rest.misura_inizio("accesso")
            remember = bool(self.remember_checkbox.value)
            user = await asyncio.to_thread(rest.login_bundle,
                                           (self.username_field.value or "").strip(),
                                           self.password_field.value or "", remember,
                                           league_cache.local_versions(), self.client)
            self.error_text.value = "" if user else "Credenziali errate"
        except Exception as err:
            print(f"Errore durante il login: {err}")
            user, self.error_text.value = None, "Server non raggiungibile, riprova"

        if user:
            await self.on_login_success(user, remember=remember)
            return
        self.login_button.disabled = False
        self.update()
