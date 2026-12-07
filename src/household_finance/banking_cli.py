"""Interactive, account-information-only Enable Banking commands."""
from __future__ import annotations

import argparse
import base64
from collections import Counter
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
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
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from .enable_banking import EnableBankingClient, adapt_balances, adapt_transactions, load_session, save_session, _private_dir

REDIRECT = "https://localhost:8765/callback"
BANK = {"name": "SEB", "country": "SE"}
BANKS = {"seb": BANK, "nordea": {"name": "Nordea", "country": "SE"}}
# Enable Banking's documented migration from tilisy to auth is ongoing.
# Accept only these exact HTTPS authorities, not arbitrary subdomains.
AUTH_AUTHORITIES = frozenset({"auth.enablebanking.com", "tilisy.enablebanking.com"})


def authorization_url(value):
    """Validate the API-supplied URL before presenting it to the user."""
    if (not isinstance(value, str) or not value or len(value) > 16384
            or "\\" in value or "#" in value
            or any(ord(char) <= 32 or ord(char) == 127 for char in value)):
        raise ValueError("BANKING_AUTH_URL_INVALID")
    try:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc not in AUTH_AUTHORITIES or url.fragment:
            raise ValueError("BANKING_AUTH_URL_INVALID")
    except ValueError:
        raise ValueError("BANKING_AUTH_URL_INVALID") from None
    return value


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


def _primary_hash(account):
    primary = account.get("identification_hash")
    if not isinstance(primary, str) or not primary.strip():
        raise ValueError("BANKING_IDENTITY_MISSING")
    if len(primary) > 2048:
        raise ValueError("BANKING_IDENTITY_INVALID")
    return primary


def _account_alias(primary, kind, bank="seb"):
    return bank + "-" + kind + "-" + hashlib.sha256(primary.encode()).hexdigest()[:32]


def _previous_binding(old, bank="seb"):
    """Recover the original primary from legacy aliases, never fuzzy match."""
    kind, currency, alias = old["kind"], old["currency"], old["alias"]
    if kind not in {"bank", "card"} or currency != "SEK":
        raise ValueError("BANKING_ACCOUNT_CONFLICT")
    if "primary_hash" in old:
        primary = _primary_hash({"identification_hash": old["primary_hash"]})
    else:
        # Legacy versions built the alias from the original primary hash
        # and subsequently accumulated other hashes. Only the exact digest
        # encoded in that alias can recover its original identity.
        hashes = old.get("hashes")
        if not isinstance(hashes, list):
            raise ValueError("BANKING_ACCOUNT_CONFLICT")
        candidates = {h for h in hashes if isinstance(h, str) and h.strip()
                      and len(h) <= 2048 and _account_alias(h, kind, bank) == alias}
        if len(candidates) != 1:
            raise ValueError("BANKING_ACCOUNT_CONFLICT")
        primary = candidates.pop()
    if _account_alias(primary, kind, bank) != alias:
        raise ValueError("BANKING_ACCOUNT_CONFLICT")
    return {"alias": alias, "primary_hash": primary, "kind": kind, "currency": currency}


def normalize_session(raw: dict, previous: dict | None = None, *, bank="seb") -> dict:
    """Retain only allowlisted session metadata and persistent account bindings."""
    if bank not in BANKS or raw.get("aspsp") != BANKS[bank] or raw.get("psu_type") != "personal":
        raise ValueError("BANKING_WRONG_PROVIDER")
    if previous and previous.get("bank", "seb") != bank:
        raise ValueError("BANKING_WRONG_PROVIDER")
    expiration = _expiry(raw["access"]["valid_until"])
    if expiration <= datetime.now(timezone.utc):
        raise ValueError("BANKING_SESSION_EXPIRED")
    session_id = _uuid(raw["session_id"])
    bindings = [_previous_binding(old, bank) for old in (previous or {}).get("bindings", [])]
    by_primary = {binding["primary_hash"]: binding for binding in bindings}
    aliases = {binding["alias"] for binding in bindings}
    if len(by_primary) != len(bindings) or len(aliases) != len(bindings):
        raise ValueError("BANKING_ACCOUNT_AMBIGUOUS")
    accounts = []
    active_aliases = set()
    active_uids = set()
    for item in raw["accounts"]:
        kind = {"CACC": "bank", "CARD": "card"}.get(item.get("cash_account_type"))
        currency = item.get("currency")
        if kind is None or currency != "SEK":
            continue
        uid = _uuid(item["uid"])
        primary = _primary_hash(item)
        # Enable Banking documents alternative hashes as non-unique.
        # Neither an alternative hash nor the session UID can establish
        # continuity with a stored account or its financial history.
        binding = by_primary.get(primary)
        if binding is not None:
            if (binding["kind"], binding["currency"]) != (kind, currency):
                raise ValueError("BANKING_ACCOUNT_CONFLICT")
        else:
            alias = _account_alias(primary, kind, bank)
            if alias in aliases:
                raise ValueError("BANKING_ACCOUNT_CONFLICT")
            binding = {"alias": alias, "primary_hash": primary, "kind": kind, "currency": currency}
            bindings.append(binding)
            by_primary[primary] = binding
            aliases.add(alias)
        if binding["alias"] in active_aliases or uid in active_uids:
            raise ValueError("BANKING_ACCOUNT_AMBIGUOUS")
        active_aliases.add(binding["alias"])
        active_uids.add(uid)
        account = {"uid": uid, "alias": binding["alias"], "kind": kind, "currency": currency}
        identifier = item.get("account_id")
        if isinstance(identifier, dict):
            other = identifier.get("other")
            raw_id = identifier.get("iban") or (other.get("identification") if isinstance(other, dict) else None)
            if isinstance(raw_id, str):
                tail = re.search(r"(\d{4})$", re.sub(r"[\s-]", "", raw_id))
                if tail:
                    account["tail"] = tail[1]
        accounts.append(account)
    if not accounts:
        raise ValueError("BANKING_NO_SUPPORTED_ACCOUNTS")
    old = previous or {}
    previous_active = {a["alias"] for a in old.get("accounts", [])}
    # A newly authorized account needs the initial history, not just the
    # overlap since a different account was last synced.
    checkpoint = old.get("last_sync_on") if active_aliases <= previous_active else None
    return {"bank": bank, "session_id": session_id, "valid_until": expiration.isoformat(),
            "accounts": accounts, "bindings": bindings,
            "balance_access": raw["access"].get("balances") is True,
            "balance_bindings": old.get("balance_bindings", {}),
            "last_sync_on": checkpoint,
            "auto_sync": old.get("auto_sync", True) is True,
            "last_sync_result": old.get("last_sync_result"),
            "retry_not_before": retry_not_before(old)}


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


def sync_window(session, today, initial_days=90, overlap_days=7):
    last = session.get("last_sync_on")
    if last is None:
        return today - timedelta(days=initial_days), today
    try:
        previous = date.fromisoformat(last)
    except (TypeError, ValueError):
        raise ValueError("BANKING_CHECKPOINT_INVALID") from None
    if previous > today:
        raise ValueError("BANKING_CHECKPOINT_INVALID")
    return previous - timedelta(days=overlap_days), today


def balance_binding(session, alias, plan_id):
    """Explicit stable account-to-plan mapping; refuse automatic remapping."""
    _uuid(plan_id)
    account = next((a for a in session["accounts"] if a["alias"] == alias), None)
    if account is None or account["kind"] != "bank":
        raise ValueError("BANKING_BALANCE_ACCOUNT_INVALID")
    mappings = dict(session.get("balance_bindings", {}))
    if (alias in mappings and mappings[alias] != plan_id
            or any(other != alias and target == plan_id for other, target in mappings.items())):
        raise ValueError("BANKING_BALANCE_BINDING_CONFLICT")
    return {**mappings, alias: plan_id}


def balance_batches(client, session, *, snapshots=None):
    mappings = session.get("balance_bindings", {})
    if not isinstance(mappings, dict) or len(set(mappings.values())) != len(mappings):
        raise ValueError("BANKING_BALANCE_BINDING_CONFLICT")
    if not mappings and (snapshots is None or session.get("balance_access") is not True):
        return []
    if session.get("balance_access") is not True:
        raise ValueError("BANKING_BALANCE_CONSENT_REQUIRED")
    accounts = {a["alias"]: a for a in session["accounts"] if a["kind"] == "bank"}
    if not set(mappings).issubset(accounts):
        raise ValueError("BANKING_BOUND_ACCOUNT_MISSING")
    result = []
    aliases=sorted(accounts) if snapshots is not None else sorted(mappings)
    for alias in aliases:
        plan=mappings.get(alias)
        if plan is not None:
            _uuid(plan)
        account = accounts[alias]
        try:
            raw = client.balances(account)
        except Exception as exc:
            # A missing optional balance must not prevent transaction
            # imports for this bank. 429 is different: respect the shared
            # bank cooldown and do not send further requests.
            if plan is not None or _error_code(exc)=="ENABLE_BANKING_HTTP_429":
                raise
            continue
        observed = datetime.now(timezone.utc)
        rows = adapt_balances(raw, alias=alias, currency=account["currency"], observed_at=observed)
        if not rows:
            if plan is not None:
                raise ValueError("BANKING_NO_SUPPORTED_BALANCES")
            continue
        if snapshots is not None:
            snapshots.extend((alias,row) for row in rows)
        if plan is None:
            continue
        timestamp = observed.isoformat()
        result.append((plan, {
            "schema_version":"1", "batch_id":"enable-banking-"+str(uuid4()),
            "source":"enable-banking-"+session.get("bank","seb"), "source_user_alias":"local-enable-banking",
            "captured_at":timestamp, "parser_version":"enable-banking-balance-v1",
            "data_classification":"private", "collections":[{
                "view_type":"balances", "observed_at":timestamp,
                "scope":{"source_account_alias":alias},
                "coverage":{"state":"partial", "rows_observed":len(rows),
                            "displayed_total":None, "pagination_state":"unknown",
                            "reason":"Supported explicitly typed balances returned by account-information API."},
                "records":rows}]}))
    return result


def retry_not_before(session):
    """Recognize legacy recorded 429s too; never extend a pause on a skipped run."""
    stored=session.get("retry_not_before")
    result=session.get("last_sync_result") or {}
    if not stored and result.get("error")=="ENABLE_BANKING_HTTP_429" and result.get("at"):
        try:
            stored=(_expiry(result["at"])+timedelta(hours=6)).isoformat()
        except (ValueError,TypeError):
            return None
    if stored:
        try:
            return _expiry(stored).isoformat()
        except (ValueError,TypeError):
            raise ValueError("BANKING_RETRY_TIME_INVALID") from None
    return None


def retry_active(session,now=None):
    until=retry_not_before(session)
    return until if until and _expiry(until)>(now or datetime.now(timezone.utc)) else None


def _retry_deadline(exc,now):
    # A cautious default when a bank does not specify Retry-After.
    deadline=now+timedelta(hours=6)
    header=getattr(exc,"retry_after",None)
    if isinstance(header,str) and len(header)<=128:
        try:
            if re.fullmatch(r"[0-9]{1,9}",header.strip()):
                candidate=now+timedelta(seconds=int(header))
            else:
                candidate=parsedate_to_datetime(header)
                if candidate.tzinfo is None:
                    candidate=candidate.replace(tzinfo=timezone.utc)
            deadline=max(deadline,candidate.astimezone(timezone.utc))
        except (ValueError,TypeError,OverflowError):
            pass
    return deadline.isoformat()


def record_bank_failure(directory,session,exc):
    now=datetime.now(timezone.utc)
    code=_error_code(exc)
    result={"error":code,"at":now.isoformat()}
    updated={**session,"last_sync_result":result}
    if code=="ENABLE_BANKING_HTTP_429":
        until=_retry_deadline(exc,now)
        updated["retry_not_before"]=until
        result["retry_not_before"]=until
    save_session(directory,updated)
    return result


@contextmanager
def account_read_guard(directory,session):
    if retry_active(session):
        raise ValueError("BANKING_RATE_LIMIT_PAUSED")
    try:
        yield
    except Exception as exc:
        if _error_code(exc)=="ENABLE_BANKING_HTTP_429":
            record_bank_failure(directory,session,exc)
        raise


def sync_one(client,database,directory,session,**kwargs):
    until=retry_active(session)
    if until:
        return {"result":"BANKING_SYNC_DEFERRED","retry_not_before":until}
    try:
        return run_sync(client,database,directory,session,**kwargs)
    except Exception as exc:
        failure=record_bank_failure(directory,session,exc)
        return {k:v for k,v in failure.items() if k!="at"}


def run_sync(client, database, directory, session, *, initial_days=90, overlap_days=7):
    from .import_service import preview_import, commit_import
    from .spending import import_booked
    from .models import Account
    if retry_active(session):
        raise ValueError("BANKING_RATE_LIMIT_PAUSED")
    today = datetime.now(ZoneInfo("Europe/Stockholm")).date()
    start, end = sync_window(session, today, initial_days, overlap_days)
    transactions = fetch_batches(client, session, start, end)
    snapshots=[]
    balances = balance_batches(client, session, snapshots=snapshots)
    # Validate all destination plans before writing any balances.
    with database.session() as db:
        if any(db.get(Account, plan) is None for plan, _ in balances):
            raise ValueError("BANKING_BALANCE_PLAN_MISSING")
        from .plan_admin import is_archived
        if any(is_archived(db,plan) for plan,_ in balances):
            raise ValueError("BANKING_PLAN_ARCHIVED")
    reports = Counter()
    for payload, report in transactions:
        reports.update(import_booked(database, payload))
        reports["accepted"] += report["accepted"]
        reports["skipped_or_duplicate"] += report["skipped_or_duplicate"]
    for plan, payload in balances:
        preview = preview_import(database, payload, plan, "local-enable-banking", confirm_account_mapping=True)
        receipt = commit_import(database, preview["preview_id"], "local-enable-banking")
        if receipt["counts"].get("conflicts", 0):
            raise ValueError("BANKING_BALANCE_IMPORT_CONFLICT")
    from .financial_history import record_sync
    record_sync(database,transactions,snapshots,start,end)
    # Atomic owner-only checkpoint; on any error the previous successful
    # checkpoint remains, so retries replay the overlap using stable IDs.
    result = {"result":"BANKING_SYNC_DONE","accounts":len(transactions),"balance_accounts":len(balances),
              "from":start.isoformat(),"to":end.isoformat(),**dict(reports)}
    save_session(directory, {**session, "last_sync_on":today.isoformat(),
                            "retry_not_before":None,
                            "last_sync_result":{**result,"at":datetime.now(timezone.utc).isoformat()}})
    return result


def bank_directory(root, bank):
    if bank not in BANKS:
        raise ValueError("BANKING_WRONG_PROVIDER")
    # Keep the existing SEB file and all aliases exactly where they are.
    return root if bank == "seb" else root / bank


def read_bank_session(root, bank):
    try:
        session = load_session(bank_directory(root, bank))
    except FileNotFoundError:
        return None
    if session.get("bank", "seb") != bank:
        raise ValueError("BANKING_WRONG_PROVIDER")
    return session


def _check_plan_bindings(sessions):
    plans = set()
    for session in sessions:
        if not session:
            continue
        for plan in session.get("balance_bindings", {}).values():
            if plan in plans:
                raise ValueError("BANKING_BALANCE_BINDING_CONFLICT")
            plans.add(plan)


def _error_code(exc):
    code = str(exc)
    return code if re.fullmatch(r"(?:BANKING|ENABLE_BANKING|SESSION|CONFIG|DATABASE)_[A-Z0-9_]+", code) else "BANKING_COMMAND_FAILED"


def run_all_banks(client, database, root, *, initial_days=90, overlap_days=7, scheduled=False):
    results = {}
    sessions = {}
    for bank in BANKS:
        try:
            session = read_bank_session(root, bank)
            if session:
                sessions[bank] = session
        except Exception as exc:
            results[bank] = {"error": _error_code(exc)}
    _check_plan_bindings(sessions.values())
    for bank, session in sessions.items():
        if scheduled and session.get("auto_sync", True) is not True:
            results[bank] = {"result":"BANKING_SYNC_SKIPPED"}
            continue
        results[bank] = sync_one(client,database,bank_directory(root,bank),session,
                                 initial_days=initial_days,overlap_days=overlap_days)
    if not results:
        raise ValueError("BANKING_CONNECT_REQUIRED")
    return {"result":"BANKING_SYNC_PARTIAL" if any("error" in r for r in results.values()) else "BANKING_SYNC_DONE",
            "banks":results}


def _parser():
    p = argparse.ArgumentParser(description="Private local read-only bank integration")
    p.add_argument("--bank", choices=tuple(BANKS), help="Bank for command (default SEB; sync without selection runs all connected banks)")
    p.add_argument("--key", type=Path, default=os.environ.get("ENABLE_BANKING_KEY_FILE"))
    commands = p.add_subparsers(dest="command", required=True)
    connect = commands.add_parser("connect")
    connect.add_argument("--days", type=int, default=10, choices=range(1, 181), metavar="1-180")
    connect.add_argument("--transactions-only", action="store_true")
    commands.add_parser("status")
    commands.add_parser("accounts")
    bind = commands.add_parser("bind-balance")
    bind.add_argument("--account", required=True)
    bind.add_argument("--plan", required=True)
    bind.add_argument("--confirm", action="store_true")
    sync = commands.add_parser("sync")
    sync.add_argument("--initial-days", type=int, choices=range(1, 366), default=90, metavar="1-365")
    sync.add_argument("--overlap-days", type=int, choices=range(1, 31), default=7, metavar="1-30")
    sync.add_argument("--manual", action="store_true", help="Run all connected banks regardless of auto-sync settings")
    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("--plan", required=True, help="Local plan alias, explicitly bound to a bank account")
    reconcile.add_argument("--days", type=int, choices=range(1, 366), default=90, metavar="1-365")
    reconcile.add_argument("--prepare", action="store_true", help="Save a private preview for a separate explicit commit")
    commit_reconcile = commands.add_parser("reconcile-commit")
    commit_reconcile.add_argument("preview_id")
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
            root = directory
            bank = args.bank or "seb"
            directory = bank_directory(root,bank)
            # All banks share the existing global lock, but never a session file.
            session = None if args.command=="sync" and args.bank is None else read_bank_session(root,bank)
            if args.command == "status":
                print(json.dumps({"connected": session is not None and _expiry(session["valid_until"]) > datetime.now(timezone.utc),
                                  "valid_until": session["valid_until"] if session else None,
                                  "accounts": dict(Counter(a["kind"] for a in session["accounts"])) if session else {},
                                  "balance_access": bool(session and session.get("balance_access")),
                                  "bound_balance_accounts": len(session.get("balance_bindings", {})) if session else 0,
                                  "last_sync_on": session.get("last_sync_on") if session else None,
                                  "retry_not_before": retry_active(session) if session else None}))
                return 0
            if args.command in {"accounts", "bind-balance"}:
                if session is None:
                    raise ValueError("BANKING_CONNECT_REQUIRED")
                if not sys.stdin.isatty():
                    raise ValueError("BANKING_TERMINAL_REQUIRED")
                if args.command == "accounts":
                    for account in session["accounts"]:
                        print(json.dumps({"alias":account["alias"],"kind":account["kind"],
                                          "tail":account.get("tail"),
                                          "balance_bound":account["alias"] in session.get("balance_bindings", {})}))
                    return 0
                if not args.confirm:
                    raise ValueError("BANKING_BIND_CONFIRMATION_REQUIRED")
                from sqlalchemy import select
                from .models import Account
                database = create_database(settings)
                with database.session() as db:
                    plan = db.scalar(select(Account).where(Account.alias == args.plan))
                    if plan is None:
                        raise ValueError("BANKING_BALANCE_PLAN_MISSING")
                    from .plan_admin import is_archived
                    if is_archived(db,plan.id):
                        raise ValueError("BANKING_PLAN_ARCHIVED")
                    mappings = balance_binding(session, args.account, plan.id)
                    updated = {**session, "balance_bindings":mappings}
                    _check_plan_bindings([updated, *(read_bank_session(root, other) for other in BANKS if other != bank)])
                save_session(directory, updated)
                print("BANKING_BALANCE_BOUND")
                return 0
            if args.command == "reconcile-commit":
                from .bank_reconcile import commit_reconciliation
                database = create_database(settings)
                print(json.dumps(commit_reconciliation(database, args.preview_id, session)))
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
                               "transactions": True, "balances": not args.transactions_only},
                    "aspsp": BANKS[bank], "state": callback.state, "redirect_url": REDIRECT,
                    "psu_type": "personal", "language": "sv",
                })
                url = authorization_url(raw.get("url"))
                print("Open this link locally (do not share or log it):")
                print(url, flush=True)
                code = callback.take(getpass.getpass("Paste callback URL: "))
                session = normalize_session(client.exchange_code(code), session, bank=bank)
                save_session(directory, session)
                print(json.dumps({"result": "BANKING_CONNECTED", "accounts": len(session["accounts"]),
                                  "valid_until": session["valid_until"]}))
                return 0
            if args.command == "sync" and args.bank is None:
                database = create_database(settings)
                result = run_all_banks(client,database,root,initial_days=args.initial_days,overlap_days=args.overlap_days,
                                       scheduled=not args.manual)
                print(json.dumps(result))
                return int(result["result"] != "BANKING_SYNC_DONE")
            if session is None:
                raise ValueError("BANKING_CONNECT_REQUIRED")
            if args.command == "reconcile":
                from .bank_reconcile import reconcile_account
                database = create_database(settings)
                with account_read_guard(directory,session):
                    print(json.dumps(reconcile_account(client, database, session, args.plan,
                                                       days=args.days, prepare=args.prepare)))
                return 0
            if args.command == "sync":
                _check_plan_bindings([session, *(read_bank_session(root, other) for other in BANKS if other != bank)])
                database = create_database(settings)
                result=sync_one(client,database,directory,session,
                                initial_days=args.initial_days,overlap_days=args.overlap_days)
                print(json.dumps(result))
                return int("error" in result)
            if args.start and args.end and args.start > args.end:
                raise ValueError("BANKING_DATE_RANGE_INVALID")
            with account_read_guard(directory,session):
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
        print(_error_code(exc), file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
        if database is not None:
            database.close()


if __name__ == "__main__":
    raise SystemExit(main())
