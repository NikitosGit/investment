"""Broker asset-code aliases.

A broker report identifies a security by its own code (ticker or ISIN-like
string). The alias table remembers which local asset a ``(broker, code)`` pair
maps to, so the same report does not need manual mapping twice.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import utc_now_naive
from app.db.base import Base
from app.db.models.asset import Asset


class BrokerAssetAlias(Base):
    """A mapping from a broker's asset code to a local asset."""

    __tablename__ = "broker_asset_alias"
    __table_args__ = (
        UniqueConstraint("broker", "code", name="uq_broker_asset_alias_broker_code"),
        Index("ix_broker_asset_alias_asset_id", "asset_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    broker: Mapped[str] = mapped_column(String(32), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now_naive)

    asset: Mapped[Asset] = relationship()
