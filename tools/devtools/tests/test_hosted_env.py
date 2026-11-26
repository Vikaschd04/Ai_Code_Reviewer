"""Environment translation for the single-container hosted deployment."""

from __future__ import annotations

import stat
import uuid
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from crp_core.config import Settings
from crp_core.db.identity import LocalIdentity
from crp_core.secret_box import secret_box
from crp_devtools.dbtasks import settings_from_env
from crp_devtools.hosted import hosted_env, migrate_database
from crp_devtools.infra import InfraError

REPO = Path(__file__).resolve().parents[3]
TOKEN = "t" * 43


def _environ(tmp_path: Path, **overrides: str) -> dict[str, str]:
    values = {
        "CRP_ACCESS_TOKEN": TOKEN,
        "RENDER_EXTERNAL_HOSTNAME": "ai-code-reviewer-api.onrender.com",
        "CRP_ALLOWED_WEB_ORIGINS": "https://ai-code-reviewer.vercel.app",
        "DATABASE_URL": "postgresql://user:pw@dpg-internal/crp",
        "CRP_DATA_DIR": str(tmp_path / "data"),
        "PORT": "10000",
        "CRP_INTAKE_MAX_UPLOAD_BYTES": "52428800",
    }
    values.update(overrides)
    return {k: v for k, v in values.items() if v}


def test_hosted_env_produces_valid_hosted_settings(tmp_path: Path) -> None:
    env, data = hosted_env(_environ(tmp_path), REPO)
    settings = settings_from_env(env)
    assert settings.hosted
    assert settings.public_hosts == ("ai-code-reviewer-api.onrender.com",)
    assert settings.public_api_url == "https://ai-code-reviewer-api.onrender.com"
    assert settings.api_port == 10000 and settings.api_host == "0.0.0.0"  # noqa: S104
    assert settings.database_url.get_secret_value().startswith("postgresql+psycopg://")
    assert settings.intake_max_upload_bytes == 52428800
    assert settings.artifact_root == data / "artifacts"
    token_file = data / "secrets" / "access-token"
    assert token_file.read_text().strip() == TOKEN
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    assert "CRP_ACCESS_TOKEN" not in env  # the raw secret never reaches child processes


def test_token_rotation_overwrites_the_token_file(tmp_path: Path) -> None:
    hosted_env(_environ(tmp_path), REPO)
    _, data = hosted_env(_environ(tmp_path, CRP_ACCESS_TOKEN="r" * 40), REPO)
    assert (data / "secrets" / "access-token").read_text().strip() == "r" * 40


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"CRP_ACCESS_TOKEN": ""}, "CRP_ACCESS_TOKEN"),
        ({"CRP_ACCESS_TOKEN": "short"}, "CRP_ACCESS_TOKEN"),
        ({"RENDER_EXTERNAL_HOSTNAME": ""}, "CRP_PUBLIC_HOST"),
        ({"DATABASE_URL": ""}, "CRP_DATABASE_URL"),
        ({"CRP_SECRETS_KEY": "short"}, "CRP_SECRETS_KEY"),
    ],
)
def test_missing_or_weak_configuration_refuses_to_start(
    tmp_path: Path, override: dict[str, str], message: str
) -> None:
    with pytest.raises(InfraError, match=message):
        hosted_env(_environ(tmp_path, **override), REPO)


def test_same_origin_defaults_when_the_container_serves_the_ui(tmp_path: Path) -> None:
    web = tmp_path / "web-dist"
    web.mkdir()
    (web / "index.html").write_text("<div id=root></div>")
    environ = _environ(tmp_path, CRP_ALLOWED_WEB_ORIGINS="", CRP_WEB_STATIC_DIR=str(web))
    env, _ = hosted_env(environ, REPO)
    settings = settings_from_env(env)
    assert settings.allowed_web_origins == ("https://ai-code-reviewer-api.onrender.com",)
    assert settings.web_static_dir == web
    missing = hosted_env(_environ(tmp_path, CRP_WEB_STATIC_DIR=str(tmp_path / "absent")), REPO)[0]
    assert "CRP_WEB_STATIC_DIR" not in missing  # no UI build: API only, nothing half-served


def test_lite_profile_uses_postgres_artifacts_and_small_resources(tmp_path: Path) -> None:
    env, _ = hosted_env(_environ(tmp_path, CRP_PROFILE="lite", CRP_ESLINT_HEAP_MB="320"), REPO)
    settings = settings_from_env(env)
    assert settings.artifact_backend.value == "postgres"
    assert settings.pmd_java_heap == "192m" and settings.opengrep_jobs == 1
    assert settings.eslint_heap_mb == 320  # explicit variables override the lite defaults
    assert settings.intake_max_upload_bytes == 52428800  # (set explicitly in _environ)
    assert env["CRP_TRIVY_DB_AUTO_REFRESH"] == "1"
    standard, _ = hosted_env(_environ(tmp_path), REPO)
    assert settings_from_env(standard).artifact_backend.value == "filesystem"


def test_secrets_key_and_github_settings_reach_the_services(tmp_path: Path) -> None:
    """Render's CRP_SECRETS_KEY (own AI keys, ADR 0026) and CRP_GITHUB_* must reach the API and
    worker: child processes only get what hosted_env returns."""
    secret = "s" * 44
    environ = _environ(tmp_path, CRP_SECRETS_KEY=secret, CRP_GITHUB_APP_ID="12345")
    env, data = hosted_env(environ, REPO)
    key_file = data / "secrets" / "secrets-key"
    assert key_file.read_text().strip() == secret
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert "CRP_SECRETS_KEY" not in env and secret not in env.values()  # a file, like the token
    settings = settings_from_env(env)
    assert secret_box(settings) is not None
    assert settings.github_app_id == 12345
    without, _ = hosted_env(_environ(tmp_path / "other"), REPO)
    assert "CRP_SECRETS_KEY_FILE" not in without
    assert secret_box(settings_from_env(without)) is None  # Settings explains what to set


def _unreachable() -> OperationalError:
    cause = RuntimeError(
        "failed to resolve host 'dpg-gone-a': [Errno -2] Name or service not known\nmore"
    )
    return OperationalError("SELECT 1", {}, cause)


def test_an_unreachable_database_is_retried_then_explained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env, _ = hosted_env(_environ(tmp_path), REPO)
    settings = settings_from_env(env)
    calls: list[int] = []
    waits: list[float] = []

    def failing(_: Settings) -> tuple[str | None, LocalIdentity]:
        calls.append(1)
        raise _unreachable()

    with pytest.raises(InfraError) as info:
        migrate_database(settings, attempts=3, wait=7, sleep=waits.append, migrate=failing)
    message = str(info.value)
    assert len(calls) == 3 and waits == [7, 7]
    assert "dpg-internal" in message and "Name or service not known" in message
    assert "30 days" in message and "Manual sync" in message
    assert "user:pw" not in message and ":pw@" not in message  # never the password
    assert info.value.__cause__ is None  # no traceback chain in the platform log
    assert "retrying in 7 s (1/3)" in capsys.readouterr().err


def test_a_database_that_comes_up_during_the_retries_is_used(tmp_path: Path) -> None:
    env, _ = hosted_env(_environ(tmp_path), REPO)
    settings = settings_from_env(env)
    outcomes: list[Exception | None] = [_unreachable(), None]

    def flaky(_: Settings) -> tuple[str | None, LocalIdentity]:
        outcome = outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return "0017", LocalIdentity(uuid.uuid4(), uuid.uuid4())

    assert (
        migrate_database(settings, attempts=3, wait=0, sleep=lambda _: None, migrate=flaky)
        == "0017"
    )


def test_azure_devops_settings_reach_the_hosted_service(tmp_path: Path) -> None:
    env, _ = hosted_env(
        _environ(tmp_path, CRP_AZURE_DEVOPS_SERVER_HOSTS="devops.example.com"), REPO
    )
    assert settings_from_env(env).azure_devops_server_hosts == ("devops.example.com",)
