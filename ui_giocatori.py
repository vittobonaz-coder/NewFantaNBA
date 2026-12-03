"""
Schermata Giocatori (sotto-tab di Campionato): tutti i giocatori NBA con le statistiche della stagione regolare,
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
# (infortuni {id: OUT/DTD}, fanta-squadre {id: nome}, partite per squadra NBA nella prossima giornata o None)
Context = tuple[dict[int, str], dict[int, str], dict[str, int] | None]


class PlayersView(ft.Stack):
    """
    load_table: restituisce la risposta della RPC (giocatori.PlayersTableStore.load, in un thread).
    load_context: colonne calcolate dalla cache locale (vedi Context). next_gw: la "prossima giornata" di NEXT.
    on_offer: async (nome) -> None, apre il Mercato con il nome; None = azione non disponibile.
    """

    def __init__(self, load_table: Callable[[], dict[str, Any]], load_context: Callable[[], Context],
                 next_gw: int | None, on_offer: Callable[[str], Awaitable[None]] | None = None):
        super().__init__(expand=True)
        self.load_table = load_table
        self.load_context = load_context
        self.next_gw = next_gw
        self.on_offer = on_offer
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
        self.table_area = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO)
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
            self._update()
        finally:
            await self._busy(False)

    async def retry(self, e=None) -> None:
        await self.load(force=True)

    # --- Eventi ---

    def on_filter(self, e=None) -> None:
        self.page_index = 0
        self._apply()

    def on_columns(self, e) -> None:
        self.all_columns = bool(self.columns_switch.value)
        self._apply()

    def on_sort(self, e: ft.DataColumnSortEvent) -> None:
        key = self._visible_columns()[e.column_index].key
        # Prima pressione: numeri dal più alto, testi in ordine alfabetico; la seconda inverte
        if key == self.sort_key:
            self.descending = not self.descending
        else:
            self.sort_key, self.descending = key, key not in ("name", "pos", "team", "inj", "fteam")
        self.page_index = 0
        self._apply()

    def on_page_change(self, e) -> None:
        self.page_index += e.control.data
        self._render_table()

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

    # --- Interfaccia ---

    def _visible_columns(self) -> list[Column]:
        return [c for c in COLUMNS if self.all_columns or c.essential]

    def _apply(self) -> None:
        flt = PlayerFilter(text=self.search.value or "", role=ROLES.get(self.role.value or "Tutti"),
                           free_only=bool(self.free_only.value))
        self.rows = query(self.lines, flt, self.sort_key, self.descending)
        self._render_table()

    def _name_cell(self, line: PlayerLine) -> ft.DataCell:
        """Nome con menu delle azioni: un tocco apre il menu, non cambia schermata."""
        offer = ft.PopupMenuItem(content=ft.Text("Offerta" if line.free_agent else f"Offerta (è di {line.fteam})"),
                                 icon=ft.Icons.SWAP_HORIZ, data=line.name, on_click=self.offer,
                                 disabled=not line.free_agent or self.on_offer is None)
        return ft.DataCell(ft.PopupMenuButton(
            content=ft.Text(line.name, size=13, weight=ft.FontWeight.BOLD,
                            color="white" if line.free_agent else "amber"),
            items=[offer], tooltip="Azioni", padding=0))

    def _render_table(self) -> None:
        columns = self._visible_columns()
        sort_index = next((i for i, c in enumerate(columns) if c.key == self.sort_key), None)
        pages = page_count(len(self.rows))
        self.page_index = min(max(self.page_index, 0), pages - 1)
        visible = page(self.rows, self.page_index)

        def cell(line: PlayerLine, c: Column) -> ft.DataCell:
            if c.key == "name":
                return self._name_cell(line)
            color = {"OUT": "red_400", "DTD": "amber"}.get(line.inj) if c.key == "inj" else None
            return ft.DataCell(ft.Text(line.text(c), size=13, color=color))

        table = ft.DataTable(
            sort_column_index=sort_index, sort_ascending=not self.descending,
            column_spacing=14, horizontal_margin=8, heading_row_height=40, data_row_min_height=36,
            data_row_max_height=40, heading_text_style=ft.TextStyle(size=12, weight=ft.FontWeight.BOLD),
            columns=[ft.DataColumn(ft.Text(c.label), numeric=c.decimals is not None or c.key == "range",
                                   tooltip=c.tooltip, on_sort=self.on_sort) for c in columns],
            rows=[ft.DataRow(cells=[cell(line, c) for c in columns]) for line in visible],
        )
        start = self.page_index * PAGE_SIZE
        self.page_text.value = (f"{start + 1}–{start + len(visible)} di {len(self.rows)}"
                                if self.rows else "Nessun giocatore")
        self.prev_button.disabled = self.page_index == 0
        self.next_button.disabled = self.page_index >= pages - 1
        # Scorrimento orizzontale per le colonne, verticale per le righe
        self.table_area.controls = [ft.Row([table], scroll=ft.ScrollMode.AUTO)]
        self._update()

    async def _busy(self, on: bool) -> None:
        self.loading.visible = on
        if on_page(self):
            self.loading.update()
            if on:
                await asyncio.sleep(0.05)

    def _update(self) -> None:
        if on_page(self):
            self.update()
