"""
Schermata Tabellini: le statistiche di ogni partita della stagione di un giocatore, a tutto schermo sopra la
dashboard (MainDashboard.open_box_scores in ui_court.py). Si apre dal menu del nome nella tabella Giocatori e dal
pulsante "Tabellini" nel dettaglio della card; la freccia (o Indietro su Android) riporta dove si era.
Due pagine (tab). Riepilogo: medie della stagione e casa/trasferta, punteggio di giornata (in tutto e per numero
di partite) e grafico dell'FP partita per partita con la media mobile. Partite: tabella delle partite per giornata
(dalla più recente) con l'intestazione ferma e "Tutte le colonne".
I dati e i calcoli sono in tabellini.py.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import flet as ft
import flet.canvas as cv

from tabellini import (COLUMNS, MOVING_WINDOW, GameLine, PlayerGamesStore, bubble_position, chart_points,
                       chart_width, gameweek_bests, gameweek_spans, gameweek_stats, group_by_gameweek, moving_average, nearest_index, summarize,
                       y_ticks)

# Qui e non da ui_court: ui_court importa questo modulo (niente import circolari)
WEEKDAYS_IT = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]
# Data senza giorno della settimana (c'è nel fumetto del grafico): col testo ingrandito di Android "Sab 19/12"
# non stava nella colonna. Larghezze con margine per la dimensione carattere del sistema
DATE_WIDTH, OPP_WIDTH = 48, 56
CELL_PAD = 4
DIVIDER = ft.BorderSide(1, "#333333")  # Come la griglia della tabella Giocatori
CHART_HEIGHT = 190
SCROLLBAR = 12      # Spazio sotto il grafico per la barra di scorrimento
AXIS_WIDTH = 28     # Asse y fermo a sinistra, con i valori
SIDE = 8            # Margine ai lati dei punti (il primo e l'ultimo non toccano i bordi)
TOP_PAD = 8         # Margine in alto: punti e valori dell'asse non vengono tagliati
BUBBLE_W, BUBBLE_H = 150, 38  # Fumetto della partita toccata
BEST_EXTRA = 14     # Riga in più nel fumetto della partita che conta per la giornata
X_LABELS = 16       # Spazio in basso per le etichette delle giornate
MIN_LABEL_SPAN = 18  # Larghezza minima di un tratto per scriverci la giornata (tante giornate: etichette alterne)
DOT_COLOR, AVERAGE_COLOR, SELECTED_COLOR = ft.Colors.GREY_400, ft.Colors.ORANGE, ft.Colors.WHITE
BEST_COLOR = ft.Colors.AMBER  # Cerchio vuoto: la partita che conta (ambra come nel dettaglio della card)
AXIS_TEXT = ft.TextStyle(size=10, color=ft.Colors.GREY_500)


def short_date(game: GameLine) -> str:
    return f"{WEEKDAYS_IT[game.day.weekday()][:3]} {game.day:%d/%m}"


class FptsChart(ft.Stack):
    """
    FP di ogni partita giocata (punti) e media mobile (linea) disegnati con flet.canvas, con divisori ed
    etichette delle giornate. Con tante partite l'area dei punti si allarga (almeno PX_PER_GAME a partita) e
    scorre in orizzontale; l'asse y resta fermo a sinistra e all'apertura si vedono le partite più recenti.
    Un tocco seleziona la partita più vicina: un fumetto sopra il punto ne mostra data, avversario e FP.
    Un cerchio vuoto segna in ogni giornata la partita migliore, quella che conta per il punteggio di giornata.
    """

    def __init__(self, games: list[GameLine]):
        super().__init__(height=CHART_HEIGHT + SCROLLBAR)
        self.games = games  # Solo partite giocate con FP, in ordine cronologico
        self.values = [g.fpts or 0.0 for g in games]
        self.average = moving_average(self.values)
        self.ticks = y_ticks(self.values)
        self.spans = gameweek_spans([g.gameweek for g in games])
        self.bests = gameweek_bests(self.values, self.spans)
        self.selected: int | None = None
        self.plot_width: float | None = None
        self.view: tuple[float, float] = (0.0, 1.0)  # Parte visibile dell'area dei punti (scorrendo cambia)
        self.xs: list[float] = []  # Ascisse dei punti nell'ultimo disegno, per trovare il punto toccato
        self.dots: list[tuple[float, float]] = []
        # Canvas invisibile a tutta larghezza: serve solo a sapere quanto spazio c'è (on_resize)
        measure = cv.Canvas(left=0, top=0, right=0, bottom=0, on_resize=self.handle_resize)
        self.axis = cv.Canvas(width=AXIS_WIDTH, height=CHART_HEIGHT)
        self.plot = cv.Canvas(width=1, height=CHART_HEIGHT)
        # Barra di scorrimento sempre visibile: col mouse si trascina quella (sul telefono si scorre col dito).
        # L'altezza in più (SCROLLBAR) tiene la barra sotto le etichette delle giornate
        # Lista orizzontale "rovesciata" (reverse): parte dal fondo, cioè dalle partite più recenti, senza
        # comandi di scorrimento (uno scroll_to subito dopo il disegno arriva prima del nuovo layout)
        self.scroller = ft.ListView([ft.GestureDetector(content=self.plot, on_tap_up=self.handle_tap)],
                                    horizontal=True, reverse=True, scroll=ft.ScrollMode.ALWAYS,
                                    height=CHART_HEIGHT + SCROLLBAR, expand=True,
                                    on_scroll=self.handle_scroll, scroll_interval=200)
        self.controls = [measure, ft.Row([ft.Container(self.axis, alignment=ft.Alignment.TOP_LEFT), self.scroller],
                                         spacing=0, vertical_alignment=ft.CrossAxisAlignment.START)]

    async def handle_resize(self, e: cv.CanvasResizeEvent) -> None:
        """Il canvas conosce la larghezza solo dopo essere comparso: si disegna qui (e a ogni resize)."""
        available = max(e.width - AXIS_WIDTH, 1)
        self.plot_width = chart_width(len(self.values), available)
        self.view = (self.plot_width - available, self.plot_width)  # All'inizio: la fine (lista rovesciata)
        self.plot.width = self.plot_width
        self.draw()
        self.update()

    async def handle_scroll(self, e: ft.OnScrollEvent) -> None:
        """Tiene la parte visibile: il fumetto ci deve stare dentro. Rovesciata: pixels conta dalla fine."""
        if self.plot_width is not None:
            right = self.plot_width - e.pixels
            self.view = (right - e.viewport_dimension, right)

    async def handle_tap(self, e) -> None:
        """Tocco completato (non un trascinamento per scorrere): seleziona o deseleziona la partita più vicina."""
        if e.local_position is None or not self.xs:
            return
        index = nearest_index(self.xs, e.local_position.x)
        self.selected = None if index == self.selected else index
        self.draw()
        self.plot.update()

    def draw(self) -> None:
        width, height = self.plot_width or 1, CHART_HEIGHT
        plot_w, plot_h = max(width - 2 * SIDE, 1), max(height - TOP_PAD - X_LABELS, 1)
        top_value = self.ticks[-1]
        bottom = TOP_PAD + plot_h
        grid = ft.Paint(color=ft.Colors.GREY_800, stroke_width=1)
        axis: list[cv.Shape] = []
        shapes: list[cv.Shape] = []
        for tick in self.ticks:  # Linee orizzontali nel grafico, valori nell'asse fermo a sinistra
            y = TOP_PAD + plot_h * (1 - tick / top_value)
            shapes.append(cv.Line(0, y, width, y, paint=grid))
            axis.append(cv.Text(AXIS_WIDTH - 4, y, f"{tick:.0f}", style=AXIS_TEXT, alignment=ft.Alignment.CENTER_RIGHT))
        self.axis.shapes = axis
        self.dots = [(x + SIDE, y + TOP_PAD) for x, y in chart_points(self.values, plot_w, plot_h, top_value)]
        self.xs = [x for x, _ in self.dots]
        # Giornate: divisorio verticale a metà tra l'ultima partita di una e la prima della successiva
        divider = ft.Paint(color=ft.Colors.GREY_700, stroke_width=1, stroke_dash_pattern=[3, 3])
        for prev, span in zip(self.spans, self.spans[1:]):
            x = (self.xs[prev.last] + self.xs[span.first]) / 2
            shapes.append(cv.Line(x, TOP_PAD, x, bottom, paint=divider))
        last_label = -1e9
        for span in self.spans:
            start = (self.xs[span.first - 1] + self.xs[span.first]) / 2 if span.first else 0
            end = (self.xs[span.last] + self.xs[span.last + 1]) / 2 if span.last + 1 < len(self.xs) else width
            center = (start + end) / 2
            if center - last_label >= MIN_LABEL_SPAN:  # Etichette che non si sovrappongono
                shapes.append(cv.Text(center, bottom + 2, span.label, style=AXIS_TEXT,
                                      alignment=ft.Alignment.TOP_CENTER))
                last_label = center
        shapes += [cv.Circle(x, y, 3, paint=ft.Paint(color=DOT_COLOR)) for x, y in self.dots]
        ring = ft.Paint(color=BEST_COLOR, stroke_width=1.5, style=ft.PaintingStyle.STROKE)
        shapes += [cv.Circle(*self.dots[i], 6, paint=ring) for i in sorted(self.bests)]
        line = [(x + SIDE, y + TOP_PAD) for x, y in chart_points(self.average, plot_w, plot_h, top_value)]
        if len(line) > 1:
            shapes.append(cv.Points([ft.Offset(x, y) for x, y in line], point_mode=cv.PointMode.POLYGON,
                                    paint=ft.Paint(color=AVERAGE_COLOR, stroke_width=2.5,
                                                   style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND)))
        if self.selected is not None:
            shapes += self._bubble(self.selected, width)
        self.plot.shapes = shapes

    def _bubble(self, index: int, width: float) -> list[cv.Shape]:
        """Punto evidenziato e fumetto con data, avversario, giornata, FP e media mobile."""
        game, (x, y) = self.games[index], self.dots[index]
        week = f" · G{game.gameweek}" if game.gameweek is not None else ""
        best = index in self.bests
        h = BUBBLE_H + (BEST_EXTRA if best else 0)
        left, top = bubble_position(x, y, BUBBLE_W, h, *self.view)
        shapes = [
            cv.Circle(x, y, 4.5, paint=ft.Paint(color=SELECTED_COLOR)),  # Dentro il cerchio ambra, se c'è
            cv.Rect(left, top, BUBBLE_W, h, border_radius=6, paint=ft.Paint(color=ft.Colors.GREY_900)),
            cv.Rect(left, top, BUBBLE_W, h, border_radius=6,
                    paint=ft.Paint(color=SELECTED_COLOR, stroke_width=1, style=ft.PaintingStyle.STROKE)),
            cv.Text(left + BUBBLE_W / 2, top + 5, f"{short_date(game)} {game.opponent_text}{week}",
                    style=ft.TextStyle(size=11, color=ft.Colors.GREY_300), alignment=ft.Alignment.TOP_CENTER),
            cv.Text(left + BUBBLE_W / 2, top + 20,
                    f"{self.values[index]:.1f} FP · media {self.average[index]:.1f}",
                    style=ft.TextStyle(size=12, color=SELECTED_COLOR, weight=ft.FontWeight.BOLD),
                    alignment=ft.Alignment.TOP_CENTER),
        ]
        if best:
            shapes.append(cv.Text(left + BUBBLE_W / 2, top + 36, f"conta per G{game.gameweek}",
                                  style=ft.TextStyle(size=11, color=BEST_COLOR), alignment=ft.Alignment.TOP_CENTER))
        return shapes


def legend() -> ft.Column:
    return ft.Column([
        ft.Row([
            ft.Container(width=8, height=8, border_radius=4, bgcolor=DOT_COLOR),
            ft.Text("FP partita", size=11, color="grey"),
            ft.Container(width=16, height=3, bgcolor=AVERAGE_COLOR),
            ft.Text(f"media ultime {MOVING_WINDOW}", size=11, color="grey"),
            ft.Container(width=10, height=10, border_radius=5, border=ft.Border.all(1.5, BEST_COLOR)),
            ft.Text("conta per la giornata", size=11, color="grey"),
            ft.Text("G = giornata", size=11, color="grey"),
        ], spacing=6, wrap=True),
        ft.Text("Tocca un punto per i dettagli; con tante partite il grafico scorre di lato", size=11,
                color="grey"),
    ], spacing=2)


def table_width(all_columns: bool) -> float:
    """Larghezza della tabella delle partite (celle a larghezza fissa più i margini interni)."""
    widths = [DATE_WIDTH, OPP_WIDTH] + [c.width for c in COLUMNS if all_columns or c.base]
    return sum(w + 2 * CELL_PAD for w in widths) + 2


def section_title(text: str, first: bool = False) -> ft.Container:
    """Titolo di sezione: più grande del testo e staccato dalla sezione sopra."""
    return ft.Container(ft.Text(text, size=15, weight=ft.FontWeight.BOLD),
                        padding=ft.Padding.only(top=0 if first else 14),
                        border=None if first else ft.Border.only(top=DIVIDER))


class BoxScoresView(ft.Column):
    """Tabellini di un giocatore. on_close: coroutine che toglie la schermata (MainDashboard.close_box_scores)."""

    def __init__(self, player_id: int, name: str, subtitle: str, store: PlayerGamesStore,
                 on_close: Callable[[], Awaitable[None]], current_gw: int | None = None):
        super().__init__(expand=True, spacing=6)
        self.player_id = player_id
        self.current_gw = current_gw  # Giornata in corso: esclusa dai punteggi di giornata (non è finita)
        self.store = store
        self.on_close = on_close
        self.closed = False  # Chiusa prima che arrivassero i dati: la risposta si scarta
        self.extra_cells: list[ft.Control] = []  # Celle delle colonne in più ("Tutte le colonne")
        self.subtitle = ft.Text(subtitle, size=12, color="grey")
        self.body = ft.Container(expand=True, alignment=ft.alignment.Alignment.TOP_CENTER)
        self.controls = [
            ft.Row([
                ft.IconButton(ft.Icons.ARROW_BACK, on_click=self.handle_close, tooltip="Indietro"),
                ft.Column([ft.Text(name, size=18, weight="bold", max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                           self.subtitle], spacing=0, expand=True),
            ], spacing=4),
            self.body,
        ]
        self._show_loading()

    def _show_loading(self) -> None:
        self.body.content = ft.Column([ft.ProgressRing(), ft.Text("Caricamento tabellini...")],
                                      horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    async def load(self) -> None:
        # In un thread: il loop di Flet resta libero e lo spinner gira
        games = await asyncio.to_thread(self.store.get, self.player_id)
        if self.closed:
            return
        if games is None:
            self.body.content = ft.Column([
                ft.Text("Tabellini non disponibili: controlla la connessione e riprova", color="grey",
                        text_align=ft.TextAlign.CENTER),
                ft.TextButton("Riprova", icon=ft.Icons.REFRESH, on_click=self.handle_retry),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        elif not games:
            self.body.content = ft.Text("Nessuna partita in questa stagione", color="grey")
        else:
            self.body.content = self._build(games)
        self.update()

    def _build(self, games: list[GameLine]) -> ft.Tabs:
        """Due pagine: Riepilogo (medie, punteggio di giornata, grafico) e Partite (tabella, intestazione ferma)."""
        self.pages = [self._summary_page(games), self._games_page(games)]
        self.page_area = ft.Container(self.pages[0], expand=True)
        # Solo TabBar, niente TabBarView: lo scorrimento laterale tra pagine litigherebbe con grafico e tabella
        return ft.Tabs(length=2, selected_index=0, expand=True, on_change=self.handle_page, content=ft.Column([
            ft.TabBar(tabs=[ft.Tab(label="Riepilogo"), ft.Tab(label="Partite")],
                      label_color=ft.Colors.ORANGE, unselected_label_color=ft.Colors.GREY,
                      indicator_color=ft.Colors.ORANGE),
            self.page_area,
        ], expand=True, spacing=6))

    def _summary_page(self, games: list[GameLine]) -> ft.ListView:
        summary = summarize(games)
        avg = summary.averages
        self.subtitle.value += f" · {summary.played} partite" + (f" · {summary.dnp} DNP" if summary.dnp else "")
        averages = " · ".join(f"{avg[k]:.1f} {label}" for k, label in
                              (("pts", "punti"), ("reb", "rimbalzi"), ("ast", "assist"), ("min", "minuti"))
                              if k in avg)
        played = [g for g in games if not g.dnp and g.fpts is not None]
        controls: list[ft.Control] = [
            section_title("Medie a partita (partite giocate)", first=True),
            ft.Row([ft.Text(f"{avg['fpts']:.1f} FP" if "fpts" in avg else "- FP", size=16, weight="bold",
                            color="amber"),
                    ft.Text(averages, size=13)], spacing=10, wrap=True),
            ft.Text(f"FP medio in casa {summary.home.text} · in trasferta {summary.away.text}", size=12,
                    color="grey"),
            ft.Text("Con poche partite le differenze tra casa e trasferta possono essere dovute al caso.", size=11,
                    color="grey"),
            *self._gameweek_section(games, avg.get("fpts")),
        ]
        if played:
            controls += [section_title("FP partita per partita"), legend(), FptsChart(played)]
        return ft.ListView(controls, expand=True, spacing=8, padding=ft.Padding.only(left=8, right=8, bottom=16))

    def _games_page(self, games: list[GameLine]) -> ft.Column:
        """
        Tabella delle partite come la tabella Giocatori: l'intestazione sta fuori dalla lista che scorre in
        verticale (resta ferma), tutto insieme scorre in orizzontale.
        """
        toggle = ft.Checkbox(label="Tutte le colonne", value=False, on_change=self.handle_toggle)
        rows = self._table_rows(games)
        rows.append(ft.Container(ft.Text(
            "FP con i pesi di punteggio attuali: nelle giornate 1-7 può differire da quello usato allora.",
            size=11, color="grey"), padding=ft.Padding.only(left=CELL_PAD, top=10, right=CELL_PAD)))
        self.table_box = ft.Column([self._header_row(), ft.ListView(rows, expand=True)],
                                   width=table_width(False), spacing=0)
        return ft.Column([
            toggle,
            ft.Row([self.table_box], scroll=ft.ScrollMode.AUTO, expand=True,
                   vertical_alignment=ft.CrossAxisAlignment.STRETCH),
        ], expand=True, spacing=4)

    async def handle_page(self, e) -> None:
        self.page_area.content = self.pages[int(e.data)]
        self.page_area.update()

    def _gameweek_section(self, games: list[GameLine], per_game: float | None) -> list[ft.Control]:
        """Punteggio di giornata (la partita migliore): media, scarto dalla media a partita e per numero di partite."""
        stats = gameweek_stats(games, self.current_gw)
        if stats.average is None:
            return []
        gain = f" ({stats.average - per_game:+.1f} sulla media a partita)" if per_game is not None else ""

        def row(values: tuple[str, str, str], color: str | None = None, weight: str | None = None) -> ft.Row:
            return ft.Row([ft.Text(v, size=12, width=w, color=color, weight=weight,
                                   text_align=ft.TextAlign.RIGHT if i else ft.TextAlign.LEFT)
                           for i, (v, w) in enumerate(zip(values, (130, 70, 80)))], spacing=8)

        table = [row(("Partite in giornata", "Giornate", "Media FP"), color="grey")]
        table += [row((str(r.games), str(r.gameweeks), f"{r.average:.1f}"), weight="bold") for r in stats.by_games]
        return [
            section_title("Punteggio di giornata"),
            ft.Text(spans=[ft.TextSpan(f"{stats.average:.1f} FP", ft.TextStyle(size=16, weight=ft.FontWeight.BOLD,
                                                                                color=ft.Colors.AMBER)),
                           ft.TextSpan(f" di media{gain}", ft.TextStyle(size=13))]),
            ft.Text(f"Conta la partita migliore della giornata. {stats.gameweeks} giornate concluse in cui ha "
                    "giocato; le partite in giornata comprendono i DNP.", size=12, color="grey"),
            ft.Column(table, spacing=2),
            ft.Text("Con poche giornate per riga le medie dipendono molto dal caso.", size=11, color="grey"),
        ]

    def _header_row(self) -> ft.Container:
        return self._row([("DATA", DATE_WIDTH, None), ("AVV", OPP_WIDTH, None)],
                         [(c, c.label) for c in COLUMNS], size=11, color="grey", header=True)

    def _table_rows(self, games: list[GameLine]) -> list[ft.Control]:
        """Griglia con divisori di righe e colonne; una riga per partita sotto il titolo della giornata."""
        rows: list[ft.Control] = []
        for group in group_by_gameweek(games):
            rows.append(ft.Container(ft.Text(group.title, size=13, weight="bold", color="amber"),
                                     padding=ft.Padding.only(left=CELL_PAD, top=10, bottom=2)))
            for g in group.games:
                rows.append(self._row(
                    [(f"{g.day:%d/%m}", DATE_WIDTH, "grey"), (g.opponent_text, OPP_WIDTH, None)],
                    [(c, g.text(c)) for c in COLUMNS], size=13, dnp=g.dnp))
        return rows

    def _row(self, fixed: list[tuple[str, int, str | None]], cells: list[tuple], size: int,
             color: str | None = None, header: bool = False, dnp: bool = False) -> ft.Container:
        def cell(text: ft.Text, width: int, right: bool) -> ft.Container:
            return ft.Container(text, width=width + 2 * CELL_PAD, padding=ft.Padding.symmetric(horizontal=CELL_PAD),
                                alignment=(ft.alignment.Alignment.CENTER_RIGHT if right
                                           else ft.alignment.Alignment.CENTER_LEFT),
                                border=ft.Border.only(right=DIVIDER))

        bold = None if header else ft.FontWeight.BOLD
        controls: list[ft.Control] = [
            cell(ft.Text(value, size=size, no_wrap=True, color=text_color or color,
                         weight=bold if i == 1 else None), width, right=False)
            for i, (value, width, text_color) in enumerate(fixed)]
        for column, value in cells:
            fpts = column.key == "fpts" and not header
            box = cell(ft.Text(value, size=size, no_wrap=True,
                               color="grey" if dnp else ("amber" if fpts else color),
                               weight=ft.FontWeight.BOLD if fpts else None), column.width, right=True)
            if not column.base:
                box.visible = False
                self.extra_cells.append(box)
            controls.append(box)
        return ft.Container(ft.Row(controls, spacing=0), height=26 if header else 30,
                            border=ft.Border.only(bottom=DIVIDER, top=DIVIDER if header else None))

    async def handle_toggle(self, e) -> None:
        """Mostra o nasconde le colonne in più: si cambia solo la visibilità, niente controlli nuovi."""
        for cell in self.extra_cells:
            cell.visible = bool(e.control.value)
        self.table_box.width = table_width(bool(e.control.value))
        self.update()

    async def handle_retry(self, e) -> None:
        self._show_loading()
        self.update()
        await self.load()

    async def handle_close(self, e) -> None:
        await self.on_close()
