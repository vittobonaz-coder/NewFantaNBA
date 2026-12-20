"""
Schermata Tabellini: le statistiche di ogni partita della stagione di un giocatore, a tutto schermo sopra la
dashboard (MainDashboard.open_box_scores in ui_court.py). Si apre dal menu del nome nella tabella Giocatori e dal
pulsante "Tabellini" nel dettaglio della card; la freccia (o Indietro su Android) riporta dove si era.
Dall'alto: medie della stagione e casa/trasferta, grafico dell'FP partita per partita con la media mobile,
tabella delle partite raggruppate per giornata (dalla più recente), con "Tutte le colonne".
I dati e i calcoli sono in tabellini.py.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import flet as ft
import flet.canvas as cv

from tabellini import (COLUMNS, MOVING_WINDOW, GameLine, PlayerGamesStore, chart_points, gameweek_spans,
                       group_by_gameweek, moving_average, nearest_index, summarize, y_ticks)

# Qui e non da ui_court: ui_court importa questo modulo (niente import circolari)
WEEKDAYS_IT = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]
DATE_WIDTH, OPP_WIDTH = 66, 54
CELL_PAD = 4
DIVIDER = ft.BorderSide(1, "#333333")  # Come la griglia della tabella Giocatori
CHART_HEIGHT = 180
AXIS_WIDTH = 26     # Spazio a sinistra per i valori dell'asse y
X_LABELS = 16       # Spazio in basso per le etichette delle giornate
MIN_LABEL_SPAN = 18  # Larghezza minima di un tratto per scriverci la giornata (tante giornate: etichette alterne)
DOT_COLOR, AVERAGE_COLOR, SELECTED_COLOR = ft.Colors.GREY_400, ft.Colors.ORANGE, ft.Colors.AMBER
AXIS_TEXT = ft.TextStyle(size=10, color=ft.Colors.GREY_500)


def short_date(game: GameLine) -> str:
    return f"{WEEKDAYS_IT[game.day.weekday()][:3]} {game.day:%d/%m}"


class FptsChart(ft.Column):
    """
    FP di ogni partita giocata (punti) e media mobile (linea) su un canvas del pacchetto Flet, con divisori e
    etichette delle giornate. Un tocco seleziona la partita più vicina: sotto il grafico data, avversario e FP.
    """

    def __init__(self, games: list[GameLine]):
        super().__init__(spacing=4)
        self.games = games  # Solo partite giocate con FP, in ordine cronologico
        self.values = [g.fpts or 0.0 for g in games]
        self.average = moving_average(self.values)
        self.ticks = y_ticks(self.values)
        self.spans = gameweek_spans([g.gameweek for g in games])
        self.selected: int | None = None
        self.size: tuple[float, float] | None = None
        self.xs: list[float] = []  # Ascisse dei punti nell'ultimo disegno, per trovare il punto toccato
        self.canvas = cv.Canvas(expand=True, on_resize=self.handle_resize)
        self.info = ft.Text("Tocca un punto per vedere la partita", size=12, color="grey")
        self.controls = [
            ft.GestureDetector(content=ft.Container(self.canvas, height=CHART_HEIGHT), on_tap_down=self.handle_tap),
            self.info,
        ]

    async def handle_resize(self, e: cv.CanvasResizeEvent) -> None:
        """Il canvas conosce la sua larghezza solo dopo essere comparso: si disegna qui (e a ogni resize)."""
        self.size = (e.width, e.height)
        self.draw()
        self.canvas.update()

    async def handle_tap(self, e) -> None:
        if self.size is None or e.local_position is None:
            return
        self.selected = nearest_index(self.xs, e.local_position.x)
        if self.selected is None:
            return
        game = self.games[self.selected]
        week = f" · G{game.gameweek}" if game.gameweek is not None else ""
        self.info.value = (f"{short_date(game)} {game.opponent_text}{week}: {self.values[self.selected]:.1f} FP"
                           f" · media ultime {MOVING_WINDOW}: {self.average[self.selected]:.1f}")
        self.info.color, self.info.weight = SELECTED_COLOR, ft.FontWeight.BOLD
        self.draw()
        self.update()

    def draw(self) -> None:
        width, height = self.size or (0, 0)
        pad = 8  # Margine in alto: punti e valori dell'asse non vengono tagliati
        left = AXIS_WIDTH + 6
        plot_w, plot_h = max(width - left - 6, 1), max(height - pad - X_LABELS, 1)
        top_value = self.ticks[-1]
        shift = lambda pts: [(x + left, y + pad) for x, y in pts]  # noqa: E731
        grid = ft.Paint(color=ft.Colors.GREY_800, stroke_width=1)
        shapes: list[cv.Shape] = []
        for tick in self.ticks:  # Linee orizzontali con il valore a sinistra
            y = pad + plot_h * (1 - tick / top_value)
            shapes.append(cv.Line(AXIS_WIDTH, y, width, y, paint=grid))
            shapes.append(cv.Text(0, y - 7, f"{tick:.0f}", style=AXIS_TEXT))
        dots = shift(chart_points(self.values, plot_w, plot_h, top_value))
        self.xs = [x for x, _ in dots]
        # Giornate: divisorio verticale a metà tra l'ultima partita di una e la prima della successiva
        divider = ft.Paint(color=ft.Colors.GREY_700, stroke_width=1, stroke_dash_pattern=[3, 3])
        bottom = pad + plot_h
        for prev, span in zip(self.spans, self.spans[1:]):
            x = (self.xs[prev.last] + self.xs[span.first]) / 2
            shapes.append(cv.Line(x, pad, x, bottom, paint=divider))
        last_label = -1e9
        for i, span in enumerate(self.spans):
            start = (self.xs[span.first - 1] + self.xs[span.first]) / 2 if span.first else left
            end = (self.xs[span.last] + self.xs[span.last + 1]) / 2 if span.last + 1 < len(self.xs) else width
            center = (start + end) / 2
            if center - last_label >= MIN_LABEL_SPAN:  # Etichette che non si sovrappongono
                shapes.append(cv.Text(center, bottom + 2, span.label, style=AXIS_TEXT,
                                      alignment=ft.Alignment.TOP_CENTER))
                last_label = center
        line = shift(chart_points(self.average, plot_w, plot_h, top_value))
        if self.selected is not None:  # Partita selezionata: linea verticale e cerchio evidenziato
            x, y = dots[self.selected]
            shapes.append(cv.Line(x, pad, x, bottom, paint=ft.Paint(color=SELECTED_COLOR, stroke_width=1)))
        shapes += [cv.Circle(x, y, 3, paint=ft.Paint(color=DOT_COLOR)) for x, y in dots]
        if len(line) > 1:
            shapes.append(cv.Points([ft.Offset(x, y) for x, y in line], point_mode=cv.PointMode.POLYGON,
                                    paint=ft.Paint(color=AVERAGE_COLOR, stroke_width=2.5,
                                                   style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND)))
        if self.selected is not None:
            x, y = dots[self.selected]
            shapes.append(cv.Circle(x, y, 6, paint=ft.Paint(color=SELECTED_COLOR)))
        self.canvas.shapes = shapes


def legend() -> ft.Row:
    return ft.Row([
        ft.Container(width=8, height=8, border_radius=4, bgcolor=DOT_COLOR),
        ft.Text("FP partita", size=11, color="grey"),
        ft.Container(width=16, height=3, bgcolor=AVERAGE_COLOR),
        ft.Text(f"media ultime {MOVING_WINDOW}", size=11, color="grey"),
        ft.Text("· G = giornata", size=11, color="grey"),
    ], spacing=6, wrap=True)


class BoxScoresView(ft.Column):
    """Tabellini di un giocatore. on_close: coroutine che toglie la schermata (MainDashboard.close_box_scores)."""

    def __init__(self, player_id: int, name: str, subtitle: str, store: PlayerGamesStore,
                 on_close: Callable[[], Awaitable[None]]):
        super().__init__(expand=True, spacing=6)
        self.player_id = player_id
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

    def _build(self, games: list[GameLine]) -> ft.ListView:
        summary = summarize(games)
        avg = summary.averages
        self.subtitle.value += f" · {summary.played} partite" + (f" · {summary.dnp} DNP" if summary.dnp else "")
        averages = " · ".join(f"{avg[k]:.1f} {label}" for k, label in
                              (("pts", "punti"), ("reb", "rimbalzi"), ("ast", "assist"), ("min", "minuti"))
                              if k in avg)
        played = [g for g in games if not g.dnp and g.fpts is not None]
        header = [
            ft.Text("MEDIE A PARTITA (partite giocate)", size=11, color="grey", weight=ft.FontWeight.BOLD),
            ft.Row([ft.Text(f"{avg['fpts']:.1f} FP" if "fpts" in avg else "- FP", size=16, weight="bold",
                            color="amber"),
                    ft.Text(averages, size=13)], spacing=10, wrap=True),
            ft.Text(f"FP medio in casa {summary.home.text} · in trasferta {summary.away.text}", size=12,
                    color="grey"),
            ft.Text("FP PARTITA PER PARTITA", size=11, color="grey", weight=ft.FontWeight.BOLD),
        ]
        chart = [legend(), FptsChart(played)] if played else []
        toggle = ft.Checkbox(label="Tutte le colonne", value=False, on_change=self.handle_toggle)
        table = ft.Row([self._table(games)], scroll=ft.ScrollMode.AUTO)  # Scorre in orizzontale
        notes = ft.Text(
            "FP con i pesi di punteggio attuali: nelle giornate 1-7 può differire da quello usato allora. "
            "Con poche partite le differenze tra casa e trasferta possono essere dovute al caso.",
            size=11, color="grey")
        if not played:
            header.pop()  # Niente grafico: via anche il suo titolo
        return ft.ListView(header + chart + [toggle, table, notes], expand=True, spacing=8,
                           padding=ft.Padding.only(left=8, right=8, bottom=16))

    def _table(self, games: list[GameLine]) -> ft.Column:
        """Griglia con divisori di righe e colonne; una riga per partita sotto il titolo della giornata."""
        rows: list[ft.Control] = [self._row(
            [("DATA", DATE_WIDTH, None), ("AVV", OPP_WIDTH, None)],
            [(c, c.label) for c in COLUMNS], size=11, color="grey", header=True)]
        for group in group_by_gameweek(games):
            rows.append(ft.Container(ft.Text(group.title, size=13, weight="bold", color="amber"),
                                     padding=ft.Padding.only(left=CELL_PAD, top=10, bottom=2)))
            for g in group.games:
                rows.append(self._row(
                    [(short_date(g), DATE_WIDTH, "grey"), (g.opponent_text, OPP_WIDTH, None)],
                    [(c, g.text(c)) for c in COLUMNS], size=13, dnp=g.dnp))
        return ft.Column(rows, spacing=0)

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
        self.update()

    async def handle_retry(self, e) -> None:
        self._show_loading()
        self.update()
        await self.load()

    async def handle_close(self, e) -> None:
        await self.on_close()
