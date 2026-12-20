"""
Schermata Giocatori (sotto-tab di Ricerca): tutti i giocatori NBA con le statistiche della stagione regolare,
ordinabili toccando l'intestazione, con filtri (nome, ruolo, solo free agent) e 50 righe per pagina.
Toccando il nome si apre un menu con le azioni sul giocatore (per ora "Offerta", che apre il Mercato col nome
già scritto). I dati e la logica sono in giocatori.py; qui solo l'interfaccia.
"""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Any, Awaitable, Callable

import flet as ft

import supabase_rest as rest
from ui_mercato import on_page
from giocatori import (COLUMNS, Column, PlayerFilter, PlayerLine, enrich, page, page_count, parse_players,
                       query, PAGE_SIZE)

ROLES = {"Tutti": None, "Guardie": "G", "Ali": "A", "Centri": "C"}
TEXT_KEYS = ("name", "pos", "team", "inj", "fteam")   # colonne di testo: a sinistra e ordine alfabetico
# Misure della griglia (in pixel logici): larghezze stimate dal numero di caratteri
CHAR_PX = 7.6          # larghezza media di un carattere a 13 px in grassetto
CELL_PAD = 7           # spazio a sinistra e a destra di ogni cella
SORT_ICON_PX = 16      # freccia dell'ordinamento nell'intestazione
ROW_HEIGHT, HEADING_HEIGHT = 36, 40
GRID_LINE = ft.Border.only(bottom=ft.BorderSide(1, "#333333"))
# (infortuni {id: OUT/DTD}, fanta-squadre {id: nome}, partite per squadra NBA nella prossima giornata o None)
Context = tuple[dict[int, str], dict[int, str], dict[str, int] | None]


class PlayersView(ft.Stack):
    """
    load_table: restituisce la risposta della RPC (giocatori.PlayersTableStore.load, in un thread).
    load_context: colonne calcolate dalla cache locale (vedi Context). next_gw: la "prossima giornata" di NEXT.
    on_offer: async (nome) -> None, apre il Mercato con il nome; None = azione non disponibile.
    on_box_scores: async (id, nome, sottotitolo) -> None, apre i Tabellini del giocatore; None = voce assente.
    """

    def __init__(self, load_table: Callable[[], dict[str, Any]], load_context: Callable[[], Context],
                 next_gw: int | None, on_offer: Callable[[str], Awaitable[None]] | None = None,
                 on_box_scores: Callable[[int, str, str], Awaitable[None]] | None = None):
        super().__init__(expand=True)
        self.load_table = load_table
        self.load_context = load_context
        self.next_gw = next_gw
        self.on_offer = on_offer
        self.on_box_scores = on_box_scores
        self.loaded = False
        self.lines: list[PlayerLine] = []
        self.rows: list[PlayerLine] = []   # filtrate e ordinate
        self.page_index = 0
        self.sort_key, self.descending = "fpts", True
        self.all_columns = False

        self.search = ft.TextField(hint_text="Cerca giocatore", prefix_icon=ft.Icons.SEARCH, dense=True,
                                   expand=True, bgcolor="#1a1a1a", on_change=self.on_filter)
        self.role = ft.Dropdown(value="Tutti", width=130, dense=True, filled=True, fill_color="#1a1a1a",
                                options=[ft.DropdownOption(key=k, text=k) for k in ROLES], on_select=self.on_filter)
        # Etichette corte: filtri e legenda stanno su una riga anche sul telefono (360 dp)
        self.free_only = ft.Checkbox(label="Free agent", tooltip="Solo i giocatori senza fanta-squadra",
                                     on_change=self.on_filter)
        self.columns_switch = ft.Switch(label="Tutte le colonne", scale=0.85, on_change=self.on_columns)
        self.info = ft.Text("", size=11, color="grey")
        self.page_text = ft.Text("", size=12)
        self.prev_button = ft.IconButton(ft.Icons.CHEVRON_LEFT, tooltip="Pagina precedente", data=-1,
                                         on_click=self.on_page_change)
        self.next_button = ft.IconButton(ft.Icons.CHEVRON_RIGHT, tooltip="Pagina successiva", data=1,
                                         on_click=self.on_page_change)
        # Niente scroll qui: scorre solo la lista delle righe, così l'intestazione resta ferma
        self.table_area = ft.Column(expand=True)
        self.widths: dict[str, float] = {}
        # Griglia (vedi _build_grid): colonne mostrate, righe riusate, frecce dell'ordinamento, lista che scorre
        self.grid_keys: list[str] | None = None
        self.pool: list[PlayerRow] = []
        self.arrows: dict[str, ft.Icon] = {}
        self.body: ft.ListView | None = None
        self.loading = ft.Container(
            content=ft.ProgressRing(color="amber"), alignment=ft.alignment.Alignment.CENTER,
            bgcolor=ft.Colors.with_opacity(0.55, ft.Colors.BLACK), left=0, top=0, right=0, bottom=0,
            visible=False, on_click=lambda e: None,
        )
        body = ft.Column(left=0, top=0, right=0, bottom=0, spacing=6, controls=[
            ft.Container(padding=ft.Padding.only(left=10, right=10, top=8), content=ft.Column(spacing=4, controls=[
                ft.Row([self.search, self.role]),
                ft.Row([self.free_only, self.columns_switch,
                        ft.IconButton(ft.Icons.HELP_OUTLINE, tooltip="Legenda delle colonne", icon_size=20,
                                      on_click=self.show_legend)],
                       spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                self.info,
            ])),
            self.table_area,
            ft.Row([self.prev_button, self.page_text, self.next_button], alignment=ft.MainAxisAlignment.CENTER),
        ])
        self.table_area.controls = [ft.Text("Caricamento giocatori...", color="grey")]
        self.controls = [body, self.loading]

    # --- Dati ---

    async def load(self, force: bool = False) -> None:
        """Alla prima apertura: tabella (cache o rete) e colonne calcolate, in un thread."""
        if self.loaded and not force:
            return
        await self._busy(True)
        try:
            response, context = await asyncio.to_thread(lambda: (self.load_table(), self.load_context()))
            self.lines = enrich(parse_players(response.get("data") or {}), *context)
            self.widths = column_widths(self.lines)
            self.loaded = True
            last = (response.get("data") or {}).get("last_date")
            when = f"Statistiche fino al {date.fromisoformat(last):%d/%m}" if last else "Nessuna partita ancora"
            gw = f" · NEXT = partite nella giornata {self.next_gw}" if self.next_gw and context[2] is not None else ""
            self.info.value = f"{when} · {len(self.lines)} giocatori{gw}"
            self._apply()
        except Exception as err:
            print(f"Tabella giocatori non caricata: {err}")
            message = "Serve la connessione: riprova" if rest.is_network_error(err) else (
                str(err) if isinstance(err, ValueError) else "Impossibile caricare i giocatori, riprova")
            self.table_area.controls = [ft.Text(message, color="red"),
                                        ft.TextButton("Riprova", icon=ft.Icons.REFRESH, on_click=self.retry)]
            self.grid_keys = None  # la griglia non c'è più: _render_table la ricostruisce
            self._update()
        finally:
            await self._busy(False)

    async def retry(self, e=None) -> None:
        await self.load(force=True)

    # --- Eventi ---

    async def on_filter(self, e=None) -> None:
        self.page_index = 0
        self._apply()
        await self._scroll_top()

    def on_columns(self, e) -> None:
        self.all_columns = bool(self.columns_switch.value)
        self._apply()

    async def on_sort(self, e) -> None:
        key = e.control.data
        # Prima pressione: numeri dal più alto, testi in ordine alfabetico; la seconda inverte
        if key == self.sort_key:
            self.descending = not self.descending
        else:
            self.sort_key, self.descending = key, key not in TEXT_KEYS
        self.page_index = 0
        self._apply()
        await self._scroll_top()

    async def on_page_change(self, e) -> None:
        self.page_index += e.control.data
        self._render_table()
        await self._scroll_top()

    def show_legend(self, e) -> None:
        rows = [ft.Text(f"{c.label}: {c.tooltip}", size=12) for c in COLUMNS]
        self.page.show_dialog(ft.AlertDialog(
            title=ft.Text("Colonne"),
            content=ft.Column(rows + [ft.Text("Medie sulla stagione regolare, solo partite giocate. "
                                              "Tocca un'intestazione per ordinare, il nome per le azioni.",
                                              size=12, color="grey")], tight=True, scroll=ft.ScrollMode.AUTO),
            actions=[ft.TextButton("Chiudi", on_click=lambda _: self.page.pop_dialog())],
        ))

    async def offer(self, e) -> None:
        if self.on_offer:
            await self.on_offer(e.control.data)

    async def box_scores(self, e) -> None:
        line: PlayerLine = e.control.data
        if self.on_box_scores and line is not None:
            await self.on_box_scores(line.id, line.name, f"{line.team} · {line.pos}")

    # --- Interfaccia ---

    def _visible_columns(self) -> list[Column]:
        return [c for c in COLUMNS if self.all_columns or c.essential]

    def _apply(self) -> None:
        flt = PlayerFilter(text=self.search.value or "", role=ROLES.get(self.role.value or "Tutti"),
                           free_only=bool(self.free_only.value))
        self.rows = query(self.lines, flt, self.sort_key, self.descending)
        self._render_table()

    def _heading(self, c: Column) -> ft.Container:
        """Intestazione cliccabile per ordinare; la freccia (in self.arrows) si accende sulla colonna ordinata."""
        label = ft.Text(c.label, size=12, weight=ft.FontWeight.BOLD, max_lines=1)
        arrow = self.arrows[c.key] = ft.Icon(ft.Icons.ARROW_DOWNWARD, size=14, visible=False)
        numeric = c.key not in TEXT_KEYS
        return cell_box(c, self.widths, ft.Row([arrow, label] if numeric else [label, arrow], spacing=2, tight=True),
                        HEADING_HEIGHT, data=c.key, on_click=self.on_sort, tooltip=c.tooltip)

    def _build_grid(self, columns: list[Column]) -> None:
        """
        Griglia fatta a mano (DataTable di Flet non sa tenere ferma l'intestazione): l'intestazione sta fuori
        dalla lista che scorre in verticale, tutto insieme scorre in orizzontale. Le PAGE_SIZE righe si creano
        qui una volta sola (di nuovo solo se cambiano le colonne): pagine, filtri e ordinamento ne cambiano
        i valori, così ogni tocco spedisce al browser pochi KB invece di migliaia di controlli nuovi.
        """
        self.grid_keys = [c.key for c in columns]
        self.arrows = {}
        header = ft.Container(ft.Row([self._heading(c) for c in columns], spacing=0), border=GRID_LINE,
                              padding=ft.Padding.symmetric(horizontal=1))
        self.pool = [PlayerRow(columns, self.widths, self.offer, self.on_offer is not None,
                               self.box_scores if self.on_box_scores else None)
                     for _ in range(PAGE_SIZE)]
        self.body = ft.ListView(expand=True, controls=[row.control for row in self.pool])
        width = sum(self.widths.get(c.key, 60) for c in columns) + 2
        self.table_area.controls = [ft.Row(
            [ft.Column([header, self.body], width=width, spacing=0)],
            scroll=ft.ScrollMode.AUTO, expand=True, vertical_alignment=ft.CrossAxisAlignment.STRETCH)]

    def _render_table(self) -> None:
        columns = self._visible_columns()
        if self.grid_keys != [c.key for c in columns]:
            self._build_grid(columns)
        pages = page_count(len(self.rows))
        self.page_index = min(max(self.page_index, 0), pages - 1)
        visible = page(self.rows, self.page_index)

        for i, row in enumerate(self.pool):
            row.show(visible[i] if i < len(visible) else None)
        for key, arrow in self.arrows.items():
            arrow.visible = key == self.sort_key
            arrow.icon = ft.Icons.ARROW_DOWNWARD if self.descending else ft.Icons.ARROW_UPWARD

        start = self.page_index * PAGE_SIZE
        self.page_text.value = (f"{start + 1}–{start + len(visible)} di {len(self.rows)}"
                                if self.rows else "Nessun giocatore")
        self.prev_button.disabled = self.page_index == 0
        self.next_button.disabled = self.page_index >= pages - 1
        self._update()

    async def _scroll_top(self) -> None:
        """Righe riusate: la lista non riparte da sola dall'alto quando cambiano pagina, filtri o ordine."""
        if self.body is not None and on_page(self.body):
            await self.body.scroll_to(offset=0, duration=0)

    async def _busy(self, on: bool) -> None:
        self.loading.visible = on
        if on_page(self):
            self.loading.update()
            if on:
                await asyncio.sleep(0.05)

    def _update(self) -> None:
        if on_page(self):
            self.update()


INJURY_COLORS = {"OUT": "red_400", "DTD": "amber"}


def cell_box(c: Column, widths: dict[str, float], content: ft.Control, height: int, **kwargs) -> ft.Container:
    """Cella a larghezza fissa: la stessa per intestazione e righe, così le colonne restano allineate."""
    return ft.Container(content=content, width=widths.get(c.key, 60), height=height,
                        padding=ft.Padding.symmetric(horizontal=CELL_PAD),
                        alignment=(ft.alignment.Alignment.CENTER_LEFT if c.key in TEXT_KEYS
                                   else ft.alignment.Alignment.CENTER_RIGHT), **kwargs)


class PlayerRow:
    """
    Una riga riusabile della tabella (pool di oggetti): i controlli si creano una volta, show() ne cambia solo
    i valori. In Flet sostituire controlli costa molto più che cambiarne una proprietà, soprattutto sul web.
    """

    def __init__(self, columns: list[Column], widths: dict[str, float],
                 on_offer: Callable[[Any], Awaitable[None]], can_offer: bool,
                 on_box_scores: Callable[[Any], Awaitable[None]] | None = None):
        self.columns = columns
        self.can_offer = can_offer
        self.texts: dict[str, ft.Text] = {}
        self.name: ft.Text | None = None
        cells = []
        for c in columns:
            if c.key == "name":
                # Nome con menu delle azioni: un tocco apre il menu, non cambia schermata
                self.name = ft.Text("", size=13, weight=ft.FontWeight.BOLD, max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS)
                self.offer_text = ft.Text("Offerta")
                self.offer_item = ft.PopupMenuItem(content=self.offer_text, icon=ft.Icons.SWAP_HORIZ,
                                                   on_click=on_offer)
                # Tabellini: statistiche di ogni partita (ui_tabellini), il giocatore della riga va in data
                self.box_item = ft.PopupMenuItem(content=ft.Text("Tabellini"), icon=ft.Icons.QUERY_STATS,
                                                 on_click=on_box_scores)
                items = ([self.box_item] if on_box_scores else []) + [self.offer_item]
                content = ft.PopupMenuButton(content=self.name, items=items, tooltip="Azioni", padding=0)
            else:
                content = self.texts[c.key] = ft.Text("", size=13, max_lines=1)
            cells.append(cell_box(c, widths, content, ROW_HEIGHT))
        self.control = ft.Container(ft.Row(cells, spacing=0), border=GRID_LINE,
                                    padding=ft.Padding.symmetric(horizontal=1), visible=False)

    def show(self, line: PlayerLine | None) -> None:
        """Mostra il giocatore nella riga; None nasconde la riga (ultima pagina più corta)."""
        self.control.visible = line is not None
        if line is None:
            return
        if self.name is not None:
            self.name.value = line.name
            self.name.color = "white" if line.free_agent else "amber"
            self.offer_text.value = "Offerta" if line.free_agent else f"Offerta (è di {line.fteam})"
            self.offer_item.data = line.name
            self.box_item.data = line
            self.offer_item.disabled = not line.free_agent or not self.can_offer
        for c in self.columns:
            text = self.texts.get(c.key)
            if text is not None:
                text.value = line.text(c)
                if c.key == "inj":
                    text.color = INJURY_COLORS.get(line.inj)


def column_widths(lines: list[PlayerLine]) -> dict[str, float]:
    """
    Larghezza di ogni colonna dal testo più lungo tra tutti i giocatori (non solo la pagina visibile):
    così le colonne non cambiano larghezza quando si filtra o si cambia pagina.
    """
    widths = {}
    for c in COLUMNS:
        longest = max((len(line.text(c)) for line in lines), default=0)
        widths[c.key] = round(max(longest * CHAR_PX, len(c.label) * CHAR_PX + SORT_ICON_PX) + 2 * CELL_PAD)
    return widths
