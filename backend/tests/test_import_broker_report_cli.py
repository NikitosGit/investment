"""CLI tests for ``python -m app.scripts.import_broker_report`` (stage 3).

The command runs in-process against the temporary SQLite database configured by
``conftest``. MOEX is replaced by a fake factory, so the commit test never
touches the network. ``capsys`` checks both the machine-readable ``--json``
contract and the human summary.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType, OperationSource, OperationType, PriceType
from app.core.money import rubles_to_micro
from app.db.models.asset import Asset
from app.db.models.operation import Operation
from app.providers.broker import ParsedBalance, ParsedReport
from app.providers.moex.schemas import Bondization, SecurityInfo
from app.scripts import import_broker_report
from app.services import portfolio_service

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"


class FakeMoexClient:
    def __init__(self) -> None:
        self.closed = False

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        is_bond = (board or "").startswith(("TQCB", "TQOB"))
        return SecurityInfo(
            secid=secid,
            name=f"{secid} name",
            short_name=secid,
            isin=f"RU000{secid:0<6}"[:12],
            type=AssetType.BOND if is_bond else AssetType.STOCK,
            board=board or "TQBR",
            currency="RUB",
            lot_size=1,
            face_value_kopecks=100_000 if is_bond else None,
            raw={"TYPE": "bond" if is_bond else "stock"},
        )

    def get_bondization(self, secid: str) -> Bondization:
        return Bondization(coupons=[], amortizations=[])

    def close(self) -> None:
        self.closed = True


class FakeMoexFactory:
    def __init__(self) -> None:
        self.client = FakeMoexClient()

    def from_settings(self, _settings: object) -> FakeMoexClient:
        return self.client


@pytest.fixture
def parsed_report(monkeypatch: pytest.MonkeyPatch, broker_report: Any) -> Any:
    """Avoid re-expanding the fixture's merged ranges in every CLI test."""

    monkeypatch.setattr(
        import_broker_report,
        "parse_tbank_report",
        lambda _data: broker_report,
    )
    return broker_report


def _seed_enpg_position(session: Session) -> Asset:
    portfolio = portfolio_service.ensure_default_portfolio(session, commit=False)
    asset = Asset(
        secid="ENPG",
        isin="RU000A100K72",
        name="ENPG",
        type=AssetType.STOCK,
        engine="stock",
        market="shares",
        board="TQBR",
        currency="RUB",
        lot_size=1,
    )
    session.add(asset)
    session.flush()
    price = rubles_to_micro(100)
    session.add(
        Operation(
            portfolio_id=portfolio.id,
            asset_id=asset.id,
            type=OperationType.BUY,
            trade_date=date(2024, 6, 1),
            quantity=5,
            price_micro=price,
            input_price_micro=price,
            input_price_type=PriceType.RUB,
        )
    )
    session.commit()
    return asset


def test_cli_preview_json_is_not_ready_for_commit(
    capsys: pytest.CaptureFixture[str], parsed_report: Any
) -> None:
    exit_code = import_broker_report.main([str(FIXTURE), "--preview", "--json"])

    assert exit_code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    preview = payload["preview"]
    assert preview["broker_key"] == "tbank"
    assert preview["can_commit"] is False
    assert preview["counts"]["deals_total"] == 167
    assert preview["counts"]["deals_importable"] == 160
    assert preview["counts"]["deals_skipped"] == 6
    assert preview["counts"]["adjustments_total"] == 1
    assert preview["counts"]["deals_error"] == 1
    assert len(preview["chain"]) == 41
    assert preview["sha256"] == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()


def test_cli_preview_prints_summary_and_issues(
    capsys: pytest.CaptureFixture[str], parsed_report: Any
) -> None:
    exit_code = import_broker_report.main([str(FIXTURE)])

    assert exit_code == 2
    output = capsys.readouterr().out
    assert "Отчёт: Т-Банк (tbank)" in output
    assert "Сделки: 167 (к импорту 160" in output
    assert "Можно импортировать: нет" in output
    assert "Проблемы (32 ошибок, 14 предупреждений)" in output


def test_cli_commit_imports_into_temp_database(
    db_session: Session,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    parsed_report: Any,
) -> None:
    _seed_enpg_position(db_session)
    factory = FakeMoexFactory()
    monkeypatch.setattr(import_broker_report, "MoexClient", factory)

    exit_code = import_broker_report.main(
        [
            str(FIXTURE),
            "--commit",
            "--allow-skips",
            "--accept-mismatches",
            "--json",
        ]
    )

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    result = payload["result"]
    assert result["imported_deals"] == 161
    assert result["skipped_deals"] == 6
    assert result["adjustments_created"] == 1
    assert result["adjustments_skipped"] == 0
    assert result["created_assets"] == 31
    assert result["first_trade_date"] == "2025-01-01"
    assert result["quotes_refresh_required"] is True
    assert factory.client.closed is True

    db_session.expire_all()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.source == OperationSource.BROKER)
        )
        == 162
    )
    assert db_session.scalar(select(func.count()).select_from(Asset)) == 32


def test_cli_asset_map_accepts_a_json_file(
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    parsed_report: Any,
) -> None:
    asset = Asset(
        secid="SBER",
        isin="RU0009029540",
        name="Сбербанк",
        type=AssetType.STOCK,
        engine="stock",
        market="shares",
        board="TQBR",
        currency="RUB",
        lot_size=1,
    )
    db_session.add(asset)
    db_session.commit()
    mapping = tmp_path / "asset_map.json"
    mapping.write_text(json.dumps({"sberp": asset.id}), encoding="utf-8")

    exit_code = import_broker_report.main([str(FIXTURE), "--asset-map", str(mapping), "--json"])

    assert exit_code == 2
    preview = json.loads(capsys.readouterr().out)["preview"]
    deal = next(item for item in preview["deals"] if item["code"] == "SBERP")
    assert deal["asset_resolution"] == "EXISTING"
    assert deal["asset_id"] == asset.id


@pytest.mark.parametrize(
    ("argv", "code"),
    (
        ([str(FIXTURE.parent / "missing.xlsx")], "IMPORT_FILE_INVALID"),
        ([str(FIXTURE), "--asset-map", "not-json"], "IMPORT_ASSET_MAP_INVALID"),
        (
            [str(FIXTURE), "--asset-map", f'{{"SBERP": {10**100}}}'],
            "IMPORT_ASSET_MAP_INVALID",
        ),
    ),
)
def test_cli_errors_return_exit_code_1(
    argv: list[str],
    code: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = import_broker_report.main([*argv, "--json"])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == code
    assert "Traceback" not in captured.err


def test_cli_rejects_non_xlsx(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = import_broker_report.main([str(FIXTURE.with_suffix(".txt"))])

    assert exit_code == 1
    assert "Поддерживаются только файлы .xlsx" in capsys.readouterr().err


def test_cli_expected_sha256_mismatch(
    capsys: pytest.CaptureFixture[str], parsed_report: Any
) -> None:
    exit_code = import_broker_report.main([str(FIXTURE), "--expected-sha256", "0" * 64, "--json"])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "IMPORT_CONFLICT"
    assert (
        payload["error"]["details"]["actual_sha256"]
        == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    )


def test_cli_expected_sha256_accepts_the_same_file(
    capsys: pytest.CaptureFixture[str], parsed_report: Any
) -> None:
    digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()

    exit_code = import_broker_report.main([str(FIXTURE), "--expected-sha256", digest, "--json"])

    assert exit_code == 2
    preview = json.loads(capsys.readouterr().out)["preview"]
    assert preview["sha256"] == digest


@pytest.mark.parametrize(
    ("payload", "code"),
    (
        (b"", "IMPORT_FILE_INVALID"),
        (b"not a zip", "IMPORT_FILE_INVALID"),
    ),
    ids=("empty", "corrupt"),
)
def test_cli_rejects_empty_and_corrupt_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    payload: bytes,
    code: str,
) -> None:
    report = tmp_path / "report.xlsx"
    report.write_bytes(payload)

    exit_code = import_broker_report.main([str(report), "--json"])

    assert exit_code == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == code


def test_cli_rejects_oversized_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(import_broker_report, "MAX_UPLOAD_BYTES", 10)
    report = tmp_path / "report.xlsx"
    report.write_bytes(b"0" * 11)

    exit_code = import_broker_report.main([str(report), "--json"])

    assert exit_code == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "IMPORT_FILE_TOO_LARGE"


def test_cli_oserror_does_not_leak_the_full_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "private-directory" / "report.xlsx"

    exit_code = import_broker_report.main([str(missing), "--json"])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert str(tmp_path) not in captured.err
    assert "private-directory" not in captured.err
    assert "report.xlsx" in captured.err


def test_cli_rejects_nonexistent_asset_map_id(
    capsys: pytest.CaptureFixture[str], parsed_report: Any
) -> None:
    exit_code = import_broker_report.main(
        [str(FIXTURE), "--asset-map", '{"SBERP": 999999}', "--json"]
    )

    assert exit_code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"]["code"] == "IMPORT_ASSET_UNRESOLVED"
    assert payload["error"]["details"] == {"asset_ids": [999999]}


def test_cli_adjustment_only_preview_and_commit(
    db_session: Session,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    portfolio = portfolio_service.ensure_default_portfolio(db_session, commit=False)
    asset = Asset(
        secid="TEST",
        isin="RU000TEST0001",
        name="TEST",
        type=AssetType.STOCK,
        engine="stock",
        market="shares",
        board="TQBR",
        currency="RUB",
        lot_size=1,
    )
    db_session.add(asset)
    db_session.flush()
    price = rubles_to_micro(100)
    db_session.add(
        Operation(
            portfolio_id=portfolio.id,
            asset_id=asset.id,
            type=OperationType.BUY,
            trade_date=date(2024, 12, 15),
            quantity=10,
            price_micro=price,
            input_price_micro=price,
            input_price_type=PriceType.RUB,
        )
    )
    db_session.commit()
    report = ParsedReport(
        broker="Т-Банк",
        period_from=date(2025, 1, 1),
        period_to=date(2025, 12, 31),
        report_date=None,
        deals=[],
        balances=[
            ParsedBalance(
                row_number=100,
                name="TEST",
                code="TEST",
                isin="RU000TEST0001",
                incoming=10,
                credited=10,
                debited=0,
                outgoing=20,
                planned_outgoing=20,
            )
        ],
    )
    monkeypatch.setattr(import_broker_report, "parse_tbank_report", lambda _data: report)

    preview_code = import_broker_report.main([str(FIXTURE), "--preview", "--json"])
    assert preview_code == 0
    preview = json.loads(capsys.readouterr().out)["preview"]
    assert preview["counts"]["deals_importable"] == 0
    assert preview["counts"]["adjustments_total"] == 1
    assert preview["adjustments"][0]["direction"] == "IN"

    commit_code = import_broker_report.main([str(FIXTURE), "--commit", "--json"])
    assert commit_code == 0
    result = json.loads(capsys.readouterr().out)["result"]
    assert result["imported_deals"] == 0
    assert result["adjustments_created"] == 1
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(Operation)
            .where(Operation.type == OperationType.ADJUST_IN)
        )
        == 1
    )
