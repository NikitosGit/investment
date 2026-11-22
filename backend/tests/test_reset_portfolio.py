"""Reset script tests: backup, deletion order, preserved settings and safety."""

import sqlite3
from collections.abc import Generator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.db.base import Base
from app.db.models.asset import Asset
from app.db.models.bond import BondAmortization
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.db.models.quote import Quote
from app.db.models.snapshot import PortfolioSnapshot
from app.scripts import reset_portfolio as reset_module
from app.services import backup_service, portfolio_service, settings_service

from dashboard_helpers import add_amortization, build_dashboard_portfolio  # isort: skip

ALIAS_TABLE = "broker_asset_alias"
USER_SETTINGS = {
    settings_service.DASHBOARD_PERIOD: "1Y",
    settings_service.QUOTE_REFRESH_ENABLED: "false",
}
REMOVED_SETTINGS = {
    "demo_seed_version": "1",
    "demo_seed_anchor": "2026-01-01",
    settings_service.LAST_QUOTE_REFRESH_AT: "2026-01-02T03:04:05",
    settings_service.LAST_QUOTE_REFRESH_STATUS: "ok",
}


@pytest.fixture
def backup_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Point the backup service at an isolated directory."""

    directory = tmp_path / "backups"
    settings = Settings(backup_dir=directory, cors_origins=[])
    monkeypatch.setattr(backup_service, "get_settings", lambda: settings)
    yield directory


@pytest.fixture
def populated_portfolio(db_session: Session) -> None:
    """Create rows in every table the reset command deletes."""

    stock, bond = build_dashboard_portfolio(db_session)
    add_amortization(
        db_session,
        bond,
        amortization_date=date(2026, 5, 1),
        amount_per_unit_kopecks=10_000,
    )
    portfolio = portfolio_service.get_portfolio(db_session)
    assert portfolio is not None
    db_session.add(
        PortfolioSnapshot(
            portfolio_id=portfolio.id,
            snapshot_date=date(2026, 6, 1),
            market_value_kopecks=100_000,
            invested_kopecks=90_000,
            income_paid_kopecks=0,
        )
    )
    db_session.add(BrokerAssetAlias(broker="tbank", code="SBER", asset_id=stock.id))
    db_session.commit()


def _count(session: Session, model: type[Base]) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _counts(session: Session) -> dict[str, int]:
    return {
        "asset": _count(session, Asset),
        "operation": _count(session, Operation),
        "income": _count(session, Income),
        "quote": _count(session, Quote),
        "bond_amortization": _count(session, BondAmortization),
        "portfolio_snapshot": _count(session, PortfolioSnapshot),
        "broker_asset_alias": _count(session, BrokerAssetAlias),
    }


EMPTY_COUNTS = {
    "asset": 0,
    "operation": 0,
    "income": 0,
    "quote": 0,
    "bond_amortization": 0,
    "portfolio_snapshot": 0,
    "broker_asset_alias": 0,
}


def _stored_settings(session: Session) -> dict[str, str]:
    return settings_service.all_values(session)


def test_reset_requires_an_explicit_confirmation(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _unexpected_backup() -> None:
        raise AssertionError("backup must not run without --yes")

    monkeypatch.setattr(reset_module.backup_service, "create_backup", _unexpected_backup)

    assert reset_module.main([]) == 2

    captured = capsys.readouterr()
    assert "--yes" in captured.err
    assert captured.out == ""
    assert _count(db_session, Asset) == 2
    assert not backup_dir.exists()


def test_reset_backs_up_then_clears_data_and_keeps_user_state(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
) -> None:
    before = _counts(db_session)
    portfolio = portfolio_service.get_portfolio(db_session)
    assert portfolio is not None
    portfolio.name = "Мой тестовый портфель"
    db_session.commit()
    for key, value in {**USER_SETTINGS, **REMOVED_SETTINGS}.items():
        settings_service.set_value(db_session, key, value)

    summary = reset_module.reset_portfolio(db_session)
    db_session.expire_all()

    assert summary.backup_path.exists()
    assert summary.backup_path.parent == backup_dir
    assert summary.backup_size_bytes == summary.backup_path.stat().st_size
    assert summary.deleted == {
        "income": before["income"],
        "operation": before["operation"],
        "quote": before["quote"],
        "bond_amortization": before["bond_amortization"],
        "portfolio_snapshot": before["portfolio_snapshot"],
        "broker_asset_alias": before["broker_asset_alias"],
        "asset": before["asset"],
    }
    assert summary.settings_deleted == len(REMOVED_SETTINGS)

    connection = sqlite3.connect(summary.backup_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM asset").fetchone()[0] == before["asset"]
        assert (
            connection.execute("SELECT COUNT(*) FROM operation").fetchone()[0]
            == before["operation"]
        )
        backup_settings = dict(connection.execute("SELECT key, value FROM app_setting").fetchall())
    finally:
        connection.close()

    assert backup_settings["demo_seed_version"] == "1"
    assert backup_settings[settings_service.DASHBOARD_PERIOD] == "1Y"

    assert _counts(db_session) == EMPTY_COUNTS
    assert _stored_settings(db_session) == USER_SETTINGS

    portfolio = portfolio_service.get_portfolio(db_session)
    assert portfolio is not None
    assert portfolio.name == "Мой тестовый портфель"
    assert portfolio.base_currency == "RUB"


def test_repeated_reset_is_safe(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
) -> None:
    settings_service.set_value(db_session, "demo_seed_version", "1")

    first = reset_module.reset_portfolio(db_session)
    second = reset_module.reset_portfolio(db_session)

    assert sum(first.deleted.values()) > 0
    assert first.settings_deleted == 1
    assert second.deleted == dict.fromkeys(first.deleted, 0)
    assert second.settings_deleted == 0
    assert first.backup_path != second.backup_path
    assert len(list(backup_dir.iterdir())) == 2
    assert _counts(db_session) == EMPTY_COUNTS
    assert portfolio_service.get_portfolio(db_session) is not None


def test_reset_deletes_broker_aliases(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
) -> None:
    assert _count(db_session, BrokerAssetAlias) == 1

    summary = reset_module.reset_portfolio(db_session)

    assert summary.deleted[ALIAS_TABLE] == 1
    assert _count(db_session, BrokerAssetAlias) == 0
    assert _count(db_session, Asset) == 0


def test_reset_backup_uses_the_session_bind(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    original_create_backup = backup_service.create_backup

    def _capture(bind: Engine | Connection | None = None) -> backup_service.BackupResult:
        captured["bind"] = bind
        return original_create_backup(bind)

    monkeypatch.setattr(reset_module.backup_service, "create_backup", _capture)

    reset_module.reset_portfolio(db_session)

    assert captured["bind"] is db_session.get_bind()


def test_backup_failure_leaves_data_untouched(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _counts(db_session)
    settings_service.set_value(db_session, "demo_seed_version", "1")

    def _fail(bind: object = None) -> None:
        del bind
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "Не удалось создать резервную копию",
            status_code=500,
        )

    monkeypatch.setattr(reset_module.backup_service, "create_backup", _fail)

    with pytest.raises(AppError):
        reset_module.reset_portfolio(db_session)

    assert _counts(db_session) == before
    assert settings_service.get_value(db_session, "demo_seed_version") == "1"
    assert not backup_dir.exists()


def test_deletion_failure_rolls_back_every_table(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _counts(db_session)
    settings_service.set_value(db_session, "demo_seed_version", "1")

    def _fail(session: Session) -> int:
        del session
        raise RuntimeError("deletion failed")

    # Fail after the data deletes, before the transaction commits.
    monkeypatch.setattr(reset_module, "_delete_settings", _fail)

    with pytest.raises(RuntimeError, match="deletion failed"):
        reset_module.reset_portfolio(db_session)

    db_session.expire_all()
    assert _counts(db_session) == before
    assert settings_service.get_value(db_session, "demo_seed_version") == "1"
    assert len(list(backup_dir.iterdir())) == 1


def test_cli_reports_backup_and_deleted_counts(
    db_session: Session,
    populated_portfolio: None,
    backup_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asset_count = _count(db_session, Asset)

    assert reset_module.main(["--yes"]) == 0

    captured = capsys.readouterr()
    assert "Резервная копия:" in captured.out
    assert f"asset: {asset_count}" in captured.out
    assert "Портфель и пользовательские настройки сохранены." in captured.out
    assert captured.err == ""
    assert len(list(backup_dir.iterdir())) == 1
