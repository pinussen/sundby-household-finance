"""Privacy boundaries and backend selection, using entirely invented settings."""

import stat
from pathlib import Path

import pytest

from household_finance.cli import main
from household_finance.config import ConfigurationError, Settings


def test_local_default_creates_private_storage_outside_code(tmp_path):
    data_dir = tmp_path / "private"
    settings = Settings.from_env({"HOUSEHOLD_FINANCE_DATA_DIR": str(data_dir)})
    settings.prepare_runtime()
    settings.prepare_runtime()  # Existing private data is accepted, never erased.
    database = Path(settings.database_url.database)
    assert settings.backend == "sqlite"
    assert database == data_dir / "finance.sqlite3"
    assert stat.S_IMODE(data_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(database.stat().st_mode) == 0o600


def test_postgres_selection_never_creates_a_local_database(tmp_path):
    settings = Settings.from_env({
        "HOUSEHOLD_FINANCE_DATA_DIR": str(tmp_path / "private"),
        "HOUSEHOLD_FINANCE_DATABASE_URL":
            "postgresql://demo_role:synthetic-secret@db.example.invalid/demo_db"
            "?sslmode=verify-full",
    })
    settings.prepare_runtime()
    assert settings.database_url.drivername == "postgresql+psycopg"
    assert settings.database_url.query["sslmode"] == "verify-full"
    assert list(settings.data_dir.iterdir()) == []
    assert "synthetic-secret" not in repr(settings)
    assert "example.invalid" not in repr(settings)


@pytest.mark.parametrize("url", [
    "", "not-a-url-with-synthetic-secret", "mysql://demo/demo",
    "sqlite://", "sqlite:///:memory:", "sqlite:///relative.sqlite3",
    "sqlite:////tmp/demo.sqlite3?uri=true", "postgresql:///missing_user",
])
def test_invalid_urls_fail_without_echoing_inputs(tmp_path, url):
    with pytest.raises(ConfigurationError) as raised:
        Settings.from_env({
            "HOUSEHOLD_FINANCE_DATA_DIR": str(tmp_path / "private"),
            "HOUSEHOLD_FINANCE_DATABASE_URL": url,
        })
    assert "synthetic-secret" not in str(raised.value)
    assert str(raised.value).startswith("CONFIG_")


def test_code_paths_and_symlinks_into_checkout_are_rejected(tmp_path):
    checkout = tmp_path / "code"
    checkout.mkdir()
    link = tmp_path / "private-link"
    link.symlink_to(checkout, target_is_directory=True)
    for data_path in [checkout, checkout / "data", link / "data"]:
        with pytest.raises(ConfigurationError, match="CONFIG_PATH_OVERLAPS_CODE"):
            Settings.from_env(
                {"HOUSEHOLD_FINANCE_DATA_DIR": str(data_path)}, code_root=checkout
            )
    assert list(checkout.iterdir()) == []


def test_sqlite_cannot_escape_private_directory(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ConfigurationError, match="CONFIG_SQLITE_MUST_USE_DATA_DIR"):
        Settings.from_env({
            "HOUSEHOLD_FINANCE_DATA_DIR": str(private),
            "HOUSEHOLD_FINANCE_DATABASE_URL":
                "sqlite:///" + str(private / "escape" / "demo.sqlite3"),
        })
    assert list(outside.iterdir()) == []


def test_private_secret_file_and_ambiguous_configuration(tmp_path):
    url_file = tmp_path / "database-url"
    url_file.write_text("postgresql://demo:synthetic-secret@db.example.invalid/demo\n")
    url_file.chmod(0o600)
    env = {
        "HOUSEHOLD_FINANCE_DATA_DIR": str(tmp_path / "private"),
        "HOUSEHOLD_FINANCE_DATABASE_URL_FILE": str(url_file),
    }
    assert Settings.from_env(env).backend == "postgresql"
    with pytest.raises(ConfigurationError, match="CONFIG_DATABASE_URL_AMBIGUOUS"):
        Settings.from_env({**env, "HOUSEHOLD_FINANCE_DATABASE_URL": "postgresql://demo/db"})
    url_file.chmod(0o644)
    with pytest.raises(ConfigurationError, match="CONFIG_FILE_MUST_BE_PRIVATE"):
        Settings.from_env(env)


def test_existing_public_directory_or_database_is_not_silently_chmodded(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o755)
    private.chmod(0o755)  # Test the unsafe mode regardless of the runner's umask.
    settings = Settings.from_env({"HOUSEHOLD_FINANCE_DATA_DIR": str(private)})
    with pytest.raises(ConfigurationError, match="CONFIG_DATA_DIR_MUST_BE_PRIVATE"):
        settings.prepare_runtime()
    assert stat.S_IMODE(private.stat().st_mode) == 0o755
    private.chmod(0o700)
    database = private / "finance.sqlite3"
    database.write_text("synthetic marker")
    database.chmod(0o644)
    with pytest.raises(ConfigurationError, match="CONFIG_FILE_MUST_BE_PRIVATE"):
        settings.prepare_runtime()
    assert database.read_text() == "synthetic marker"


def test_cli_upgrades_explicitly_and_prints_no_private_path(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("HOUSEHOLD_FINANCE_DATABASE_URL", raising=False)
    monkeypatch.delenv("HOUSEHOLD_FINANCE_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("HOUSEHOLD_FINANCE_DATA_DIR", str(tmp_path / "private"))
    assert main(["db-upgrade"]) == 0
    assert main(["db-check"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "DATABASE_SCHEMA_READY\nDATABASE_CONNECTION_OK\n"
    assert captured.err == ""


def test_cli_unreachable_postgres_is_neutral_and_does_not_fallback(
    tmp_path, monkeypatch, capsys
):
    # Missing Unix socket avoids relying on network, DNS or a particular port.
    from sqlalchemy.engine import URL

    url = URL.create(
        "postgresql+psycopg", username="synthetic-user", password="synthetic-secret",
        database="synthetic-db", query={"host": str(tmp_path / "no-such-socket")},
    )
    private = tmp_path / "private"
    monkeypatch.delenv("HOUSEHOLD_FINANCE_DATABASE_URL_FILE", raising=False)
    monkeypatch.setenv("HOUSEHOLD_FINANCE_DATA_DIR", str(private))
    monkeypatch.setenv("HOUSEHOLD_FINANCE_DATABASE_URL", url.render_as_string(hide_password=False))
    assert main(["db-check"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err in {"DATABASE_OPERATION_FAILED\n", "DATABASE_DRIVER_UNAVAILABLE\n"}
    assert list(private.iterdir()) == []
