"""Test fixtures for the backend suite."""

import copy
import json
import os
import shutil
import tempfile
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="investment-tracker-tests-"))
os.environ.setdefault("APP_ENV", "test")
os.environ["QUOTE_REFRESH_ENABLED"] = "false"
os.environ.setdefault("TRADEALMANAC_API_KEY", "afk_test")
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_DATA_DIR / 'test.db').as_posix()}"
os.environ["DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ["BACKUP_DIR"] = str(_TEST_DATA_DIR / "backups")

from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.providers.moex.client import MoexClient  # noqa: E402

MOEX_BASE_URL = "https://iss.moex.com/iss"


def pytest_sessionfinish(session: object, exitstatus: int) -> None:
    """Remove the temporary data directory once the suite is done."""

    engine.dispose()
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_database() -> Generator[None, None, None]:
    """Recreate the schema before every test for isolation."""

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


@pytest.fixture
def moex_client() -> Generator[MoexClient, None, None]:
    """Return a MoexClient with retries and throttling disabled for tests."""

    client = MoexClient(
        MOEX_BASE_URL,
        retries=0,
        min_request_interval=0,
        wait_initial=0,
        wait_max=0,
    )
    yield client
    client.close()


@pytest.fixture(scope="session")
def _broker_report_template() -> Any:
    """Parse the sanitized 2025 report once for the API and CLI tests.

    ``openpyxl`` spends most of its time expanding 8k merged ranges on this
    fixture, so parsing it per test would dominate the suite. The parser
    itself is covered by ``test_broker_parser.py``; the API/CLI tests reuse a
    fresh copy of the :class:`ParsedReport` and still upload the real XLSX
    bytes.
    """

    from app.providers.broker import parse_tbank_report

    return parse_tbank_report(FIXTURES_DIR / "broker" / "tbank_2025_sanitized.xlsx")


@pytest.fixture
def broker_report(_broker_report_template: Any) -> Any:
    """Return a per-test copy so one test cannot mutate the shared report."""

    return copy.deepcopy(_broker_report_template)


@pytest.fixture
def load_fixture() -> Callable[..., Any]:
    """Return a loader for JSON fixtures under ``tests/fixtures``."""

    def _load(*parts: str) -> Any:
        return json.loads(FIXTURES_DIR.joinpath(*parts).read_text(encoding="utf-8"))

    return _load
