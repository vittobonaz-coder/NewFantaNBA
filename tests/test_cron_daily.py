"""Test di cron_test_script.daily_due: quale dei tre lanci mattutini del daily lavora (ora solare e legale)."""
from datetime import datetime, timezone

import pytest

from cron_test_script import daily_due

UTC = timezone.utc


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def no_pending() -> list[str]:
    return []


def never_called() -> list[str]:
    raise AssertionError("lo stato delle partite non andava letto")


@pytest.mark.parametrize("now", [utc(2026, 12, 6, 6, 0), utc(2026, 12, 6, 6, 59)])
def test_ora_solare_lancio_delle_7_saltato(now):
    due, reason = daily_due(now, None, never_called)
    assert not due and "primo daily" in reason


def test_primo_lancio_dalle_8_lavora_sempre():
    # Ora solare: 07 UTC = 8 italiane. L'ultimo daily è di ieri.
    yesterday = {"finished_at": utc(2026, 12, 5, 7, 1), "ok": True}
    assert daily_due(utc(2026, 12, 6, 7, 0), yesterday, never_called)[0]
    assert daily_due(utc(2026, 12, 6, 7, 0), None, never_called)[0]


def test_ora_legale_primo_lancio_alle_06_utc():
    # 30 marzo 2027: ora legale, 06 UTC = 8 italiane (con l'ora solare sarebbero le 7 e si salterebbe)
    yesterday = {"finished_at": utc(2027, 3, 29, 6, 1), "ok": True}
    assert daily_due(utc(2027, 3, 30, 6, 0), yesterday, never_called)[0]


def test_secondo_lancio_saltato_se_tutto_concluso():
    today_ok = {"finished_at": utc(2026, 12, 6, 7, 2), "ok": True}
    due, reason = daily_due(utc(2026, 12, 6, 8, 0), today_ok, no_pending)
    assert not due and "già riuscito" in reason


def test_secondo_lancio_lavora_se_partite_non_concluse():
    today_ok = {"finished_at": utc(2026, 12, 6, 7, 2), "ok": True}
    due, reason = daily_due(utc(2026, 12, 6, 8, 0), today_ok, lambda: ["GSW@LAL"])
    assert due and "GSW@LAL" in reason


def test_secondo_lancio_lavora_se_il_primo_e_fallito():
    today_failed = {"finished_at": utc(2026, 12, 6, 7, 2), "ok": False}
    assert daily_due(utc(2026, 12, 6, 8, 0), today_failed, never_called)[0]


def test_daily_notturno_non_conta_come_primo():
    # Un daily lanciato a mano alle 2 di notte italiane non sostituisce quello delle 8
    night = {"finished_at": utc(2026, 12, 6, 1, 0), "ok": True}
    assert daily_due(utc(2026, 12, 6, 7, 0), night, never_called)[0]
