"""
Correzioni di prestazioni per Flet 0.82 (Fase 4, docs/fase4_piano.md). Si applicano solo a Flet 0.82.x:
con un aggiornamento di Flet (previsto a fine migrazione) non fanno nulla e questo file si toglie.

1. Patch lente. In flet/controls/object_patch.py (0.82) _compare_lists e _compare_dataclasses chiamano
   logger.debug(f"... {src} {dst}"): la f-string si calcola sempre, anche col debug spento, e fa il repr
   di tutto il sottoalbero dei controlli a ogni lista e a ogni controllo visitato. Un update() del campo
   costava ~450 ms sul PC (~3 s sul telefono) anche senza modifiche. Qui il repr dei controlli diventa
   brevissimo ("<Container>"): Flet non lo usa per altro che per i log. Corretto a monte da Flet 0.83.0.
2. Aggiornamento automatico. Dopo ogni evento Flet chiama da sé update() sulla pagina intera
   (Session.after_event). I nostri gestori aggiornano già i controlli che cambiano: lo si spegne per tutta
   l'app (la stessa cosa che fa ft.context.disable_auto_update(), ma valida per tutte le sessioni).
3. Controlli sostituiti, costo quadratico. Session.patch_control, per ogni controllo rimosso, scorre tutti
   quelli aggiunti (e viceversa) con any(...): sostituire 3000 controlli costa 9 milioni di confronti
   (~2,5 s sul PC per una pagina della tabella Giocatori con tutte le colonne). Qui la stessa funzione
   cerca gli id in un set: risultato identico, costo lineare.
"""
from typing import Any, Optional

import flet as ft
from flet.controls.base_control import BaseControl
from flet.controls.context import UpdateBehavior
from flet.messaging.protocol import ClientAction, ClientMessage, PatchControlBody
from flet.messaging.session import Session

VERSIONI = ("0.82.",)


def _repr_breve(self) -> str:
    return f"<{type(self).__name__}>"


def _repr_brevi() -> int:
    """repr brevi su tutte le classi di controlli che ne definiscono uno proprio. Restituisce quante."""
    count, stack, seen = 0, [BaseControl], set()
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        if "__repr__" in cls.__dict__ and cls.__dict__["__repr__"] is not _repr_breve:
            cls.__repr__ = _repr_breve
            count += 1
        stack.extend(cls.__subclasses__())
    return count


def _patch_control(self: Session, control: BaseControl, prev_control: Optional[BaseControl] = None,
                   parent: Any = None, path: Optional[list[Any]] = None, frozen: bool = False) -> None:
    """Session.patch_control di Flet 0.82 senza i log e con gli id in un set (vedi punto 3)."""
    patch, added_controls, removed_controls = self._Session__get_update_control_patch(
        control=control, prev_control=prev_control or control, parent=parent, path=path, frozen=frozen)
    index = self._Session__index
    added_ids = {c._i for c in added_controls}
    removed_ids = {c._i for c in removed_controls}

    for removed_control in removed_controls:
        if removed_control._i not in added_ids:
            removed_control.will_unmount()
        index.pop(removed_control._i, None)

    if len(patch) > 1:
        self._Session__send_message(ClientMessage(
            ClientAction.PATCH_CONTROL, PatchControlBody(parent._i if parent else control._i, patch)))

    for added_control in added_controls:
        index[added_control._i] = added_control
        if added_control._i not in removed_ids:
            added_control.did_mount()


def applica() -> bool:
    """Applica le correzioni (idempotente). False se la versione di Flet non è quella prevista."""
    if not ft.__version__.startswith(VERSIONI):
        return False
    _repr_brevi()
    Session.patch_control = _patch_control
    # Valore predefinito del contesto di ogni evento: reset_auto_update lo copia nel contesto dell'evento
    UpdateBehavior._auto_update_enabled = False
    return True
