"""Authenticated local review of bank-to-invoice links.

The browser receives only display fields and opaque choice indexes. The
server retains the actual proposed records in a revision-bound private
preview; it never accepts arbitrary payment links from the client.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import fcntl
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from . import banking_cli
from .bank_reconcile import ACTOR, STOCKHOLM, _bound_account, match_bookings
from .config import _private_path
from .enable_banking import EnableBankingClient, adapt_transactions, _private_dir
from .import_models import CurrentRecord, ImportPreview, ImportRevision
from .import_schema import ImportError
from .import_service import _preview_in_session, _commit_in_session
from .models import Account

PARSER = "enable-banking-reconcile-web-v1"
MAX_ROWS = 500


@contextmanager
def bank_lock(settings):
    root = _private_path(settings.data_dir / "enable-banking", settings.code_roots)
    if root != settings.data_dir / "enable-banking":
        raise ValueError("BANKING_SESSION_DIRECTORY_INVALID")
    _private_dir(root)
    fd = os.open(root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("BANKING_BUSY") from None
        yield root


def bound_session(root, plan_id):
    sessions = [s for bank in banking_cli.BANKS
                if (s := banking_cli.read_bank_session(root, bank)) is not None]
    banking_cli._check_plan_bindings(sessions)
    found = [s for s in sessions if plan_id in s.get("balance_bindings", {}).values()]
    if len(found) != 1:
        raise ValueError("BANKING_RECONCILE_BINDING_REQUIRED")
    session = found[0]
    return session, _bound_account(session, plan_id)


@contextmanager
def open_client(environ=None):
    env = os.environ if environ is None else environ
    app_id, key = env.get("ENABLE_BANKING_APPLICATION_ID"), env.get("ENABLE_BANKING_KEY_FILE")
    if not app_id or not key:
        raise ValueError("BANKING_CONFIGURATION_INVALID")
    client = EnableBankingClient(lambda: banking_cli.jwt(app_id, Path(key)))
    try:
        yield client
    finally:
        client.close()


def _actor(username):
    return "bank-review:" + username


def _batch(bank, alias, observed, records):
    stamp = observed.isoformat()
    return {"schema_version":"1","batch_id":"enable-banking-review-"+str(uuid4()),
            "source":"enable-banking-"+bank,"source_user_alias":ACTOR,
            "captured_at":stamp,"parser_version":PARSER,"data_classification":"private",
            "collections":[{"view_type":"booked_transactions","observed_at":stamp,
                "scope":{"source_account_alias":alias},
                "coverage":{"state":"partial","rows_observed":len(records),
                            "displayed_total":None,"pagination_state":"unknown",
                            "reason":"Explicitly reviewed matched booked entries; not a full statement."},
                "records":records}]}


def _public_review(entries):
    result = []
    for index, entry in enumerate(entries):
        result.append({"index":index, "transaction":entry["transaction"],
                       "status":entry["status"],"reason":entry["reason"],
                       "candidates":entry["candidates"],
                       "candidates_truncated":entry.get("candidates_truncated",False),
                       "choices":[{"index":i,"matches":option["matches"],"evidence":option["evidence"]}
                                  for i,option in enumerate(entry["options"])]})
    return result


def purge_expired_reviews(database):
    """Expire private review rows alongside the other panel draft cleanup."""
    now = datetime.now(timezone.utc)
    with database.session() as db:
        rows = db.scalars(select(ImportPreview).where(
            ImportPreview.actor.like("bank-review:%"), ImportPreview.expires_at <= now)).all()
        for row in rows:
            if row.payload.get("parser_version")==PARSER:
                db.delete(row)


def preview_review(database, settings, plan_id, username, *, days=90, environ=None):
    with bank_lock(settings) as root:
        with database.session() as db:
            if db.get(Account,plan_id) is None:
                raise ValueError("BANKING_BALANCE_PLAN_MISSING")
        session, account = bound_session(root,plan_id)
        now = datetime.now(timezone.utc)
        if datetime.fromisoformat(session["valid_until"]) <= now:
            raise ValueError("BANKING_SESSION_EXPIRED")
        today = now.astimezone(STOCKHOLM).date()
        start = today-timedelta(days=days)
        with banking_cli.account_read_guard(banking_cli.bank_directory(root,session.get("bank","seb")),session):
            with open_client(environ) as client:
                raw = client.transactions(account,date_from=start,date_to=today)
        payload = adapt_transactions(raw,alias=account["alias"],kind=account["kind"],currency=account["currency"])
        if len(payload["transactions"]) > MAX_ROWS:
            raise ValueError("BANKING_RECONCILE_TOO_MANY")
        observed = datetime.now(timezone.utc)
        bank = session.get("bank","seb")
        with database.session() as db:
            revision = db.get(ImportRevision,1).revision
            current = [{**r.data,"conflicted":r.conflicted} for r in db.scalars(
                select(CurrentRecord).where(CurrentRecord.account_id==plan_id))]
            entries = []
            _, counts = match_bookings(payload["transactions"],current,alias=account["alias"],
                                      plan_id=plan_id,observed=observed,bank=bank,review=entries)
            # Review may expose extra manually selectable candidates which
            # the strict CLI matcher correctly counts as unmatched.
            for status in ("matched_payment","matched_invoice","already_imported","needs_review","unmatched"):
                counts[status] = sum(e["status"]==status for e in entries)
            report = {"bank":bank,"from":start.isoformat(),"to":today.isoformat(),
                      "fetched":len(raw),"accepted":len(payload["transactions"]),
                      "counts":counts,"rows":_public_review(entries),"preview_id":None}
            if any(e["options"] for e in entries):
                # Empty import shell, never directly committed. All options
                # are generated here and retained in the private DB plan.
                saved = _preview_in_session(db,_batch(bank,account["alias"],observed,[]),
                                            plan_id,_actor(username),confirm_account_mapping=True)
                if saved["revision"]!=revision:
                    raise ValueError("BANKING_RECONCILE_STALE")
                draft = db.get(ImportPreview,saved["preview_id"])
                draft.plan = {**draft.plan,"bank_review":entries}
                report["preview_id"]=draft.id
            return report


def commit_review(database, settings, plan_id, username, preview_id, selections):
    # The lock also serializes this operation with the CLI bank sync and
    # binding changes. The DB import revision protects other import paths.
    with bank_lock(settings) as root:
        with database.session() as db:
            draft = db.get(ImportPreview,preview_id)
            if (draft is None or draft.actor!=_actor(username) or draft.account_id!=plan_id
                    or draft.payload.get("parser_version")!=PARSER
                    or not isinstance(draft.plan.get("bank_review"),list)):
                raise ValueError("BANKING_RECONCILE_PREVIEW_INVALID")
            session, account = bound_session(root,plan_id)
            if (draft.payload["source"]!="enable-banking-"+session.get("bank","seb")
                    or draft.payload["collections"][0]["scope"]["source_account_alias"]!=account["alias"]):
                raise ValueError("BANKING_RECONCILE_BINDING_CHANGED")
            keys = sorted((s["row"],s["choice"]) for s in selections)
            if not keys or len(keys)>MAX_ROWS or len({r for r,_ in keys})!=len(keys):
                raise ValueError("BANKING_RECONCILE_SELECTION_INVALID")
            serial = [list(k) for k in keys]
            prior = draft.plan.get("bank_review_committed")
            if prior:
                if prior["selection"]!=serial:
                    raise ValueError("BANKING_RECONCILE_STALE")
                return {**prior["result"],"replayed":True}
            if draft.expires_at<datetime.now(timezone.utc):
                raise ImportError("PREVIEW_EXPIRED")
            if db.get(ImportRevision,1).revision!=draft.revision:
                raise ImportError("PREVIEW_STALE")
            entries = draft.plan["bank_review"]
            targets, source_ids, records = set(),set(),[]
            for row, choice in keys:
                if not 0<=row<len(entries) or not 0<=choice<len(entries[row]["options"]):
                    raise ValueError("BANKING_RECONCILE_SELECTION_INVALID")
                option=entries[row]["options"][choice]
                record=deepcopy(option["record"])
                if targets.intersection(option["targets"]) or record["source_record_id"] in source_ids:
                    raise ValueError("BANKING_RECONCILE_SELECTION_CONFLICT")
                targets.update(option["targets"])
                source_ids.add(record["source_record_id"])
                records.append(record)
            batch = deepcopy(draft.payload)
            batch["batch_id"]="enable-banking-reviewed-"+draft.id
            collection=batch["collections"][0]
            collection["records"]=records
            collection["coverage"]["rows_observed"]=len(records)
            saved=_preview_in_session(db,batch,plan_id,_actor(username),confirm_account_mapping=True)
            if saved["revision"]!=draft.revision or saved["counts"]["new"]!=len(records):
                raise ImportError("PREVIEW_STALE")
            if any(r["needs_review"] or r.get("match_state")!="linked" for r in saved["records"]):
                raise ValueError("BANKING_RECONCILE_SELECTION_CONFLICT")
            receipt=_commit_in_session(db,saved["preview_id"],_actor(username))
            result={"result":"BANKING_RECONCILE_COMMITTED","imported":len(records),"replayed":receipt["replayed"]}
            # Save the receipt in the same DB transaction as the import.
            # Remove transaction/candidate data after successful use.
            draft.plan={**draft.plan,"bank_review":[],"bank_review_committed":{"selection":serial,"result":result}}
            return result
