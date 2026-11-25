"""Interactive, account-information-only Enable Banking commands."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from .enable_banking import EnableBankingClient, adapt_transactions, load_session, save_session, _private_dir

REDIRECT = "https://localhost:8765/callback"
BANK = {"name": "SEB", "country": "SE"}


def jwt(app_id: str, key: Path) -> str:
    if not app_id or not key.is_absolute():
        raise ValueError("BANKING_CONFIGURATION_INVALID")
    info = key.lstat()
    # An administrator-owned, group-readable PEM is allowed. No group writes
    # or other-user permissions; the service account needs only read access.
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o027:
        raise ValueError("BANKING_KEY_NOT_PRIVATE")
    def enc(value):
        return base64.urlsafe_b64encode(value).rstrip(b"=")
    now = int(time.time())
    parts = [{"typ": "JWT", "alg": "RS256", "kid": app_id},
             {"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 300}]
    message = b".".join(enc(json.dumps(part, separators=(",", ":")).encode()) for part in parts)
    try:
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(key), "-passin", "pass:"],
            input=message, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("BANKING_SIGNING_FAILED") from None
    return (message + b"." + enc(signature)).decode("ascii")


class Callback:
    def __init__(self):
        self.state = secrets.token_urlsafe(32)
        self.deadline = time.monotonic() + 900
        self.used = False

    def take(self, url: str) -> str:
        if self.used or time.monotonic() > self.deadline:
            raise ValueError("BANKING_CALLBACK_EXPIRED_OR_USED")
        self.used = True
        if len(url) > 16384:
            raise ValueError("BANKING_CALLBACK_INVALID")
        u = urlsplit(url)
        if (u.scheme, u.netloc, u.path) != ("https", "localhost:8765", "/callback") or u.fragment:
            raise ValueError("BANKING_CALLBACK_INVALID")
        q = parse_qs(u.query, keep_blank_values=True, max_num_fields=20)
        if "error" in q or len(q.get("state", [])) != 1 or len(q.get("code", [])) != 1:
            raise ValueError("BANKING_CALLBACK_INVALID")
        if not secrets.compare_digest(q["state"][0].encode(), self.state.encode()) or not q["code"][0]:
            raise ValueError("BANKING_CALLBACK_INVALID")
        return q["code"][0]


def _expiry(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("BANKING_EXPIRY_INVALID")
    return result


def _uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("BANKING_IDENTIFIER_INVALID")
    return value


def _hashes(account):
    primary = account.get("identification_hash")
    extra = account.get("identification_hashes", [])
    if not isinstance(primary, str) or not primary or not isinstance(extra, list):
        raise ValueError("BANKING_IDENTITY_MISSING")
    values = [primary, *extra]
    if any(not isinstance(h, str) or not h or len(h) > 2048 for h in values):
        raise ValueError("BANKING_IDENTITY_INVALID")
    return sorted(set(values))


def normalize_session(raw: dict, previous: dict | None = None) -> dict:
    """Retain only allowlisted session metadata and persistent account bindings."""
    if raw.get("aspsp") != BANK or raw.get("psu_type") != "personal":
        raise ValueError("BANKING_WRONG_PROVIDER")
    expiration = _expiry(raw["access"]["valid_until"])
    if expiration <= datetime.now(timezone.utc):
        raise ValueError("BANKING_SESSION_EXPIRED")
    session_id = _uuid(raw["session_id"])
    bindings = []
    for old in (previous or {}).get("bindings", []):
        bindings.append({"alias": old["alias"], "hashes": list(old["hashes"]),
                         "kind": old["kind"], "currency": old["currency"]})
    accounts = []
    active_aliases = set()
    active_uids = set()
    for item in raw["accounts"]:
        kind = {"CACC": "bank", "CARD": "card"}.get(item.get("cash_account_type"))
        currency = item.get("currency")
        if kind is None or currency != "SEK":
            continue
        uid = _uuid(item["uid"])
        hashes = _hashes(item)
        matched = [b for b in bindings if set(hashes).intersection(b["hashes"])]
        if len(matched) > 1:
            raise ValueError("BANKING_ACCOUNT_AMBIGUOUS")
        if matched:
            binding = matched[0]
            if (binding["kind"], binding["currency"]) != (kind, currency):
                raise ValueError("BANKING_ACCOUNT_CONFLICT")
            binding["hashes"] = sorted(set(binding["hashes"]).union(hashes))
        else:
            # Provider identity, not session UID or account-list position.
            # Keep pseudonymous aliases in the private DB, never in Git or logs.
            suffix = hashlib.sha256(item["identification_hash"].encode()).hexdigest()[:32]
            alias = "seb-" + kind + "-" + suffix
            if any(b["alias"] == alias for b in bindings):
                raise ValueError("BANKING_ACCOUNT_CONFLICT")
            binding = {"alias": alias, "hashes": hashes, "kind": kind, "currency": currency}
            bindings.append(binding)
        if binding["alias"] in active_aliases or uid in active_uids:
            raise ValueError("BANKING_ACCOUNT_AMBIGUOUS")
        active_aliases.add(binding["alias"])
        active_uids.add(uid)
        accounts.append({"uid": uid, "alias": binding["alias"], "kind": kind, "currency": currency})
    if not accounts:
        raise ValueError("BANKING_NO_SUPPORTED_ACCOUNTS")
    return {"session_id": session_id, "valid_until": expiration.isoformat(),
            "accounts": accounts, "bindings": bindings}


def fetch_batches(client, session, start=None, end=None):
    if _expiry(session["valid_until"]) <= datetime.now(timezone.utc):
        raise ValueError("BANKING_SESSION_EXPIRED")
    result = []
    for account in session["accounts"]:
        rows = client.transactions(account, date_from=start, date_to=end)
        payload = adapt_transactions(rows, alias=account["alias"], kind=account["kind"], currency=account["currency"])
        if not isinstance(payload["transactions"], list):
            raise ValueError("BANKING_INVALID_BATCH")
        dates = sorted(r["booked_on"] for r in payload["transactions"])
        report = {"kind": account["kind"], "currency": account["currency"], "fetched": len(rows),
                  "accepted": len(dates), "skipped_or_duplicate": len(rows) - len(dates),
                  "oldest": dates[0] if dates else None, "newest": dates[-1] if dates else None,
                  "event_counts": dict(Counter(r["type"] for r in payload["transactions"]))}
        result.append((payload, report))
    return result


def _parser():
    p = argparse.ArgumentParser(description="Private local read-only bank integration")
    p.add_argument("--key", type=Path, default=os.environ.get("ENABLE_BANKING_KEY_FILE"))
    commands = p.add_subparsers(dest="command", required=True)
    connect = commands.add_parser("connect")
    connect.add_argument("--days", type=int, default=10, choices=range(1, 181), metavar="1-180")
    commands.add_parser("status")
    fetch = commands.add_parser("fetch")
    fetch.add_argument("--from", dest="start", type=date.fromisoformat)
    fetch.add_argument("--to", dest="end", type=date.fromisoformat)
    fetch.add_argument("--commit", action="store_true", help="Import mapped booked transactions into the local DB")
    report = commands.add_parser("report")
    report.add_argument("month", help="YYYY-MM")
    return p


def main(argv=None):
    from .config import Settings, _private_path
    from .database import create_database
    from .spending import import_booked, monthly_spending
    args = _parser().parse_args(argv)
    client = database = None
    try:
        settings = Settings.from_env()
        settings.prepare_runtime()
        directory = _private_path(settings.data_dir / "enable-banking", settings.code_roots)
        if directory != settings.data_dir / "enable-banking":
            raise ValueError("BANKING_SESSION_DIRECTORY_INVALID")
        _private_dir(directory)
        # Serializes connects, renewals and imports in the one private installation.
        fd = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.command == "report":
                month = date.fromisoformat(args.month + "-01")
                database = create_database(settings)
                totals = Counter()
                for row in monthly_spending(database, month.year, month.month):
                    totals[(row["currency"], row["category"] or "Oklassificerat")] -= row["amount_minor"]
                print(json.dumps([{"currency": c, "category": k, "net_expense_minor": v}
                                  for (c, k), v in sorted(totals.items())], ensure_ascii=False))
                return 0
            try:
                session = load_session(directory)
            except FileNotFoundError:
                session = None
            if args.command == "status":
                print(json.dumps({"connected": session is not None and _expiry(session["valid_until"]) > datetime.now(timezone.utc),
                                  "valid_until": session["valid_until"] if session else None,
                                  "accounts": dict(Counter(a["kind"] for a in session["accounts"])) if session else {}}))
                return 0
            if args.key is None:
                raise ValueError("BANKING_KEY_MISSING")
            app_id = os.environ.get("ENABLE_BANKING_APPLICATION_ID")
            if not app_id:
                if not sys.stdin.isatty():
                    raise ValueError("BANKING_TERMINAL_REQUIRED")
                app_id = getpass.getpass("Application ID: ").strip()
            client = EnableBankingClient(lambda: jwt(app_id, args.key))
            if args.command == "connect":
                if not sys.stdin.isatty():
                    raise ValueError("BANKING_TERMINAL_REQUIRED")
                callback = Callback()
                raw = client.start_authorization({
                    "access": {"valid_until": (datetime.now(timezone.utc) + timedelta(days=args.days)).isoformat(),
                               "transactions": True, "balances": False},
                    "aspsp": BANK, "state": callback.state, "redirect_url": REDIRECT,
                    "psu_type": "personal", "language": "sv",
                })
                url = urlsplit(raw["url"])
                if url.scheme != "https" or url.netloc != "auth.enablebanking.com" or url.fragment:
                    raise ValueError("BANKING_AUTH_URL_INVALID")
                print("Open this link locally (do not share or log it):")
                print(raw["url"], flush=True)
                code = callback.take(getpass.getpass("Paste callback URL: "))
                session = normalize_session(client.exchange_code(code), session)
                save_session(directory, session)
                print(json.dumps({"result": "BANKING_CONNECTED", "accounts": len(session["accounts"]),
                                  "valid_until": session["valid_until"]}))
                return 0
            if session is None:
                raise ValueError("BANKING_CONNECT_REQUIRED")
            if args.start and args.end and args.start > args.end:
                raise ValueError("BANKING_DATE_RANGE_INVALID")
            batches = fetch_batches(client, session, args.start, args.end)
            if args.commit:
                database = create_database(settings)
            for payload, report in batches:
                if args.commit:
                    report["import"] = import_booked(database, payload)
                print(json.dumps(report), flush=True)
            print("BANKING_IMPORT_DONE" if args.commit else "BANKING_PREVIEW_DONE")
            return 0
    except KeyboardInterrupt:
        print("BANKING_CANCELLED", file=sys.stderr)
        return 1
    except Exception as exc:
        # Never print provider bodies, paths, SQL, account identities or tokens.
        code = str(exc)
        if not re.fullmatch(r"(?:BANKING|ENABLE_BANKING|SESSION|CONFIG|DATABASE)_[A-Z0-9_]+", code):
            code = "BANKING_COMMAND_FAILED"
        print(code, file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
        if database is not None:
            database.close()


if __name__ == "__main__":
    raise SystemExit(main())
