"""Asset service transaction tests: ``commit=False`` leaves the caller in charge."""

from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import AssetType
from app.db.models.asset import Asset
from app.db.models.bond import BondAmortization
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.providers.moex.client import MoexClient
from app.providers.moex.errors import MoexNotFound
from app.services import asset_service, bondization_service

from asset_helpers import BASE_URL  # isort: skip

FIXED_TODAY = date(2026, 1, 1)


@pytest.fixture
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the coupon-date boundary so schedules are deterministic."""

    monkeypatch.setattr(bondization_service, "today_local", lambda: FIXED_TODAY)


def _count(session: Session, model: type) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _new_asset(secid: str) -> Asset:
    """Build an unsaved stock without calling MOEX."""

    return Asset(
        secid=secid,
        name=secid,
        type=AssetType.STOCK,
        engine="stock",
        market="shares",
        board="TQBR",
        currency="RUB",
        lot_size=1,
    )


@respx.mock
def test_create_without_commit_is_only_flushed(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SBER.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_sber.json"))
    )

    asset = asset_service.create_from_moex(
        db_session, moex_client, secid="SBER", board="TQBR", commit=False
    )

    assert asset.id is not None
    assert db_session.get(Asset, asset.id) is asset

    # Another connection must not see the uncommitted row.
    with Session(bind=db_session.get_bind()) as other:
        assert other.scalar(select(Asset)) is None

    db_session.rollback()

    assert db_session.scalar(select(Asset)) is None


@respx.mock
def test_create_without_commit_can_be_committed_by_caller(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SBER.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_sber.json"))
    )

    asset = asset_service.create_from_moex(
        db_session, moex_client, secid="SBER", board="TQBR", commit=False
    )
    asset_id = asset.id

    assert asset_id is not None
    db_session.commit()

    with Session(bind=db_session.get_bind()) as other:
        stored = other.get(Asset, asset_id)
        assert stored is not None
        assert stored.secid == "SBER"


@respx.mock
def test_create_failure_without_commit_preserves_caller_work(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_ofz.json"))
    )
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4/bondization.json").mock(
        return_value=httpx.Response(404)
    )

    caller_asset = _new_asset("GAZP")
    db_session.add(caller_asset)
    db_session.flush()
    caller_asset_id = caller_asset.id

    with pytest.raises(MoexNotFound):
        asset_service.create_from_moex(
            db_session, moex_client, secid="SU26238RMFS4", board="TQCB", commit=False
        )

    # The caller's uncommitted row survives; the session is not rolled back.
    assert db_session.get(Asset, caller_asset_id) is not None

    db_session.rollback()

    with Session(bind=db_session.get_bind()) as other:
        assert other.get(Asset, caller_asset_id) is None
        assert other.scalar(select(Asset).where(Asset.secid == "SU26238RMFS4")) is None
        assert other.scalar(select(func.count()).select_from(BondAmortization)) == 0
        assert other.scalar(select(func.count()).select_from(Income)) == 0


@respx.mock
def test_create_with_commit_persists(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SBER.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_sber.json"))
    )

    asset = asset_service.create_from_moex(
        db_session, moex_client, secid="SBER", board="TQBR", commit=True
    )
    asset_id = asset.id

    db_session.rollback()
    db_session.expire_all()

    stored = db_session.get(Asset, asset_id)
    assert stored is not None
    assert stored.secid == "SBER"
    assert stored.name == "Сбербанк России ПАО ао"
    assert stored.isin == "RU0009029540"
    assert stored.lot_size == 10


@respx.mock
def test_create_bond_without_commit_keeps_schedule_in_transaction(
    db_session: Session,
    moex_client: MoexClient,
    fixed_today: None,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_ofz.json"))
    )
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4/bondization.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "bondization_ofz_schedule.json"))
    )

    asset = asset_service.create_from_moex(
        db_session, moex_client, secid="SU26238RMFS4", board="TQCB", commit=False
    )

    assert asset.id is not None
    assert asset.type is AssetType.BOND
    assert _count(db_session, BondAmortization) == 2
    assert _count(db_session, Income) == 2

    db_session.rollback()

    assert _count(db_session, Asset) == 0
    assert _count(db_session, BondAmortization) == 0
    assert _count(db_session, Income) == 0


@respx.mock
def test_refresh_without_commit_is_rolled_back(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SBER.json").mock(
        side_effect=[
            httpx.Response(200, json=load_fixture("moex", "security_sber.json")),
            httpx.Response(200, json=load_fixture("moex", "security_sber_updated.json")),
        ]
    )

    asset = asset_service.create_from_moex(db_session, moex_client, secid="SBER", board="TQBR")

    refreshed = asset_service.refresh_asset(db_session, moex_client, asset, commit=False)

    assert refreshed.name == "Сбербанк России ПАО ао (обновлено)"
    assert refreshed.lot_size == 1

    db_session.rollback()
    db_session.expire_all()

    stored = db_session.get(Asset, asset.id)
    assert stored is not None
    assert stored.name == "Сбербанк России ПАО ао"
    assert stored.lot_size == 10


@respx.mock
def test_refresh_failure_without_commit_preserves_caller_work(
    db_session: Session,
    moex_client: MoexClient,
    load_fixture: Callable[..., Any],
) -> None:
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4.json").mock(
        return_value=httpx.Response(200, json=load_fixture("moex", "security_ofz.json"))
    )
    respx.get(f"{BASE_URL}/securities/SU26238RMFS4/bondization.json").mock(
        side_effect=[
            httpx.Response(200, json=load_fixture("moex", "bondization_ofz_schedule.json")),
            httpx.Response(404),
        ]
    )

    bond = asset_service.create_from_moex(
        db_session, moex_client, secid="SU26238RMFS4", board="TQCB", commit=True
    )

    caller_asset = _new_asset("GAZP")
    db_session.add(caller_asset)
    db_session.flush()
    caller_asset_id = caller_asset.id

    with pytest.raises(MoexNotFound):
        asset_service.refresh_asset(db_session, moex_client, bond, commit=False)

    assert db_session.get(Asset, caller_asset_id) is not None

    db_session.rollback()

    with Session(bind=db_session.get_bind()) as other:
        assert other.get(Asset, caller_asset_id) is None
        assert other.get(Asset, bond.id) is not None
        assert other.scalar(select(func.count()).select_from(BondAmortization)) == 2


def test_delete_asset_removes_only_its_broker_aliases(db_session: Session) -> None:
    deleted_asset = _new_asset("SBER")
    kept_asset = _new_asset("GAZP")
    db_session.add_all([deleted_asset, kept_asset])
    db_session.commit()
    db_session.add_all(
        [
            BrokerAssetAlias(broker="tbank", code="SBER", asset_id=deleted_asset.id),
            BrokerAssetAlias(broker="tbank", code="GAZP", asset_id=kept_asset.id),
        ]
    )
    db_session.commit()
    deleted_asset_id = deleted_asset.id
    kept_asset_id = kept_asset.id

    asset_service.delete_asset(db_session, deleted_asset_id)

    assert db_session.get(Asset, deleted_asset_id) is None
    assert db_session.get(Asset, kept_asset_id) is not None
    remaining_aliases = db_session.scalars(select(BrokerAssetAlias)).all()
    assert [(alias.code, alias.asset_id) for alias in remaining_aliases] == [
        ("GAZP", kept_asset_id)
    ]
