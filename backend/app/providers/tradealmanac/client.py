"""Synchronous TradeAlmanac public API client.

The client is intentionally small: it owns HTTP concerns (bearer auth, retries,
error translation) and never touches the database or the API layer.
"""

import logging
from typing import Any
from urllib.parse import quote

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import Settings
from app.providers.dividends import DividendInfo
from app.providers.tradealmanac import mapper
from app.providers.tradealmanac.errors import (
    TradeAlmanacNotConfigured,
    TradeAlmanacUnauthorized,
    TradeAlmanacUnavailable,
)

logger = logging.getLogger(__name__)

DEFAULT_WAIT_INITIAL = 0.5
DEFAULT_WAIT_MAX = 2.0


class _RetryableTradeAlmanacError(Exception):
    """Internal marker for transient TradeAlmanac failures."""


class TradeAlmanacClient:
    """Client for the TradeAlmanac public API endpoints used by the app."""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str,
        timeout: float = 10.0,
        retries: int = 2,
        user_agent: str = "investment-tracker/0.1",
        wait_initial: float = DEFAULT_WAIT_INITIAL,
        wait_max: float = DEFAULT_WAIT_MAX,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self._retries = max(0, retries)
        self._wait_initial = wait_initial
        self._wait_max = wait_max
        self._owns_client = http_client is None
        headers = {"User-Agent": user_agent, "Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        self._http = http_client or httpx.Client(
            base_url=self._base_url,
            timeout=timeout,
            headers=headers,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "TradeAlmanacClient":
        """Build a client configured from application settings."""

        return cls(
            settings.tradealmanac_base_url,
            api_key=settings.tradealmanac_api_key,
            timeout=settings.tradealmanac_timeout_seconds,
            retries=settings.tradealmanac_retries,
            user_agent=settings.tradealmanac_user_agent,
        )

    def close(self) -> None:
        """Close the underlying HTTP client when it is owned by this instance."""

        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "TradeAlmanacClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get_dividends(self, secid: str) -> list[DividendInfo]:
        """Fetch paid dividends of a security.

        A missing security (404) yields an empty list: it has no dividend
        history available from this provider. Other failures are translated to
        domain errors and collected per asset by the caller.
        """

        if not self._api_key:
            raise TradeAlmanacNotConfigured()
        payload = self._get(f"/dividends/{quote(secid, safe='')}")
        return mapper.parse_dividends(payload, ticker=secid)

    def _get(self, path: str) -> dict[str, Any]:
        retryer = Retrying(
            stop=stop_after_attempt(self._retries + 1),
            wait=wait_exponential(
                multiplier=self._wait_initial,
                min=self._wait_initial,
                max=self._wait_max,
            ),
            retry=retry_if_exception_type(_RetryableTradeAlmanacError),
            reraise=True,
        )
        try:
            return retryer(self._get_once, path)
        except _RetryableTradeAlmanacError as exc:
            logger.warning(
                "TradeAlmanac request failed after %s attempts: %s",
                self._retries + 1,
                path,
            )
            raise TradeAlmanacUnavailable(details={"reason": str(exc), "path": path}) from exc

    def _get_once(self, path: str) -> dict[str, Any]:
        try:
            response = self._http.get(path)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise _RetryableTradeAlmanacError(str(exc)) from exc

        if response.status_code == 404:
            return {"data": {"events": []}}
        if response.status_code in {401, 403}:
            raise TradeAlmanacUnauthorized()
        if response.status_code == 429 or response.status_code >= 500:
            raise _RetryableTradeAlmanacError(f"TradeAlmanac status {response.status_code}")
        if response.status_code >= 400:
            raise TradeAlmanacUnavailable(
                f"TradeAlmanac вернул статус {response.status_code}",
                details={"path": path, "status": response.status_code},
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise TradeAlmanacUnavailable(
                "TradeAlmanac вернул некорректный JSON",
                details={"path": path},
            ) from exc
        if not isinstance(payload, dict):
            raise TradeAlmanacUnavailable(
                "TradeAlmanac вернул неожиданный формат",
                details={"path": path},
            )
        return payload
