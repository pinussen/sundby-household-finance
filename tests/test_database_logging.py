"""Successful reads and driver failures must not turn DEBUG into a data export."""

from contextlib import ExitStack, contextmanager
from importlib.resources import files
from io import StringIO
import json
import logging
import traceback

import pytest
from sqlalchemy import create_engine, select, text

from household_finance.database import DatabaseError, create_database
from household_finance.import_service import commit_import, load_account_data, preview_import
from household_finance.models import Account


@contextmanager
def _debug_output(database, caplog, capsys, *, echo=False):
    """Exercise root capture, concrete handlers and SQLAlchemy's echo output."""
    engine = database.engine
    engine_logger = logging.getLogger(engine.logger.name)
    pool_logger = logging.getLogger(engine.pool.logger.name)
    concrete = {engine_logger, pool_logger}
    original_handlers = {logger: list(logger.handlers) for logger in concrete}
    original_echo, original_pool_echo = engine.echo, engine.pool.echo
    direct = StringIO()
    handler = logging.StreamHandler(direct)
    output = []
    try:
        with ExitStack() as stack:
            for name in (None, "sqlalchemy", "sqlalchemy.engine", "sqlalchemy.pool",
                         engine_logger.name, pool_logger.name):
                stack.enter_context(caplog.at_level(logging.DEBUG, logger=name))
            if echo:
                # Set this before adding our handler so the default stdout
                # handler, where created, is also included in the check.
                engine.echo = "debug"
                engine.pool.echo = "debug"
            for logger in concrete:
                logger.addHandler(handler)
            yield output
            captured = capsys.readouterr()
            output.append(caplog.text + direct.getvalue() + captured.out + captured.err)
    finally:
        engine.echo, engine.pool.echo = original_echo, original_pool_echo
        for logger, handlers in original_handlers.items():
            for added in set(logger.handlers) - set(handlers):
                logger.removeHandler(added)
                added.close()
        handler.close()


@pytest.mark.parametrize("echo", [False, True])
def test_debug_reads_and_reviewed_json_do_not_leak(storage, caplog, capsys, echo):
    database, _ = storage
    account_marker = "SYNTHETIC-ACCOUNT-ROW-PRIVATE"
    json_marker = "SYNTHETIC-IMPORT-JSON-PRIVATE"
    scalar_marker = "SYNTHETIC-SELECT-RESULT-PRIVATE"
    control_marker = "SYNTHETIC-UNRELATED-ENGINE-CONTROL"
    app_marker = "SYNTHETIC-APP-DEBUG-CONTROL"
    with _debug_output(database, caplog, capsys, echo=echo) as output:
        with database.session() as session:
            account = Account(alias=account_marker)
            session.add(account)
        payload = json.loads(files("household_finance").joinpath("demo/household-demo.json").read_text())
        payload["source_user_alias"] = json_marker
        for collection in payload["collections"]:
            for record in collection["records"]:
                if record["record_type"] == "invoice":
                    record["counterparty"] = json_marker
        preview = preview_import(database, payload, account.id, "synthetic-reviewer",
                                 confirm_account_mapping=True)
        commit_import(database, preview["preview_id"], "synthetic-reviewer")
        imported = load_account_data(database, account.id)
        assert any(row.get("counterparty") == json_marker for row in imported["records"])
        with database.session() as session:
            assert session.scalar(select(Account.alias)) == account_marker
            assert session.scalar(text("SELECT :value"), {"value": scalar_marker}) == scalar_marker

        # A control engine uses only an invented scalar in memory. Its logs
        # prove that the application's protection does not mute all SQLAlchemy.
        control = create_engine("sqlite://", logging_name="synthetic_control", hide_parameters=True)
        try:
            with control.connect() as connection:
                assert connection.scalar(text("SELECT :value"), {"value": control_marker}) == control_marker
        finally:
            control.dispose()
        logging.getLogger("household_finance.test_logging").debug(app_marker)
    assert len(output) == 1
    assert control_marker in output[0] and app_marker in output[0]
    assert all(marker not in output[0] for marker in (account_marker, json_marker, scalar_marker))


def test_debug_protection_survives_pool_disposal_and_engine_reopening(storage, caplog, capsys):
    database, settings = storage
    marker = "SYNTHETIC-REOPENED-ROW-PRIVATE"
    with database.session() as session:
        account = Account(alias=marker)
        session.add(account)
    with _debug_output(database, caplog, capsys, echo=True) as output:
        database.close()
        with database.session() as session:
            assert session.scalar(select(Account.alias)) == marker
        reopened = create_database(settings)
        try:
            with reopened.session() as session:
                assert session.scalar(select(Account.alias)) == marker
        finally:
            reopened.close()
    assert marker not in output[0]


def test_pool_exception_logs_and_public_errors_do_not_leak(storage, caplog, capsys, monkeypatch):
    database, _ = storage
    close_marker = "SYNTHETIC-POOL-CLOSE-DETAIL-PRIVATE"
    connect_marker = "SYNTHETIC-POOL-CONNECT-DETAIL-PRIVATE"
    dialect = database.engine.dialect
    original_close = dialect.do_close
    failures = []

    def fail_close(connection):
        original_close(connection)
        failures.append("close")
        raise dialect.dbapi.OperationalError(close_marker)

    def fail_connect(*args, **kwargs):
        failures.append("connect")
        raise dialect.dbapi.OperationalError(connect_marker)

    with _debug_output(database, caplog, capsys, echo=True) as output:
        with database.session() as session:
            assert session.scalar(text("SELECT 1")) == 1
        with monkeypatch.context() as patch:
            patch.setattr(dialect, "do_close", fail_close)
            # Pool disposal catches this actual close failure and attempts an
            # ERROR log with exc_info, independently of normal row logging.
            database.close()
        with monkeypatch.context() as patch:
            patch.setattr(dialect, "connect", fail_connect)
            with pytest.raises(DatabaseError, match="^DATABASE_OPERATION_FAILED$") as caught:
                with database.session() as session:
                    session.scalar(text("SELECT 1"))
        public_traceback = "".join(traceback.format_exception(caught.value))
    assert failures == ["close", "connect"]
    assert close_marker not in output[0]
    assert connect_marker not in output[0] + public_traceback
