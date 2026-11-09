"""Adapter around the official TradeAlmanac Python client.

The upstream package owns request signing, URL construction and JSON decoding.
This adapter adds the application concerns: retries, translation to domain
errors, the ``DividendSource`` contract and testability.
"""

import logging
import os
from collections.abc import Callable
from typing import Any

from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential
from tradealmanac import TradeAlmanac, TradeAlmanacError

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


def _configure_ca_bundle() -> None:
    """Point urllib at certifi when the environment has no CA override.

    The official client uses ``urllib``. On Windows its default OpenSSL store
    may contain expired roots, while the project already ships certifi for
    httpx. An explicit ``SSL_CERT_FILE``/``SSL_CERT_DIR`` always wins.
    """

    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return
    try:
        import certifi
    except ImportError:
        return
    os.environ["SSL_CERT_FILE"] = certifi.where()


class TradeAlmanacClient:
    """Dividend source backed by the official ``tradealmanac`` package."""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str,
        timeout: float = 10.0,
        retries: int = 2,
        wait_initial: float = DEFAULT_WAIT_INITIAL,
        wait_max: float = DEFAULT_WAIT_MAX,
        api: TradeAlmanac | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._retries = max(0, retries)
        self._wait_initial = wait_initial
        self._wait_max = wait_max
        if api is not None:
            self._api = api
        elif self._api_key:
            _configure_ca_bundle()
            self._api = TradeAlmanac(
                self._api_key,
                base_url=base_url.rstrip("/"),
                timeout=timeout,
            )
        else:
            self._api = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "TradeAlmanacClient":
        """Build a client configured from application settings."""

        return cls(
            settings.tradealmanac_base_url,
            api_key=settings.tradealmanac_api_key,
            timeout=settings.tradealmanac_timeout_seconds,
            retries=settings.tradealmanac_retries,
        )

    def close(self) -> None:
        """Kept for lifecycle symmetry; the official client is stateless."""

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

        if self._api is None:
            raise TradeAlmanacNotConfigured()

        payload = self._with_retries(lambda: self._api.dividends_by_ticker(secid))
        return mapper.parse_dividends(payload, ticker=secid)

    def _with_retries(self, call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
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
            return retryer(self._call_once, call)
        except _RetryableTradeAlmanacError as exc:
            logger.warning(
                "TradeAlmanac request failed after %s attempts",
                self._retries + 1,
            )
            raise TradeAlmanacUnavailable(details={"reason": str(exc)}) from exc

    def _call_once(self, call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return call()
        except TradeAlmanacError as exc:
            if exc.status == 404:
                return {"data": {"events": []}}
            if exc.status in {401, 403}:
                raise TradeAlmanacUnauthorized() from exc
            if exc.status == 429 or exc.status >= 500:
                raise _RetryableTradeAlmanacError(f"TradeAlmanac status {exc.status}") from exc
            raise TradeAlmanacUnavailable(
                f"TradeAlmanac вернул статус {exc.status}",
                details={"status": exc.status, "payload": exc.payload},
            ) from exc
        except OSError as exc:
            # The upstream client uses urllib, so network and timeout errors
            # arrive as OSError subclasses rather than httpx exceptions.
            raise _RetryableTradeAlmanacError(str(exc)) from exc
        except ValueError as exc:
            raise TradeAlmanacUnavailable(
                "TradeAlmanac вернул некорректный JSON",
            ) from exc
