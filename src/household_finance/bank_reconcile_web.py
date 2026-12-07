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


def _public_review(entries,plan_names=None):
    def public_target(row):
        value=dict(row)
        pid=value.pop("account_id",None)
        if pid and plan_names:value["plan_alias"]=plan_names.get(pid)
        return value
    result = []
    for index, entry in enumerate(entries):
        result.append({"index":index, "transaction":entry["transaction"],
                       "status":entry["status"],"reason":entry["reason"],
                       "linked":[public_target(r) for r in entry.get("linked",[])],
                       "candidates":[public_target(r) for r in entry["candidates"]],
                       "candidates_truncated":entry.get("candidates_truncated",False),
                       "choices":[{"index":i,"matches":[public_target(r) for r in option["matches"]],"evidence":option["evidence"]}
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


def _review_scope(db,plan_id,bank):
    """Include only still-unallocated foreign inbox invoices. Never borrow
    another plan's payment orders or existing settlement evidence."""
    from .invoice_allocation import _intake
    from .invoice_identity import _safe
    from .models import PlanArchive
    from .import_service import LINK_TYPES
    archived=set(db.scalars(select(PlanArchive.account_id)))
    rows=[{**r.data,"conflicted":r.conflicted} for r in db.scalars(select(CurrentRecord))]
    linked={r.get(field) for r in rows for _,field in LINK_TYPES.values()}-{None}
    local=[r for r in rows if r.get("account_id")==plan_id]
    foreign=[r for r in rows if r.get("account_id")!=plan_id
        and r.get("account_id") not in archived and _intake(r) and _safe(r)
        and r.get("source") in {bank,"kivra","amex-pdf"} and r.get("invoice_state")!="cancelled"
        and r.get("record_id") not in linked
        and not any(r.get(field) for _,field in LINK_TYPES.values())]
    # Do not let a second source observation of a local invoice silently
    # become a separate obligation in another plan.
    from .invoice_identity import _compatible
    foreign=[r for r in foreign if not any(other.get("record_type")=="invoice"
        and other.get("record_id")!=r.get("record_id")
        and _compatible({**r,"account_id":other.get("account_id")},other) for other in rows)]
    local_links={r.get("linked_invoice_id") for r in local if r.get("record_type")=="booked_transaction"}-{None}
    prior_foreign=[r for r in rows if r.get("record_id") in local_links and r.get("account_id")!=plan_id
                   and r.get("record_type")=="invoice"]
    reserved={r.get(field) for r in rows if r.get("account_id")!=plan_id
              for _,field in LINK_TYPES.values()}-{None}
    foreign_bookings={(r.get("source"),r.get("source_record_id")) for r in rows
                      if r.get("account_id")!=plan_id and r.get("record_type")=="booked_transaction"}
    return local+foreign+prior_foreign,{r["record_id"] for r in foreign},reserved,foreign_bookings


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
            current,foreign,reserved,foreign_bookings = _review_scope(db,plan_id,bank)
            entries = []
            _, counts = match_bookings(payload["transactions"],current,alias=account["alias"],
                                      plan_id=plan_id,observed=observed,bank=bank,review=entries,
                                      reserved_targets=reserved,foreign_bookings=foreign_bookings)
            # Review may expose extra manually selectable candidates which
            # the strict CLI matcher correctly counts as unmatched.
            for status in ("matched_payment","matched_invoice","already_imported","needs_review","unmatched"):
                counts[status] = sum(e["status"]==status for e in entries)
            plan_names={p.id:p.alias for p in db.scalars(select(Account))}
            report = {"bank":bank,"from":start.isoformat(),"to":today.isoformat(),
                      "fetched":len(raw),"accepted":len(payload["transactions"]),
                      "counts":counts,"rows":_public_review(entries,plan_names),"preview_id":None}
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
            reviewed_drafts = {}
            expected_updates=0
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
                if option.get("reviewed_draft_id"):
                    reviewed_drafts[record["source_record_id"]] = option["reviewed_draft_id"]
                expected_updates+=bool(option.get("update_existing"))
            batch = deepcopy(draft.payload)
            batch["batch_id"]="enable-banking-reviewed-"+draft.id
            collection=batch["collections"][0]
            collection["records"]=records
            collection["coverage"]["rows_observed"]=len(records)
            # Recheck the foreign invoice scope under the unchanged import revision.
            scoped,foreign,_,_=_review_scope(db,plan_id,session.get("bank","seb"))
            from .import_service import record_identity
            selected_foreign=set()
            prior_links = {r["source_record_id"]:r.get("linked_invoice_id") for r in scoped
                           if r.get("account_id")==plan_id and r.get("source")==batch["source"]
                           and r.get("source_user_alias")==ACTOR and r["record_type"]=="booked_transaction"}
            for record in records:
                link=record.get("linked_invoice")
                if not link:continue
                rid=record_identity(link["source"],link["source_user_alias"],plan_id,"invoice",link["source_record_id"])
                if rid in foreign or prior_links.get(record["source_record_id"])==rid:selected_foreign.add(rid)
            saved=_preview_in_session(db,batch,plan_id,_actor(username),confirm_account_mapping=True,
                                      cross_plan_invoices=selected_foreign, reviewed_drafts=reviewed_drafts)
            if (saved["revision"]!=draft.revision or saved["counts"]["new"]!=len(records)-expected_updates
                    or saved["counts"]["updated"]!=expected_updates):
                raise ImportError("PREVIEW_STALE")
            if any(r["needs_review"] or r.get("match_state")!="linked" for r in saved["records"]):
                raise ValueError("BANKING_RECONCILE_SELECTION_CONFLICT")
            receipt=_commit_in_session(db,saved["preview_id"],_actor(username))
            result={"result":"BANKING_RECONCILE_COMMITTED","imported":len(records),"replayed":receipt["replayed"]}
            # Save the receipt in the same DB transaction as the import.
            # Remove transaction/candidate data after successful use.
            draft.plan={**draft.plan,"bank_review":[],"bank_review_committed":{"selection":serial,"result":result}}
            return result
