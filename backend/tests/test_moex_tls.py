"""TLS trust tests for the MOEX client; no real network access."""

import shutil
import ssl
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.providers.moex import client as client_module
from app.providers.moex.client import MoexClient, build_ssl_context

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_CA = BACKEND_DIR / "certs" / "russian_trusted_root_ca.pem"
BASE_URL = "https://iss.moex.com/iss"


def test_build_ssl_context_loads_certifi_and_extra_root(tmp_path: Path) -> None:
    bundle = tmp_path / "russian_trusted_root_ca.pem"
    shutil.copyfile(ROOT_CA, bundle)

    context = build_ssl_context(bundle)

    assert isinstance(context, ssl.SSLContext)
    subjects = [str(cert.get("subject")) for cert in context.get_ca_certs()]
    assert any("Russian Trusted Root CA" in subject for subject in subjects)
    certifi_only = ssl.create_default_context(cafile=client_module.certifi.where())
    assert len(context.get_ca_certs()) >= len(certifi_only.get_ca_certs())


def test_relative_bundle_is_resolved_from_backend() -> None:
    context = build_ssl_context(Path("certs/russian_trusted_root_ca.pem"))

    assert context is not None


def test_missing_bundle_falls_back_without_error(tmp_path: Path) -> None:
    context = build_ssl_context(tmp_path / "absent.pem")

    assert context is None


def test_no_bundle_keeps_default_trust() -> None:
    assert build_ssl_context(None) is None


def test_settings_reads_moex_ca_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bundle = tmp_path / "custom_ca.pem"
    monkeypatch.setenv("MOEX_CA_BUNDLE", str(bundle))

    settings = Settings(_env_file=None)

    assert settings.moex_ca_bundle == bundle


def test_settings_blank_bundle_becomes_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOEX_CA_BUNDLE", "  ")

    assert Settings(_env_file=None).moex_ca_bundle is None


def test_from_settings_with_existing_bundle_does_not_break() -> None:
    settings = Settings(_env_file=None, moex_ca_bundle=ROOT_CA)

    with MoexClient.from_settings(settings) as client:
        assert client is not None


def test_from_settings_with_missing_bundle_does_not_break(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, moex_ca_bundle=tmp_path / "absent.pem")

    with MoexClient.from_settings(settings) as client:
        assert client is not None


def test_explicit_http_client_is_used_with_bundle(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler)) as http_client:
        client = MoexClient(
            BASE_URL,
            http_client=http_client,
            ca_bundle=tmp_path / "absent.pem",
            min_request_interval=0,
        )
        assert client._get("/securities/SBER.json") == {"ok": True}
