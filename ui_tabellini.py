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

from tabellini import (COLUMNS, MOVING_WINDOW, GameLine, PlayerGamesStore, chart_points, chart_top,
                       group_by_gameweek, moving_average, summarize)

# Qui e non da ui_court: ui_court importa questo modulo (niente import circolari)
WEEKDAYS_IT = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]
DATE_WIDTH, OPP_WIDTH = 66, 54
CHART_HEIGHT = 140
AXIS_WIDTH = 26  # Spazio a sinistra per i valori dell'asse y
DOT_COLOR, AVERAGE_COLOR = ft.Colors.GREY_400, ft.Colors.ORANGE


class FptsChart(ft.Container):
    """FP di ogni partita giocata (punti) e media mobile (linea), disegnati su un canvas del pacchetto Flet."""

    def __init__(self, values: list[float]):
        super().__init__(height=CHART_HEIGHT)
        self.values = values
        self.average = moving_average(values)
        self.y_max = chart_top(values)  # Non "top": è una proprietà di posizione dei controlli Flet
        self.canvas = cv.Canvas(expand=True, on_resize=self.handle_resize)
        self.content = self.canvas

    async def handle_resize(self, e: cv.CanvasResizeEvent) -> None:
        """Il canvas conosce la sua larghezza solo dopo essere comparso: si disegna qui (e a ogni resize)."""
        self.draw(e.width, e.height)
        self.canvas.update()

    def draw(self, width: float, height: float) -> None:
        pad = 8  # Margine sopra e sotto: punti e valori dell'asse non vengono tagliati
        plot_w, plot_h = max(width - AXIS_WIDTH - 8, 1), max(height - 2 * pad, 1)
        shift = lambda pts: [(x + AXIS_WIDTH + 4, y + pad) for x, y in pts]  # noqa: E731
        grid = ft.Paint(color=ft.Colors.GREY_800, stroke_width=1)
        shapes: list[cv.Shape] = []
        for fraction in (0, 0.5, 1):  # Linee orizzontali a 0, metà e massimo, con il valore a sinistra
            y = pad + plot_h * (1 - fraction)
            shapes.append(cv.Line(AXIS_WIDTH, y, width, y, paint=grid))
            shapes.append(cv.Text(0, y - 7, f"{self.y_max * fraction:.0f}",
                                  style=ft.TextStyle(size=10, color=ft.Colors.GREY_500)))
        dots = shift(chart_points(self.values, plot_w, plot_h, self.y_max))
        line = shift(chart_points(self.average, plot_w, plot_h, self.y_max))
        shapes += [cv.Circle(x, y, 3, paint=ft.Paint(color=DOT_COLOR)) for x, y in dots]
        if len(line) > 1:
            shapes.append(cv.Points([ft.Offset(x, y) for x, y in line], point_mode=cv.PointMode.POLYGON,
                                    paint=ft.Paint(color=AVERAGE_COLOR, stroke_width=2.5,
                                                   style=ft.PaintingStyle.STROKE, stroke_cap=ft.StrokeCap.ROUND)))
        self.canvas.shapes = shapes


def legend() -> ft.Row:
    return ft.Row([
        ft.Container(width=8, height=8, border_radius=4, bgcolor=DOT_COLOR),
        ft.Text("FP partita", size=11, color="grey"),
        ft.Container(width=16, height=3, bgcolor=AVERAGE_COLOR),
        ft.Text(f"media ultime {MOVING_WINDOW}", size=11, color="grey"),
    ], spacing=6)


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
                              (("pts", "pt"), ("reb", "rb"), ("ast", "as"), ("min", "min")) if k in avg)
        fpts = [g.fpts for g in games if not g.dnp and g.fpts is not None]
        header = [
            ft.Row([ft.Text(f"{avg['fpts']:.1f} FP" if "fpts" in avg else "- FP", size=16, weight="bold",
                            color="amber"),
                    ft.Text(averages, size=13)], spacing=10, wrap=True),
            ft.Text(f"Casa {summary.home.text} · Trasferta {summary.away.text}", size=12, color="grey"),
        ]
        chart = [FptsChart(fpts), legend()] if fpts else []
        toggle = ft.Checkbox(label="Tutte le colonne", value=False, on_change=self.handle_toggle)
        table = ft.Row([self._table(games)], scroll=ft.ScrollMode.AUTO)  # Scorre in orizzontale
        notes = ft.Text(
            "FP con i pesi di punteggio attuali: nelle giornate 1-7 può differire da quello usato allora. "
            "Con poche partite le differenze tra casa e trasferta possono essere dovute al caso.",
            size=11, color="grey")
        return ft.ListView(header + chart + [toggle, table, notes], expand=True, spacing=8,
                           padding=ft.Padding.only(left=8, right=8, bottom=16))

    def _table(self, games: list[GameLine]) -> ft.Column:
        rows: list[ft.Control] = [self._row(
            [ft.Text("DATA", width=DATE_WIDTH), ft.Text("AVV", width=OPP_WIDTH)],
            [(c, ft.Text(c.label, width=c.width, text_align=ft.TextAlign.RIGHT)) for c in COLUMNS],
            size=11, color="grey")]
        for group in group_by_gameweek(games):
            rows.append(ft.Container(ft.Text(group.title, size=13, weight="bold", color="amber"),
                                     padding=ft.Padding.only(top=8, bottom=2)))
            for g in group.games:
                rows.append(self._row(
                    [ft.Text(f"{WEEKDAYS_IT[g.day.weekday()][:3]} {g.day:%d/%m}", width=DATE_WIDTH, color="grey"),
                     ft.Text(g.opponent_text, width=OPP_WIDTH, weight="bold")],
                    [(c, ft.Text(g.text(c), width=c.width, text_align=ft.TextAlign.RIGHT,
                                 weight="bold" if c.key == "fpts" else None,
                                 color=("grey" if g.dnp else "amber" if c.key == "fpts" else None)))
                     for c in COLUMNS],
                    size=13))
        return ft.Column(rows, spacing=4)

    def _row(self, fixed: list[ft.Text], cells: list[tuple], size: int, color: str | None = None) -> ft.Row:
        for text in fixed:
            text.size, text.no_wrap = size, True
            text.color = text.color or color
        controls: list[ft.Control] = list(fixed)
        for column, text in cells:
            text.size, text.no_wrap = size, True
            text.color = text.color or color
            if not column.base:
                text.visible = False
                self.extra_cells.append(text)
            controls.append(text)
        return ft.Row(controls, spacing=6)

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
