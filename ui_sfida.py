"""
Schermata della sfida, aperta toccando una sfida nel Calendario Lega (CalendarPanel in ui_court.py):
risultato sempre in alto, due pulsanti per scegliere la squadra e sotto il suo campo in sola lettura, con
formazione e punteggi di quella giornata (giornata in corso o passata). I dati arrivano da sfide.py.

Il campo (Court) lo costruisce una funzione passata da fuori (court_factory): ui_court importa questo modulo,
quindi qui non si importa ui_court (niente import circolari).
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import flet as ft

from fanta_obj import Team
from sfide import Matchup, MatchupLineupsStore

CourtFactory = Callable[[Team], ft.Control]


class MatchupView(ft.Column):
    """Le due squadre di una sfida: una alla volta (campo completo), il risultato sempre visibile."""

    def __init__(self, matchup: Matchup, store: MatchupLineupsStore, court_factory: CourtFactory,
                 on_close: Callable[[], Awaitable[None]]):
        super().__init__(expand=True, spacing=6, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.matchup = matchup
        self.store = store
        self.court_factory = court_factory
        self.on_close = on_close
        self.teams: tuple[Team | None, Team | None] = (None, None)
        self.courts: list[ft.Control | None] = [None, None]  # Campi già costruiti (alla prima apertura)
        self.selected = 0

        back = ft.Row([
            ft.IconButton(ft.Icons.ARROW_BACK, on_click=self.handle_close, tooltip="Torna al calendario"),
            ft.Text(f"Calendario · Giornata {matchup.gameweek}", size=14, color="grey"),
        ], spacing=0)
        scoreboard = ft.Container(
            content=ft.Row([
                ft.Text(matchup.home, expand=True, text_align=ft.TextAlign.RIGHT, size=14, weight="bold"),
                ft.Container(content=ft.Text(matchup.score_text, weight="bold", color="amber", size=16,
                                             no_wrap=True),
                             width=125, alignment=ft.alignment.Alignment.CENTER),
                ft.Text(matchup.away, expand=True, text_align=ft.TextAlign.LEFT, size=14, weight="bold"),
            ]),
            padding=10, bgcolor=ft.Colors.GREY_900, border_radius=8,
        )
        # Gestore async senza lambda (Flet riconosce come async solo le coroutine function): l'indice va in data
        self.switch_buttons = [
            ft.ElevatedButton(name, data=i, on_click=self.handle_switch, expand=True)
            for i, name in enumerate((matchup.home, matchup.away))
        ]
        self.body = ft.Container(expand=True, alignment=ft.alignment.Alignment.TOP_CENTER,
                                 content=ft.Column([ft.ProgressRing(), ft.Text("Caricamento formazioni...")],
                                                   horizontal_alignment=ft.CrossAxisAlignment.CENTER))
        # Intestazione staccata dai bordi dello schermo; il campo sotto è già centrato dal Court
        header = ft.Container(content=ft.Column([back, scoreboard, ft.Row(self.switch_buttons, spacing=8)], spacing=6),
                              padding=ft.Padding.symmetric(horizontal=8))
        self.controls = [header, self.body]
        self._paint_buttons()

    async def load(self) -> None:
        """Scarica (o legge dalla cache) le due formazioni e mostra quella di casa."""
        # In un thread: il loop di Flet resta libero e lo spinner gira
        teams = await asyncio.to_thread(self.store.get, self.matchup)
        if teams is None:
            self.body.content = ft.Column([
                ft.Text("Formazioni non disponibili: controlla la connessione e riprova", color="grey",
                        text_align=ft.TextAlign.CENTER),
                ft.TextButton("Riprova", icon=ft.Icons.REFRESH, on_click=self.handle_retry),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            self.update()
            return
        self.teams = teams
        self.show(self.selected)

    async def handle_retry(self, e) -> None:
        self.body.content = ft.Column([ft.ProgressRing()], horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.update()
        await self.load()

    async def handle_switch(self, e) -> None:
        if e.control.data != self.selected:
            self.show(e.control.data)

    async def handle_close(self, e) -> None:
        await self.on_close()

    def show(self, index: int) -> None:
        """Mostra il campo della squadra scelta, costruendolo alla prima apertura (poi resta in memoria)."""
        self.selected = index
        self._paint_buttons()
        team = self.teams[index]
        if team is None:
            self.body.content = ft.Text("Formazione non disponibile per questa giornata", color="grey")
        else:
            if self.courts[index] is None:
                self.courts[index] = self.court_factory(team)
            self.body.content = self.courts[index]
        self.update()

    def _paint_buttons(self) -> None:
        for i, button in enumerate(self.switch_buttons):
            button.bgcolor = "amber" if i == self.selected else ft.Colors.GREY_800
            button.color = "black" if i == self.selected else "white"
