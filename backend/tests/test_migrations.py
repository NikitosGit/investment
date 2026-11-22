"""Tests that Alembic migrations build a complete schema on a clean database."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
LEGACY_REVISION = "690d3381668c"
EXPECTED_TABLES = {
    "app_setting",
    "asset",
    "bond_amortization",
    "broker_asset_alias",
    "income",
    "operation",
    "portfolio",
    "portfolio_snapshot",
    "quote",
}
LEGACY_TIMESTAMP = "2026-01-01 00:00:00"


def _config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def test_upgrade_creates_all_tables(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'clean.db').as_posix()}"
    command.upgrade(_config(database_url), "head")

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert tables >= EXPECTED_TABLES


def test_downgrade_removes_application_tables(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'clean.db').as_posix()}"
    config = _config(database_url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    assert not EXPECTED_TABLES & tables


def _insert_legacy_operation(engine: Engine) -> None:
    """Insert one operation through the pre-stage-2 schema."""

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO portfolio (id, name, base_currency, created_at) "
                "VALUES (1, 'Тест', 'RUB', :created_at)"
            ),
            {"created_at": LEGACY_TIMESTAMP},
        )
        connection.execute(
            text(
                "INSERT INTO asset ("
                "id, secid, isin, name, short_name, type, engine, market, board, currency, "
                "initial_face_value_kopecks, lot_size, is_active, metadata_json, "
                "created_at, updated_at"
                ") VALUES ("
                "1, 'SBER', NULL, 'Сбербанк', NULL, 'STOCK', 'stock', 'shares', 'TQBR', 'RUB', "
                "NULL, 1, 1, NULL, :created_at, :created_at)"
            ),
            {"created_at": LEGACY_TIMESTAMP},
        )
        connection.execute(
            text(
                "INSERT INTO operation ("
                "id, portfolio_id, asset_id, type, trade_date, quantity, price_micro, "
                "input_price_micro, input_price_type, face_value_kopecks, note, "
                "created_at, updated_at"
                ") VALUES ("
                "1, 1, 1, 'BUY', '2026-01-10', 1, 100000000, 100000000, 'RUB', NULL, NULL, "
                ":created_at, :created_at)"
            ),
            {"created_at": LEGACY_TIMESTAMP},
        )


def test_stage_2a_backfills_source_and_round_trips(tmp_path: Path) -> None:
    database_url = f"sqlite:///{(tmp_path / 'stage2a.db').as_posix()}"
    config = _config(database_url)
    command.upgrade(config, LEGACY_REVISION)

    engine = create_engine(database_url)
    try:
        _insert_legacy_operation(engine)

        command.upgrade(config, "head")

        with engine.connect() as connection:
            source, external_id = connection.execute(
                text("SELECT source, external_id FROM operation")
            ).one()
        assert source == "MANUAL"
        assert external_id is None

        inspector = inspect(engine)
        assert "broker_asset_alias" in inspector.get_table_names()

        operation_checks = {
            constraint["name"] for constraint in inspector.get_check_constraints("operation")
        }
        assert operation_checks >= {"ck_operation_quantity_positive", "ck_operation_price_positive"}
        operation_uniques = {
            constraint["name"] for constraint in inspector.get_unique_constraints("operation")
        }
        assert "uq_operation_external_id" in operation_uniques
        operation_indexes = {index["name"] for index in inspector.get_indexes("operation")}
        assert operation_indexes >= {
            "ix_operation_asset_date",
            "ix_operation_portfolio_asset_date",
        }
        assert "ix_operation_external_id" not in operation_indexes

        alias_uniques = {
            constraint["name"]
            for constraint in inspector.get_unique_constraints("broker_asset_alias")
        }
        assert "uq_broker_asset_alias_broker_code" in alias_uniques
        alias_indexes = {index["name"] for index in inspector.get_indexes("broker_asset_alias")}
        assert "ix_broker_asset_alias_asset_id" in alias_indexes
        alias_foreign_keys = inspector.get_foreign_keys("broker_asset_alias")
        assert len(alias_foreign_keys) == 1
        alias_fk = alias_foreign_keys[0]
        assert alias_fk["referred_table"] == "asset"
        assert alias_fk["constrained_columns"] == ["asset_id"]
        assert alias_fk["options"].get("ondelete") == "CASCADE"

        command.downgrade(config, "-1")

        inspector = inspect(engine)
        operation_columns = {column["name"] for column in inspector.get_columns("operation")}
        assert {"external_id", "source"}.isdisjoint(operation_columns)
        assert "broker_asset_alias" not in inspector.get_table_names()
        downgraded_checks = {
            constraint["name"] for constraint in inspector.get_check_constraints("operation")
        }
        assert downgraded_checks >= {
            "ck_operation_quantity_positive",
            "ck_operation_price_positive",
        }
        downgraded_indexes = {index["name"] for index in inspector.get_indexes("operation")}
        assert downgraded_indexes >= {
            "ix_operation_asset_date",
            "ix_operation_portfolio_asset_date",
        }
        assert "ix_operation_external_id" not in downgraded_indexes

        command.upgrade(config, "head")

        with engine.connect() as connection:
            assert connection.execute(text("SELECT source FROM operation")).scalar_one() == "MANUAL"
    finally:
        engine.dispose()
