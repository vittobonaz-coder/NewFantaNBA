"""
Schermata della sfida, aperta toccando una sfida nel Calendario Lega (CalendarPanel in ui_court.py).
Dall'alto:
- freccia per tornare al calendario e tab delle giornate apribili (in corso e passate, scorrevoli);
- tab delle sfide della giornata (etichetta: le due squadre una sopra l'altra);
- risultato, in cui si tocca una squadra per vederne il campo (quella scelta è evidenziata in ambra);
- campo in sola lettura della squadra scelta, con formazione e punteggi di quella giornata.
Cambiando giornata si segue la squadra che si stava guardando (sfide.LeagueRounds.follow).
I dati arrivano da sfide.py.

Il campo (Court) lo costruisce una funzione passata da fuori (court_factory): ui_court importa questo modulo,
quindi qui non si importa ui_court (niente import circolari).
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import flet as ft

from fanta_obj import Team
from sfide import LeagueRounds, Matchup, MatchupLineupsStore

CourtFactory = Callable[[Team, int], ft.Control]  # (squadra, giornata) -> campo


class MatchupView(ft.Column):
    """Le sfide delle giornate giocate, una squadra alla volta (campo completo), risultato sempre visibile."""

    def __init__(self, rounds: LeagueRounds, matchup: Matchup, store: MatchupLineupsStore,
                 court_factory: CourtFactory, on_close: Callable[[], Awaitable[None]], arrows: bool = False):
        super().__init__(expand=True, spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.rounds = rounds
        self.store = store
        self.court_factory = court_factory
        self.on_close = on_close
        self.gameweek = matchup.gameweek
        self.matchups = rounds.matchups(self.gameweek) or [matchup]
        self.index = next((i for i, m in enumerate(self.matchups) if m == matchup), 0)
        self.side = 0  # 0 = casa, 1 = trasferta
        self.teams: tuple[Team | None, Team | None] = (None, None)
        self.courts: dict[tuple[int, str], ft.Control] = {}  # Campi già costruiti, per (giornata, squadra)
        self._request = 0  # Ultimo caricamento chiesto: una risposta arrivata dopo un altro tocco si scarta

        gameweeks = rounds.gameweeks or [self.gameweek]
        self.gameweek_list = gameweeks
        self.gameweek_tabs = ft.Tabs(
            length=len(gameweeks), on_change=self.handle_gameweek_change,
            selected_index=gameweeks.index(self.gameweek) if self.gameweek in gameweeks else 0,
            content=self._gameweek_row(gameweeks, arrows))
        self.matchup_slot = ft.Container()
        self.scoreboard = ft.Container(padding=6, bgcolor=ft.Colors.GREY_900, border_radius=8)
        self.body = ft.Container(expand=True, alignment=ft.alignment.Alignment.TOP_CENTER)
        # Intestazione staccata dai bordi dello schermo; il campo sotto è già centrato dal Court
        header = ft.Container(content=ft.Column([self.gameweek_tabs, self.matchup_slot, self.scoreboard], spacing=4),
                              padding=ft.Padding.symmetric(horizontal=8))
        self.controls = [header, self.body]
        self._build_matchup_tabs()
        self._build_scoreboard()

    # --- Costruzione dell'intestazione ---

    def _gameweek_row(self, gameweeks: list[int], arrows: bool) -> ft.Row:
        """Freccia per il calendario + barra scorrevole delle giornate (come nel Calendario Lega)."""
        tab_bar = ft.TabBar(
            scrollable=True, expand=True,
            label_text_style=ft.TextStyle(size=18), unselected_label_text_style=ft.TextStyle(size=15),
            label_color=ft.Colors.ORANGE, unselected_label_color=ft.Colors.GREY,
            indicator_color=ft.Colors.ORANGE,
            tabs=[ft.Tab(label=str(gw)) for gw in gameweeks])
        controls: list[ft.Control] = [
            ft.IconButton(ft.Icons.ARROW_BACK, on_click=self.handle_close, tooltip="Torna al calendario")]
        if arrows:
            # Col mouse una barra scorrevole non si trascina: frecce per la giornata precedente / successiva
            controls += [ft.IconButton(ft.Icons.CHEVRON_LEFT, data=-1, on_click=self.handle_arrow, tooltip="Precedente"),
                         tab_bar,
                         ft.IconButton(ft.Icons.CHEVRON_RIGHT, data=1, on_click=self.handle_arrow, tooltip="Successiva")]
        else:
            controls.append(tab_bar)
        return ft.Row(controls, spacing=0)

    def _build_matchup_tabs(self) -> None:
        """Una tab per sfida, rifatta a ogni cambio di giornata (cambiano le squadre)."""
        self.matchup_slot.content = ft.Tabs(
            length=len(self.matchups), selected_index=self.index, on_change=self.handle_matchup_change,
            content=ft.TabBar(
                # Ogni tab larga quanto i suoi nomi (su una riga): se non ci stanno tutte si scorrono di lato;
                # divise in parti uguali, un nome lungo ("The Charlatans") andava a capo e si tagliava
                scrollable=True, tab_alignment=ft.TabAlignment.CENTER,
                label_padding=ft.Padding.symmetric(horizontal=10),
                label_text_style=ft.TextStyle(size=12, weight=ft.FontWeight.BOLD),
                unselected_label_text_style=ft.TextStyle(size=11),
                label_color=ft.Colors.AMBER, unselected_label_color=ft.Colors.GREY,
                indicator_color=ft.Colors.AMBER,
                tabs=[ft.Tab(label=self._matchup_label(m), height=56) for m in self.matchups]))

    @staticmethod
    def _matchup_label(matchup: Matchup) -> ft.Column:
        """Casa, "vs" piccolo e grigio, trasferta: i nomi prendono colore e dimensione dalla TabBar."""
        return ft.Column([
            ft.Text(matchup.home, text_align=ft.TextAlign.CENTER, no_wrap=True),
            ft.Text("vs", size=9, color=ft.Colors.GREY_600, weight=ft.FontWeight.NORMAL),
            ft.Text(matchup.away, text_align=ft.TextAlign.CENTER, no_wrap=True),
        ], spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    def _build_scoreboard(self) -> None:
        """Risultato della sfida; si tocca una squadra per vederne il campo."""
        matchup = self.matchup

        def team_button(name: str, side: int, align: ft.TextAlign) -> ft.Container:
            selected = side == self.side
            return ft.Container(
                content=ft.Text(name, text_align=align, size=14, weight="bold",
                                color="black" if selected else "white"),
                bgcolor="amber" if selected else ft.Colors.GREY_800, border_radius=6,
                padding=ft.Padding.symmetric(horizontal=8, vertical=8), expand=True,
                # Gestore async senza lambda (Flet riconosce come async solo le coroutine function): lato in data
                data=side, ink=True, on_click=self.handle_side_click)

        self.scoreboard.content = ft.Row([
            team_button(matchup.home, 0, ft.TextAlign.RIGHT),
            # Larghezza del testo, non fissa: col carattere ingrandito di Android 115 px non bastavano
            ft.Container(content=ft.Text(matchup.score_text, weight="bold", color="amber", size=13, no_wrap=True),
                         padding=ft.Padding.symmetric(horizontal=2), alignment=ft.alignment.Alignment.CENTER),
            team_button(matchup.away, 1, ft.TextAlign.LEFT),
        ], spacing=4)

    @property
    def matchup(self) -> Matchup:
        return self.matchups[self.index]

    # --- Caricamento e campo ---

    async def load(self) -> None:
        """Scarica (o legge dalla cache) le due formazioni della sfida scelta e mostra la squadra scelta."""
        self._request += 1
        request, matchup = self._request, self.matchup
        self.teams = (None, None)
        self.body.content = ft.Column([ft.ProgressRing(), ft.Text("Caricamento formazioni...")],
                                      horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        self.update()
        # In un thread: il loop di Flet resta libero e lo spinner gira
        teams = await asyncio.to_thread(self.store.get, matchup)
        if request != self._request:
            return  # Nel frattempo si è scelta un'altra sfida o giornata
        if teams is None:
            self.body.content = ft.Column([
                ft.Text("Formazioni non disponibili: controlla la connessione e riprova", color="grey",
                        text_align=ft.TextAlign.CENTER),
                ft.TextButton("Riprova", icon=ft.Icons.REFRESH, on_click=self.handle_retry),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            self.update()
            return
        self.teams = teams
        self.show(self.side)

    def show(self, side: int) -> None:
        """Mostra il campo della squadra scelta, costruendolo alla prima apertura (poi resta in memoria)."""
        self.side = side
        self._build_scoreboard()
        team = self.teams[side]
        if team is None:
            self.body.content = ft.Text("Formazione non disponibile per questa giornata", color="grey")
        else:
            key = (self.gameweek, team.name)
            if key not in self.courts:
                self.courts[key] = self.court_factory(team, self.gameweek)
            self.body.content = self.courts[key]
        self.update()

    async def go_to_gameweek(self, gameweek: int) -> None:
        """Cambia giornata seguendo la squadra che si stava guardando."""
        if gameweek == self.gameweek:
            return
        followed = self.matchup.away if self.side else self.matchup.home
        self.gameweek = gameweek
        self.matchups = self.rounds.matchups(gameweek)
        if not self.matchups:
            return
        self.index, self.side = self.rounds.follow(gameweek, followed)
        self._build_matchup_tabs()
        self._build_scoreboard()
        await self.load()

    # --- Gestori degli eventi ---

    async def handle_gameweek_change(self, e) -> None:
        await self.go_to_gameweek(self.gameweek_list[int(e.data)])  # e.data = indice della tab

    async def handle_arrow(self, e) -> None:
        """Frecce (PC): giornata precedente o successiva."""
        new = self.gameweek_tabs.selected_index + e.control.data
        if not 0 <= new < len(self.gameweek_list):
            return
        self.gameweek_tabs.selected_index = new
        self.gameweek_tabs.update()
        await self.go_to_gameweek(self.gameweek_list[new])

    async def handle_matchup_change(self, e) -> None:
        index = int(e.data)
        if index == self.index:
            return
        self.index, self.side = index, 0
        self._build_scoreboard()
        await self.load()

    async def handle_side_click(self, e) -> None:
        if e.control.data != self.side and self.teams != (None, None):
            self.show(e.control.data)

    async def handle_retry(self, e) -> None:
        await self.load()

    async def handle_close(self, e) -> None:
        await self.on_close()
