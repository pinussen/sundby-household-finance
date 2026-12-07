"""Non-destructive management of local bill plans."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from sqlalchemy import inspect, select, update

from .models import Account, PlanArchive
from .import_models import CurrentRecord, ImportRevision
from .sync_models import SyncDraft, UploadCapability
from . import sync_service


def is_archived(session, account_id):
    # Older schemas may be read by the migration-preservation tests and
    # offline migration utilities. Archive state did not exist before 0011.
    if not inspect(session.connection()).has_table("plan_archives"):
        return False
    return session.get(PlanArchive,account_id) is not None


def _name(alias):
    value=alias.strip()
    if not value or len(value)>100 or any(ord(c)<32 for c in value):
        raise ValueError("PLAN_NAME_INVALID")
    return value


def _available_name(db,alias,excluding=None):
    if any(a.id!=excluding and a.alias.casefold()==alias.casefold() for a in db.scalars(select(Account))):
        raise ValueError("PLAN_NAME_EXISTS")


def summaries(db,banks):
    now=datetime.now(timezone.utc)
    archives={r.account_id:r.archived_at for r in db.scalars(select(PlanArchive))}
    counts=defaultdict(Counter)
    sources=defaultdict(set)
    all_rows=list(db.scalars(select(CurrentRecord)))
    record_plans={r.record_id:r.account_id for r in all_rows}
    cross_links=Counter()
    for row in all_rows:
        for field in ("linked_invoice_id","linked_payment_id"):
            target=record_plans.get(row.data.get(field))
            if target and target!=row.account_id:
                cross_links[target]+=1;cross_links[row.account_id]+=1
    for row in all_rows:
        counts[row.account_id][row.record_type]+=1
        source=row.data.get("source")
        if isinstance(source,str):sources[row.account_id].add(source)
    keys=defaultdict(list)
    for row in db.scalars(select(UploadCapability).where(UploadCapability.revoked_at.is_(None),
                UploadCapability.expires_at>now)):
        keys[row.account_id].append(row.source)
    pending=Counter(db.scalars(select(UploadCapability.account_id).join(
        SyncDraft, SyncDraft.capability_id==UploadCapability.id).where(
        SyncDraft.status=="needs_review", SyncDraft.expires_at>now)))
    bank_links=defaultdict(list)
    for bank,session in banks.items():
        if not session:continue
        active={a["alias"]:a for a in session["accounts"]}
        for alias,pid in session.get("balance_bindings",{}).items():
            account=active.get(alias,{})
            tail=account.get("tail")
            bank_links[pid].append({"bank":bank,"tail":tail if isinstance(tail,str) and len(tail)==4 and tail.isdigit() else None,
                                    "local_id":alias[-6:],"active":alias in active})
    result=[]
    for p in db.scalars(select(Account).order_by(Account.alias)):
        links=bank_links[p.id]
        result.append({"id":p.id,"alias":p.alias,"archived":p.id in archives,
            "archived_at":archives[p.id].isoformat() if p.id in archives else None,
            "record_counts":dict(counts[p.id]),"sources":sorted(sources[p.id]),
            "bank_links":links,"edge_sources":sorted(keys[p.id]),"pending_drafts":pending[p.id],
            "cross_plan_links":cross_links[p.id],
            "can_archive":not (links or keys[p.id] or pending[p.id] or cross_links[p.id])})
    return result


def _lock_plans(db):
    # Match the extension's existing lock ordering before touching financial
    # revisions. The bank lock is held by the caller when changing archive state.
    sync_service._lock(db)
    if db.execute(update(ImportRevision).where(ImportRevision.id==1)
                  .values(revision=ImportRevision.revision+1)).rowcount!=1:
        raise ValueError("PLAN_SCHEMA_NOT_READY")


def create(database,alias):
    alias=_name(alias)
    with database.session() as db:
        _lock_plans(db)
        _available_name(db,alias)
        account=Account(alias=alias);db.add(account);db.flush()
        return {"id":account.id,"alias":account.alias}


def rename(database,account_id,alias):
    alias=_name(alias)
    with database.session() as db:
        _lock_plans(db)
        account=db.get(Account,account_id)
        if account is None:raise ValueError("PLAN_NOT_FOUND")
        _available_name(db,alias,excluding=account_id)
        account.alias=alias
        return {"id":account.id,"alias":account.alias}


def set_archived(database,settings,account_id,archived):
    from .bank_reconcile_web import bank_lock
    from . import banking_cli
    with bank_lock(settings) as root:
        banks={bank:banking_cli.read_bank_session(root,bank) for bank in banking_cli.BANKS}
        with database.session() as db:
            _lock_plans(db)
            account=db.get(Account,account_id)
            if account is None:raise ValueError("PLAN_NOT_FOUND")
            prior=db.get(PlanArchive,account_id)
            if archived and prior is None:
                item=next(p for p in summaries(db,banks) if p["id"]==account_id)
                if not item["can_archive"]:raise ValueError("PLAN_HAS_ACTIVE_CONNECTIONS")
                db.add(PlanArchive(account_id=account_id))
            elif not archived and prior is not None:
                db.delete(prior)
            return {"id":account_id,"archived":archived}
