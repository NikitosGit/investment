"""Broker import API tests (stage 3).

The sanitized 2025 fixture covers the real preview shape, file validation,
SHA-256 protection and strict commit gates. The success path seeds the incoming
ENPG position and replaces the MOEX client with a deterministic fake, so no
network call is made and the temporary SQLite database from ``conftest`` is the
only database touched.
"""

import hashlib
import json
import re
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes import imports as imports_route
from app.core.enums import AssetType, OperationSource, OperationType, PriceType
from app.core.errors import AppError
from app.core.money import rubles_to_micro
from app.db.models.asset import Asset
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.providers.broker import IssueCode, ParsedIssue, Section
from app.providers.moex.schemas import Bondization, SecurityInfo
from app.services import broker_import_upload, portfolio_service
from app.services.broker_import_service import commit_import
from app.services.broker_import_upload import MAX_UPLOAD_BYTES

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "broker" / "tbank_2025_sanitized.xlsx"
PREVIEW_URL = "/api/imports/broker/preview"
COMMIT_URL = "/api/imports/broker/commit"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class FakeMoexClient:
    """Deterministic metadata and empty bond schedules for new assets."""

    def __init__(self) -> None:
        self.security_calls: list[str] = []
        self.bondization_calls: list[str] = []

    def get_security_info(self, secid: str, board: str | None = None) -> SecurityInfo:
        self.security_calls.append(secid)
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
        self.bondization_calls.append(secid)
        return Bondization(coupons=[], amortizations=[])


def _counts(session: Session) -> tuple[int, int, int, int]:
    return (
        int(session.scalar(select(func.count()).select_from(Operation)) or 0),
        int(session.scalar(select(func.count()).select_from(Asset)) or 0),
        int(session.scalar(select(func.count()).select_from(Income)) or 0),
        int(session.scalar(select(func.count()).select_from(BrokerAssetAlias)) or 0),
    )


@pytest.fixture
def parsed_report(monkeypatch: pytest.MonkeyPatch, broker_report: Any) -> Any:
    """Reuse the parsed fixture instead of re-expanding 8k merged ranges."""

    monkeypatch.setattr(imports_route, "parse_tbank_report", lambda _data: broker_report)
    return broker_report


def _files(data: bytes, filename: str = "report.xlsx") -> dict[str, tuple[str, bytes, str]]:
    return {"file": (filename, data, XLSX_MIME)}


def _seed_enpg_position(session: Session) -> Asset:
    """Give ENPG an incoming position so its sale is importable."""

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


# --------------------------------------------------------------------- preview


def test_preview_of_sanitized_fixture_is_read_only(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    data = FIXTURE.read_bytes()
    before = _counts(db_session)

    response = client.post(PREVIEW_URL, files=_files(data))

    assert response.status_code == 200
    body = response.json()
    assert body["broker"] == "Т-Банк"
    assert body["broker_key"] == "tbank"
    assert body["period"]["date_from"] == "2025-01-01"
    assert body["period"]["date_to"] == "2025-12-31"
    assert body["sha256"] == hashlib.sha256(data).hexdigest()

    counts = body["counts"]
    assert counts["deals_total"] == 167
    assert counts["deals_importable"] == 160
    assert counts["deals_import"] == 160
    assert counts["deals_skipped"] == 6
    assert counts["deals_duplicate"] == 0
    assert counts["deals_error"] == 1
    assert counts["assets_total"] == 34
    assert counts["issues_error"] == 32
    assert counts["issues_warning"] == 14
    assert counts["parse_issues_error"] == 0
    assert counts["adjustments_total"] == 1
    assert counts["adjustments_in"] == 1
    assert counts["adjustments_out"] == 0

    assert body["chain_ok"] is False
    assert body["can_commit"] is False
    assert body["requires_confirmation"] is True
    assert len(body["deals"]) == 167
    assert len(body["assets"]) == 34
    assert len(body["adjustments"]) == 1
    assert len(body["chain"]) == 41

    ozon = next(row for row in body["chain"] if row["code"] == "OZON")
    assert ozon["status"] == "OK"
    assert ozon["severity"] is None
    assert (ozon["opening_report"], ozon["credited"], ozon["report_closing"]) == (0, 2, 2)
    adjustment = body["adjustments"][0]
    assert (adjustment["code"], adjustment["direction"], adjustment["quantity"]) == (
        "OZON",
        "IN",
        2,
    )
    assert adjustment["status"] == "PLANNED"

    deal = next(item for item in body["deals"] if item["code"] == "SBERP")
    assert deal["status"] == "IMPORT"
    assert re.fullmatch(r"\d+\.\d{6}", deal["price"])
    assert re.fullmatch(r"\d+\.\d{2}", deal["amount_total"])
    assert body["issues"][0]["severity"] in {"warning", "error"}

    assert _counts(db_session) == before == (0, 0, 0, 0)


def test_preview_exposes_parser_issue_count(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    parsed_report.issues.append(
        ParsedIssue(
            severity="error",
            code=IssueCode.ROW_INVALID,
            section=Section.DEALS,
            row_number=999,
            message="Строка 999: не удалось разобрать количество",
        )
    )

    response = client.post(PREVIEW_URL, files=_files(FIXTURE.read_bytes()))

    assert response.status_code == 200
    counts = response.json()["counts"]
    assert counts["parse_issues_error"] == 1
    assert counts["issues_error"] >= 1
    assert _counts(db_session) == (0, 0, 0, 0)


# ---------------------------------------------------------------------- commit


def test_commit_with_skips_but_without_accepting_mismatches_is_409(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    data = FIXTURE.read_bytes()

    # Skipping the row-level ENPG error leaves the strict chain gate in charge.
    response = client.post(
        COMMIT_URL,
        files=_files(data),
        data={"allow_skips": "true", "expected_sha256": hashlib.sha256(data).hexdigest()},
    )

    assert response.status_code == 409
    payload = response.json()["error"]
    assert payload["code"] == "IMPORT_CHAIN_MISMATCH"
    assert _counts(db_session) == (0, 0, 0, 0)


def test_commit_without_skips_reports_deal_errors(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    response = client.post(COMMIT_URL, files=_files(FIXTURE.read_bytes()))

    assert response.status_code == 400
    payload = response.json()["error"]
    assert payload["code"] == "IMPORT_HAS_ERRORS"
    assert payload["details"]["errors"][0]["row"] == 183
    assert payload["details"]["errors"][0]["code"] == "ENPG"
    assert _counts(db_session) == (0, 0, 0, 0)


def test_commit_rejects_parser_error_that_did_not_become_a_deal(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    _seed_enpg_position(db_session)
    parsed_report.issues.append(
        ParsedIssue(
            severity="error",
            code=IssueCode.ROW_INVALID,
            section=Section.DEALS,
            row_number=999,
            message="Строка 999: не удалось разобрать количество",
        )
    )

    response = client.post(COMMIT_URL, files=_files(FIXTURE.read_bytes()))

    assert response.status_code == 400
    payload = response.json()["error"]
    assert payload["code"] == "IMPORT_HAS_ERRORS"
    assert payload["details"]["errors"] == [
        {
            "section": "1.1",
            "row_number": 999,
            "code": "ROW_INVALID",
            "message": "Строка 999: не удалось разобрать количество",
        }
    ]
    assert "Traceback" not in response.text
    assert _counts(db_session) == (1, 1, 0, 0)


def test_commit_imports_operations_after_confirmation(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    parsed_report: Any,
) -> None:
    _seed_enpg_position(db_session)
    data = FIXTURE.read_bytes()
    fake = FakeMoexClient()
    monkeypatch.setattr(client.app.state, "moex", fake)

    response = client.post(
        COMMIT_URL,
        files=_files(data),
        data={
            "allow_skips": "true",
            "accept_mismatches": "true",
            "expected_sha256": hashlib.sha256(data).hexdigest(),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["imported_deals"] == 161
    assert body["skipped_deals"] == 6
    assert body["duplicate_deals"] == 0
    assert body["adjustments_created"] == 1
    assert body["adjustments_skipped"] == 0
    assert body["created_assets"] == 31
    assert body["aliases_saved"] == 31
    assert body["first_trade_date"] == "2025-01-01"
    assert body["quotes_refresh_required"] is True
    assert body["chain_ok"] is False
    assert body["requires_confirmation"] is True
    assert body["warnings"]

    assert fake.security_calls
    assert fake.bondization_calls

    db_session.expire_all()
    operations = db_session.scalars(
        select(Operation).where(Operation.source == OperationSource.BROKER)
    ).all()
    assert len(operations) == 162
    assert all(operation.external_id for operation in operations)
    assert _counts(db_session) == (163, 32, 0, 31)
    adjustment = db_session.scalar(
        select(Operation).where(Operation.type == OperationType.ADJUST_IN)
    )
    assert adjustment is not None
    assert adjustment.quantity == 2
    assert adjustment.source == OperationSource.BROKER


def test_commit_with_mismatched_sha256_is_rejected(client: TestClient, db_session: Session) -> None:
    data = FIXTURE.read_bytes()

    response = client.post(
        COMMIT_URL,
        files=_files(data + b" "),
        data={
            "allow_skips": "true",
            "accept_mismatches": "true",
            "expected_sha256": hashlib.sha256(data).hexdigest(),
        },
    )

    assert response.status_code == 409
    payload = response.json()["error"]
    assert payload["code"] == "IMPORT_CONFLICT"
    assert payload["details"]["expected_sha256"] == hashlib.sha256(data).hexdigest()
    assert payload["details"]["actual_sha256"] == hashlib.sha256(data + b" ").hexdigest()
    assert _counts(db_session) == (0, 0, 0, 0)


# ------------------------------------------------------------------- asset map


INVALID_ASSET_MAPS = (
    "not-json",
    "[1, 2]",
    '{"SBERP": "1"}',
    '{"SBERP": 1.5}',
    '{"SBERP": 0}',
    '{"SBERP": -1}',
    '{"SBERP": true}',
    '{"": 1}',
    '{"SBERP": 1, "SBERP": 2}',
    '{"sberp": 1, "SBERP": 2}',
    f'{{"SBERP": {10**100}}}',
    "[" * 3000 + "]" * 3000,
    json.dumps({"X" * 65: 1}),
    json.dumps({str(index): 1 for index in range(1001)}),
)


@pytest.mark.parametrize(
    "asset_map",
    INVALID_ASSET_MAPS,
    ids=(
        "not-json",
        "array",
        "string-id",
        "float-id",
        "zero-id",
        "negative-id",
        "bool-id",
        "empty-code",
        "raw-duplicate",
        "case-duplicate",
        "huge-id",
        "deep-json",
        "long-code",
        "too-many-entries",
    ),
)
def test_invalid_asset_map_is_rejected(
    client: TestClient, db_session: Session, asset_map: str, parsed_report: Any
) -> None:
    response = client.post(
        PREVIEW_URL,
        files=_files(FIXTURE.read_bytes()),
        data={"asset_map": asset_map},
    )

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "IMPORT_ASSET_MAP_INVALID"
    assert "Traceback" not in response.text
    assert _counts(db_session) == (0, 0, 0, 0)


def test_nonexistent_asset_map_id_is_rejected_without_writes(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    response = client.post(
        PREVIEW_URL,
        files=_files(FIXTURE.read_bytes()),
        data={"asset_map": '{"SBERP": 999999}'},
    )

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "IMPORT_ASSET_UNRESOLVED"
    assert error["details"] == {"asset_ids": [999999]}
    assert _counts(db_session) == (0, 0, 0, 0)


def test_commit_rejects_nonexistent_asset_map_id(
    client: TestClient, db_session: Session, parsed_report: Any
) -> None:
    response = client.post(
        COMMIT_URL,
        files=_files(FIXTURE.read_bytes()),
        data={"asset_map": '{"SBERP": 999999}'},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IMPORT_ASSET_UNRESOLVED"
    assert _counts(db_session) == (0, 0, 0, 0)


def test_commit_service_rejects_oversized_asset_id(db_session: Session, parsed_report: Any) -> None:
    with pytest.raises(AppError) as error:
        commit_import(
            db_session,
            parsed_report,
            client=None,
            asset_map={"SBERP": 10**100},
        )

    assert error.value.code == "IMPORT_ASSET_MAP_INVALID"
    assert error.value.status_code == 400
    assert _counts(db_session) == (0, 0, 0, 0)


def test_asset_map_and_alias_resolve_assets(
    client: TestClient, db_session: Session, parsed_report: Any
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
    db_session.flush()
    db_session.add(BrokerAssetAlias(broker="tbank", code="SBERP", asset_id=asset.id))
    db_session.commit()

    alias_response = client.post(PREVIEW_URL, files=_files(FIXTURE.read_bytes()))
    alias_deal = next(item for item in alias_response.json()["deals"] if item["code"] == "SBERP")
    assert alias_deal["asset_resolution"] == "ALIAS"
    assert alias_deal["asset_id"] == asset.id

    mapped_response = client.post(
        PREVIEW_URL,
        files=_files(FIXTURE.read_bytes()),
        data={"asset_map": f'{{"sberp": {asset.id}}}'},
    )
    mapped_deal = next(item for item in mapped_response.json()["deals"] if item["code"] == "SBERP")
    assert mapped_deal["asset_resolution"] == "EXISTING"
    assert mapped_deal["asset_id"] == asset.id
    assert _counts(db_session) == (0, 1, 0, 1)


# --------------------------------------------------------------- file limits


def test_preview_rejects_non_xlsx_filename(client: TestClient, db_session: Session) -> None:
    response = client.post(
        PREVIEW_URL,
        files=_files(FIXTURE.read_bytes(), filename="report.csv"),
    )

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "IMPORT_FILE_INVALID"
    assert "Traceback" not in response.text
    assert _counts(db_session) == (0, 0, 0, 0)


def test_preview_rejects_file_over_20_mb(client: TestClient, db_session: Session) -> None:
    response = client.post(PREVIEW_URL, files=_files(b"0" * (MAX_UPLOAD_BYTES + 1)))

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "IMPORT_FILE_TOO_LARGE"
    assert error["details"]["max_bytes"] == MAX_UPLOAD_BYTES
    assert _counts(db_session) == (0, 0, 0, 0)


def test_commit_rejects_file_over_20_mb(client: TestClient, db_session: Session) -> None:
    response = client.post(COMMIT_URL, files=_files(b"0" * (MAX_UPLOAD_BYTES + 1)))

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "IMPORT_FILE_TOO_LARGE"
    assert _counts(db_session) == (0, 0, 0, 0)


@pytest.mark.parametrize("url", (PREVIEW_URL, COMMIT_URL))
def test_empty_upload_is_rejected(client: TestClient, db_session: Session, url: str) -> None:
    response = client.post(url, files=_files(b""))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IMPORT_FILE_INVALID"
    assert _counts(db_session) == (0, 0, 0, 0)


def test_preview_rejects_zip_with_huge_uncompressed_size(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    parsed_report: Any,
) -> None:
    monkeypatch.setattr(broker_import_upload, "MAX_UNCOMPRESSED_BYTES", 1_000)

    response = client.post(PREVIEW_URL, files=_files(FIXTURE.read_bytes()))

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "IMPORT_FILE_TOO_LARGE"
    assert error["details"]["max_uncompressed_bytes"] == 1_000
    assert _counts(db_session) == (0, 0, 0, 0)


def test_preview_rejects_zip_with_too_many_members(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    parsed_report: Any,
) -> None:
    monkeypatch.setattr(broker_import_upload, "MAX_ZIP_MEMBERS", 1)

    response = client.post(PREVIEW_URL, files=_files(FIXTURE.read_bytes()))

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "IMPORT_FILE_TOO_LARGE"
    assert error["details"]["max_members"] == 1
    assert _counts(db_session) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    "payload",
    (
        b"not a zip at all",
        # OLE2/CFB magic: this is how password-protected Office files start.
        bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 512,
    ),
    ids=("corrupt-zip", "encrypted-container"),
)
def test_preview_rejects_unreadable_workbook(
    client: TestClient, db_session: Session, payload: bytes
) -> None:
    response = client.post(PREVIEW_URL, files=_files(payload))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "IMPORT_FILE_INVALID"
    assert error["details"] == {"error_type": "BadZipFile"}
    assert "Traceback" not in response.text
    assert _counts(db_session) == (0, 0, 0, 0)


def test_preview_maps_missing_section_to_422(client: TestClient, db_session: Session) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "broker_rep"
    sheet.append(["Отчёт без поддерживаемых разделов"])
    buffer = BytesIO()
    workbook.save(buffer)

    response = client.post(PREVIEW_URL, files=_files(buffer.getvalue()))

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "SECTION_NOT_FOUND"
    assert error["details"] == {"section": "1.1"}
    assert "Traceback" not in response.text
    assert _counts(db_session) == (0, 0, 0, 0)
