"""Synthetic integration tests; PostgreSQL is always a fresh private cluster."""

from __future__ import annotations

import importlib.util
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.engine import URL

from household_finance.config import Settings
from household_finance.database import create_database
from household_finance.migrations import upgrade_database


def pytest_addoption(parser):
    parser.addoption(
        "--require-postgres",
        action="store_true",
        help="Fail instead of skipping when local PostgreSQL test binaries are absent.",
    )


def _postgres_bin_dir() -> Path | None:
    configured = os.environ.get("HOUSEHOLD_FINANCE_TEST_PG_BIN")
    if configured:
        directory = Path(configured)
    elif shutil.which("initdb"):
        directory = Path(shutil.which("initdb")).parent
    elif (spec := importlib.util.find_spec("pgserver")) and spec.origin:
        # Optional developer convenience only; do not import/start its server.
        directory = Path(spec.origin).parent / "pginstall" / "bin"
    else:
        return None
    if all((directory / name).is_file() for name in ("initdb", "pg_ctl", "postgres")):
        return directory
    return None


@pytest.fixture(scope="session")
def postgres_cluster(pytestconfig):
    """Run only local binaries and never accept an external database URL.

    Only loopback TCP is enabled, with generated SCRAM passwords. The server,
    its data and logs disappear at session end. Each test gets a new database
    owned by a non-superuser; no existing database is read or modified.
    """
    binaries = _postgres_bin_dir()
    if binaries is None:
        message = "Local PostgreSQL binaries unavailable; PostgreSQL is NOT verified"
        if pytestconfig.getoption("--require-postgres"):
            pytest.fail(message)
        pytest.skip(message)

    if importlib.util.find_spec("psycopg") is None:
        if pytestconfig.getoption("--require-postgres"):
            pytest.fail("The psycopg test driver is unavailable; PostgreSQL is NOT verified")
        pytest.skip("Install the postgres extra to run PostgreSQL tests")
    import psycopg
    with tempfile.TemporaryDirectory(prefix="hf-pg-") as temporary:
        root = Path(temporary)
        data = root / "cluster"
        admin = "household_finance_test_admin"
        role = "household_finance_test_app"
        admin_password = secrets.token_urlsafe(24)
        app_password = secrets.token_urlsafe(24)
        password_file = root / "init-password"
        password_file.write_text(admin_password, encoding="utf-8")
        password_file.chmod(0o600)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        subprocess.run(
            [
                str(binaries / "initdb"), "-D", str(data), "--no-locale",
                "--encoding=UTF8", "--auth-local=reject", "--auth-host=scram-sha-256",
                "--username", admin, "--pwfile", str(password_file),
            ],
            check=True, capture_output=True, text=True,
        )
        password_file.unlink()
        options = (
            "-c listen_addresses=127.0.0.1 -c unix_socket_directories='' "
            f"-c shared_buffers=16MB -c max_connections=10 -p {port}"
        )
        started = subprocess.run(
            [str(binaries / "pg_ctl"), "-D", str(data), "-l", str(root / "server.log"),
             "-o", options, "-w", "start"],
            check=False, capture_output=True, text=True,
        )
        if started.returncode:
            pytest.fail("Synthetic PostgreSQL startup failed: " +
                        (root / "server.log").read_text(encoding="utf-8"))
        connection = {
            "host": "127.0.0.1", "port": port, "user": admin,
            "password": admin_password, "dbname": "postgres"
        }
        try:
            from psycopg import sql

            with psycopg.connect(**connection, autocommit=True) as admin_connection:
                admin_connection.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE")
                    .format(sql.Identifier(role), sql.Literal(app_password))
                )
            yield connection, role, app_password
        finally:
            subprocess.run(
                [str(binaries / "pg_ctl"), "-D", str(data), "-m", "immediate", "-w", "stop"],
                check=True, capture_output=True, text=True,
            )


@pytest.fixture(params=["sqlite", "postgresql"])
def storage(request, tmp_path):
    """The same tests run against both real engines, using the public config API."""
    environment = {"HOUSEHOLD_FINANCE_DATA_DIR": str(tmp_path / "private")}
    cleanup = None
    if request.param == "postgresql":
        connection, role, password = request.getfixturevalue("postgres_cluster")
        import psycopg
        from psycopg import sql

        name = "household_finance_test_" + uuid4().hex
        with psycopg.connect(**connection, autocommit=True) as admin_connection:
            admin_connection.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(name), sql.Identifier(role)
                )
            )
        url = URL.create(
            "postgresql+psycopg", username=role, password=password, database=name,
            host=connection["host"], port=connection["port"],
        )
        environment["HOUSEHOLD_FINANCE_DATABASE_URL"] = url.render_as_string(
            hide_password=False
        )

        def cleanup():
            with psycopg.connect(**connection, autocommit=True) as admin_connection:
                admin_connection.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
                )

    database = None
    try:
        settings = Settings.from_env(environment)
        database = create_database(settings)
        upgrade_database(database)
        yield database, settings
    finally:
        if database is not None:
            database.close()
        if cleanup is not None:
            cleanup()
