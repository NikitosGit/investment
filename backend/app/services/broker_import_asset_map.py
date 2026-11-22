"""Manual broker-code mapping shared by the import API and CLI (plan §9).

``asset_map`` arrives as a JSON string in both entry points, so its validation
lives here: the API and the command line must accept and reject exactly the same
payloads. The payload is fully client-controlled, so the parser caps its size,
entry count and asset ids before anything reaches SQLAlchemy.
"""

import json
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.db.models.asset import Asset

__all__ = [
    "MAX_ASSET_CODE_LENGTH",
    "MAX_ASSET_ID",
    "MAX_ASSET_MAP_CHARS",
    "MAX_ASSET_MAP_ENTRIES",
    "normalize_asset_map",
    "parse_asset_map",
    "validate_asset_map_ids",
]

MAX_ASSET_MAP_CHARS = 10_000
MAX_ASSET_MAP_ENTRIES = 1_000
MAX_ASSET_CODE_LENGTH = 64
# Stay inside the signed 32-bit range accepted everywhere in the API and well
# below SQLite's 64-bit INTEGER limit.
MAX_ASSET_ID = 2_147_483_647


class _DuplicateKey(ValueError):
    """Raised by the JSON object hook when a key is repeated."""


def _duplicate_key_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey(key)
        result[key] = value
    return result


def _invalid(message: str, **details: Any) -> AppError:
    return AppError(
        ErrorCode.IMPORT_ASSET_MAP_INVALID,
        message,
        status_code=400,
        details=details,
    )


def parse_asset_map(raw: str | None) -> dict[str, int]:
    """Parse ``{"CODE": 123}`` and normalize the codes to uppercase.

    Empty input means "no manual mapping". Invalid JSON (including nesting deep
    enough to raise :class:`RecursionError`), a non-object payload, oversized
    payloads, empty or long codes, duplicate normalized codes and non-positive,
    non-integer or out-of-range asset ids are rejected with a stable ``400``
    error before any database work.
    """

    if raw is None:
        return {}
    if not isinstance(raw, str):
        raise _invalid("asset_map должен быть строкой JSON")
    if not raw.strip():
        return {}
    if len(raw) > MAX_ASSET_MAP_CHARS:
        raise _invalid(
            "asset_map слишком большой",
            max_chars=MAX_ASSET_MAP_CHARS,
            length=len(raw),
        )

    try:
        payload: Any = json.loads(raw, object_pairs_hook=_duplicate_key_hook)
    except _DuplicateKey as error:
        raise _invalid(
            "asset_map содержит дублирующийся код",
            code=_safe_code(str(error)),
        ) from None
    except (json.JSONDecodeError, RecursionError, ValueError, TypeError, OverflowError) as error:
        raise _invalid(
            "Некорректный JSON в asset_map",
            reason=type(error).__name__,
        ) from None

    if not isinstance(payload, dict):
        raise _invalid('asset_map должен быть JSON-объектом вида {"CODE": 123}')

    return normalize_asset_map(payload)


def normalize_asset_map(asset_map: Mapping[object, object]) -> dict[str, int]:
    """Validate and normalize an already decoded mapping."""

    if not isinstance(asset_map, Mapping):
        raise _invalid('asset_map должен быть JSON-объектом вида {"CODE": 123}')
    if len(asset_map) > MAX_ASSET_MAP_ENTRIES:
        raise _invalid(
            "asset_map содержит слишком много записей",
            max_entries=MAX_ASSET_MAP_ENTRIES,
            entries=len(asset_map),
        )

    result: dict[str, int] = {}
    for raw_code, raw_asset_id in asset_map.items():
        if not isinstance(raw_code, str):
            raise _invalid("Код актива в asset_map должен быть строкой")
        code = raw_code.strip().upper()
        if not code:
            raise _invalid("asset_map содержит пустой код актива")
        if len(code) > MAX_ASSET_CODE_LENGTH:
            raise _invalid(
                "Код актива в asset_map слишком длинный",
                max_length=MAX_ASSET_CODE_LENGTH,
                code_length=len(code),
            )
        if code in result:
            raise _invalid("asset_map содержит дублирующийся код", code=code)
        result[code] = _validate_asset_id(raw_asset_id, code=code)
    return result


def _validate_asset_id(value: object, *, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid(
            f"Идентификатор актива для кода {code} должен быть целым числом",
            code=code,
        )
    if not 1 <= value <= MAX_ASSET_ID:
        raise _invalid(
            f"Идентификатор актива для кода {code} вне допустимого диапазона",
            code=code,
            max_id=MAX_ASSET_ID,
        )
    return value


def _safe_code(code: str) -> str:
    """Return a bounded code for error details."""

    return code.strip().upper()[:MAX_ASSET_CODE_LENGTH]


def validate_asset_map_ids(
    session: Session,
    asset_map: Mapping[object, object] | None,
) -> dict[str, int]:
    """Normalize a manual map and ensure every referenced asset exists."""

    if not asset_map:
        return {}
    normalized = normalize_asset_map(asset_map)
    if not normalized:
        return {}
    asset_ids = set(normalized.values())
    existing = set(session.scalars(select(Asset.id).where(Asset.id.in_(asset_ids))).all())
    missing = sorted(asset_ids - existing)
    if missing:
        raise AppError(
            ErrorCode.IMPORT_ASSET_UNRESOLVED,
            "Ручной маппинг ссылается на несуществующий актив",
            status_code=400,
            details={"asset_ids": missing},
        )
    return normalized
