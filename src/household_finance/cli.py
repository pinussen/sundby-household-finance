"""Local setup and reviewed imports. No command talks to a bank."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from sqlalchemy import func, select, text

from .auth import AuthError, WebSettings, set_password
from .config import ConfigurationError, Settings, _check_private_file, _private_path
from .database import DatabaseError, create_database
from .import_schema import ImportError as ImportFailure
from .import_models import CollectionObservation, ImportPreview, RecordObservation
from .import_service import commit_import, preview_import
from .migrations import upgrade_database
from .models import Account, BalanceSnapshot


def _parser():
    parser = argparse.ArgumentParser(description="Private household finance panel")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("db-upgrade")
    commands.add_parser("db-check")
    demo = commands.add_parser("demo-init")
    demo.add_argument("--without-balance", action="store_true")
    account = commands.add_parser("account-add")
    account.add_argument("--alias", required=True)
    user = commands.add_parser("user-set")
    user.add_argument("username")
    preview = commands.add_parser("import-preview")
    preview.add_argument("file", type=Path)
    preview.add_argument("--account", required=True)
    preview.add_argument("--confirm-account-mapping", action="store_true")
    commit = commands.add_parser("import-commit")
    commit.add_argument("preview_id")
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    return parser


def _save_preview(settings, preview):
    directory = _private_path(settings.data_dir / "previews", settings.code_roots)
    if not directory.is_relative_to(settings.data_dir):
        raise ConfigurationError("CONFIG_PREVIEW_OUTSIDE_DATA_DIR")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json", dir=directory, delete=False) as file:
        os.chmod(file.name, 0o600)
        json.dump(preview, file, ensure_ascii=False, indent=2, default=str)
        return file.name


def _demo_init(database, *, without_balance=False):
    # Only the bundled independently invented fixture can bypass manual review.
    raw = files("household_finance").joinpath("demo/household-demo.json").read_bytes()
    payload = json.loads(raw)
    if payload.get("data_classification") != "synthetic":
        raise ImportFailure("DEMO_CLASSIFICATION_REQUIRED")
    if without_balance:
        payload["batch_id"] += "-without-balance"
        payload["collections"] = [item for item in payload["collections"] if item["view_type"] != "balances"]
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    with database.session() as session:
        if session.scalar(select(func.count()).select_from(BalanceSnapshot)):
            raise ImportFailure("DEMO_REQUIRES_EMPTY_DATABASE")
        for model in (RecordObservation, CollectionObservation):
            if any(row.get("data_classification") != "synthetic"
                   for row in session.scalars(select(model.data))):
                raise ImportFailure("DEMO_REQUIRES_EMPTY_DATABASE")
        if without_balance and any(row.get("record_type") == "balance"
                                   for row in session.scalars(select(RecordObservation.data))):
            raise ImportFailure("DEMO_WITHOUT_BALANCE_REQUIRES_NEW_DATABASE")
        if any(payload.get("data_classification") != "synthetic"
               for payload in session.scalars(select(ImportPreview.payload))):
            raise ImportFailure("DEMO_REQUIRES_EMPTY_DATABASE")
        count = session.scalar(select(func.count()).select_from(Account))
        account = session.scalar(select(Account).where(Account.alias == "demo-account"))
        if count and (count != 1 or account is None or account.bank != "synthetic"):
            raise ImportFailure("DEMO_REQUIRES_EMPTY_DATABASE")
        if account is None:
            account = Account(alias="demo-account", bank="synthetic")
            session.add(account)
            session.flush()
        account_id = account.id
    preview = preview_import(database, raw, account_id, "local-admin", confirm_account_mapping=True)
    receipt = commit_import(database, preview["preview_id"], "local-admin")
    return {"result": "DEMO_READY", "account_id": account_id,
            "as_of": "2030-11-21", "replayed": receipt["replayed"],
            "view_mode": "payments_only" if without_balance else "balance"}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    database = None
    result = 0
    try:
        settings = Settings.from_env()
        if args.command == "user-set":
            password = getpass.getpass("Nytt lösenord (minst 12 tecken): ")
            if password != getpass.getpass("Upprepa lösenordet: "):
                raise AuthError("AUTH_PASSWORD_MISMATCH")
            set_password(settings, args.username, password)
            print("USER_SAVED")
            return 0
        database = create_database(settings)
        if args.command == "db-upgrade":
            upgrade_database(database)
            print("DATABASE_SCHEMA_READY")
        elif args.command == "db-check":
            with database.session() as session:
                session.execute(text("SELECT 1"))
            print("DATABASE_CONNECTION_OK")
        elif args.command == "account-add":
            with database.session() as session:
                account = Account(alias=args.alias)
                session.add(account)
                session.flush()
                account_id = account.id
            print(json.dumps({"result": "ACCOUNT_CREATED", "account_id": account_id}))
        elif args.command == "demo-init":
            upgrade_database(database)
            print(json.dumps(_demo_init(database, without_balance=args.without_balance)))
        elif args.command == "import-preview":
            path = _private_path(args.file.absolute(), settings.code_roots)
            _check_private_file(path)
            if path.stat().st_size > 2 * 1024 * 1024:
                raise ImportFailure("IMPORT_TOO_LARGE")
            preview = preview_import(database, path.read_bytes(), args.account, "local-admin",
                                     confirm_account_mapping=args.confirm_account_mapping)
            review_file = _save_preview(settings, preview)
            print(json.dumps({"preview_id": preview["preview_id"], "review_file": review_file,
                              "counts": preview["counts"], "warnings": preview["warnings"]}))
        elif args.command == "import-commit":
            receipt = commit_import(database, args.preview_id, "local-admin")
            print(json.dumps(receipt, ensure_ascii=False, default=str))
        else:
            from .web import create_app
            import uvicorn
            web_settings = WebSettings.from_env(settings)
            if args.host not in {"127.0.0.1", "localhost", "::1"} and not web_settings.secure_cookie:
                raise ConfigurationError("CONFIG_REMOTE_ACCESS_REQUIRES_HTTPS")
            if not 1 <= args.port <= 65535:
                raise ConfigurationError("CONFIG_PORT_INVALID")
            app = create_app(settings, database=database)
            uvicorn.run(app, host=args.host, port=args.port, access_log=False,
                        log_level="warning", workers=1)
    except (ConfigurationError, DatabaseError, AuthError, ImportFailure) as error:
        print(str(error), file=sys.stderr)
        result = 1
    except Exception:
        print("APPLICATION_COMMAND_FAILED", file=sys.stderr)
        result = 1
    finally:
        if database is not None:
            try:
                database.close()
            except DatabaseError as error:
                print(str(error), file=sys.stderr)
                result = 1
    return result


if __name__ == "__main__":
    raise SystemExit(main())
