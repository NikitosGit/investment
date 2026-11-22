"""Reset the portfolio database from the command line (plan §10).

Usage::

    python -m app.scripts.reset_portfolio --yes

The command always creates a backup through :mod:`app.services.backup_service`
before it deletes anything. The portfolio row and user preferences
(``dashboard_period``, ``quote_refresh_enabled``) are preserved; derived data
and demo/quote-refresh bookkeeping are removed. A second run is harmless.

The schema must already be migrated (``alembic upgrade head``): every data
table, including ``broker_asset_alias``, is required, so an outdated database
fails before any row is deleted.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.base import Base
from app.db.models.asset import Asset
from app.db.models.bond import BondAmortization
from app.db.models.broker_alias import BrokerAssetAlias
from app.db.models.income import Income
from app.db.models.operation import Operation
from app.db.models.quote import Quote
from app.db.models.setting import AppSetting
from app.db.models.snapshot import PortfolioSnapshot
from app.db.session import SessionLocal
from app.services import backup_service

# Child rows first, then their parents, so foreign keys stay satisfied.
DATA_MODELS = (
    Income,
    Operation,
    Quote,
    BondAmortization,
    PortfolioSnapshot,
    BrokerAssetAlias,
)

# Demo markers and quote-refresh timestamps are bookkeeping, not user choices.
SETTINGS_PREFIXES = ("demo_seed_", "last_quote_refresh_")


@dataclass(frozen=True, slots=True)
class ResetSummary:
    """What a reset run backed up and deleted."""

    backup_path: Path
    backup_size_bytes: int
    deleted: dict[str, int]
    settings_deleted: int


def reset_portfolio(session: Session) -> ResetSummary:
    """Back up the database, then delete portfolio data in one transaction.

    The backup is created before the first deletion, so a backup failure
    leaves the database untouched. Deletions are committed together: a failure
    during or after them rolls the transaction back.
    """

    backup = backup_service.create_backup(session.get_bind())

    try:
        deleted = _delete_data(session)
        settings_deleted = _delete_settings(session)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return ResetSummary(
        backup_path=backup.path,
        backup_size_bytes=backup.size_bytes,
        deleted=deleted,
        settings_deleted=settings_deleted,
    )


def _delete_data(session: Session) -> dict[str, int]:
    """Delete portfolio data in dependency order: children first, then assets."""

    deleted = {model.__tablename__: _delete_model(session, model) for model in DATA_MODELS}
    deleted[Asset.__tablename__] = _delete_model(session, Asset)
    return deleted


def _delete_model(session: Session, model: type[Base]) -> int:
    """Delete every row of one mapped table and return the affected count."""

    result = session.execute(delete(model).execution_options(synchronize_session=False))
    return max(result.rowcount or 0, 0)


def _delete_settings(session: Session) -> int:
    """Remove demo and quote-refresh keys, keeping user-facing settings."""

    condition = or_(
        *(AppSetting.key.startswith(prefix, autoescape=True) for prefix in SETTINGS_PREFIXES)
    )
    result = session.execute(
        delete(AppSetting).where(condition).execution_options(synchronize_session=False)
    )
    return max(result.rowcount or 0, 0)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for the reset command."""

    parser = argparse.ArgumentParser(
        prog="python -m app.scripts.reset_portfolio",
        description=(
            "Удаляет данные портфеля, предварительно создавая резервную копию базы. "
            "Требуется мигрированная схема (alembic upgrade head)."
        ),
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Подтвердить удаление данных портфеля.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the reset command and return a process exit code."""

    args = build_parser().parse_args(argv)
    if not args.yes:
        print(
            "Сброс отменён: удаление данных требует явного подтверждения. "
            "Запустите с флагом --yes.",
            file=sys.stderr,
        )
        return 2

    try:
        with SessionLocal() as session:
            summary = reset_portfolio(session)
    except AppError as exc:
        print(
            f"Сброс отменён: не удалось создать резервную копию ({exc.message}). "
            "Данные не изменены.",
            file=sys.stderr,
        )
        return 1
    except SQLAlchemyError:
        print(
            "Не удалось сбросить данные: база недоступна или не мигрирована. "
            "Выполните 'python -m uv run alembic upgrade head' и повторите.",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(f"Не удалось сбросить данные: {exc}", file=sys.stderr)
        return 1

    print(f"Резервная копия: {summary.backup_path} ({summary.backup_size_bytes} байт)")
    print("Данные портфеля удалены:")
    for table, count in summary.deleted.items():
        print(f"  {table}: {count}")
    print(f"  настройки demo_seed_*/last_quote_refresh_*: {summary.settings_deleted}")
    print("Портфель и пользовательские настройки сохранены.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
