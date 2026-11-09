"""TradeAlmanac provider errors mapped to the unified API error format."""

from typing import Any

from app.core.errors import AppError, ErrorCode


class TradeAlmanacError(AppError):
    """Base class for TradeAlmanac provider failures."""


class TradeAlmanacNotConfigured(TradeAlmanacError):
    """The API key is missing in the application settings."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DIVIDEND_SOURCE_NOT_CONFIGURED,
            "Не задан ключ TradeAlmanac API. Укажите TRADEALMANAC_API_KEY",
            status_code=503,
        )


class TradeAlmanacUnauthorized(TradeAlmanacError):
    """The API key was rejected by TradeAlmanac."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.DIVIDEND_SOURCE_UNAUTHORIZED,
            "TradeAlmanac отклонил API-ключ",
            status_code=502,
        )


class TradeAlmanacUnavailable(TradeAlmanacError):
    """TradeAlmanac is unreachable or returned an invalid response."""

    def __init__(
        self,
        message: str = "Сервис TradeAlmanac недоступен",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            ErrorCode.DIVIDEND_SOURCE_UNAVAILABLE,
            message,
            status_code=502,
            details=details,
        )
