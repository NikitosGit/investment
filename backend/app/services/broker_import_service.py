"""Broker import preview facade (plan §7, §8).

The implementation is split into five layers:

* :mod:`app.services.broker_import_models` — public dataclass/enum contract;
* :mod:`app.services.broker_import_resolver` — code and asset resolution,
  deal classification and duplicate checks;
* :mod:`app.services.broker_import_chain` — opening/closing reconciliation,
  corporate actions and oversell detection;
* :mod:`app.services.broker_import_preview` — read-only orchestration;
* :mod:`app.services.broker_import_commit` — transactional import.

Stage 3 (API) should import the public names from this module: ``build_preview``
for the read-only step and ``commit_import`` for the transactional write.
"""

from app.services.broker_import_commit import commit_import
from app.services.broker_import_models import (
    AssetResolution,
    BrokerAssetPreview,
    BrokerChainRow,
    BrokerDealPreview,
    BrokerImportCounts,
    BrokerImportIssue,
    BrokerImportPreview,
    BrokerImportResult,
    ChainStatus,
    DealStatus,
    PreviewIssueCode,
    Severity,
    broker_key,
    external_id_for,
)
from app.services.broker_import_preview import build_preview

__all__ = [
    "AssetResolution",
    "BrokerAssetPreview",
    "BrokerChainRow",
    "BrokerDealPreview",
    "BrokerImportCounts",
    "BrokerImportIssue",
    "BrokerImportPreview",
    "BrokerImportResult",
    "ChainStatus",
    "DealStatus",
    "PreviewIssueCode",
    "Severity",
    "broker_key",
    "build_preview",
    "commit_import",
    "external_id_for",
]
