"""Atomic, reviewed source relocation. No bank calls, no financial deletion.

Invoice IDs are personal/source scoped. Other records are plan scoped and
must be re-keyed along with their normalized links and matching memory.
Keep original receipt account IDs and observation JSON as provenance.
Only move a whole source scope, never guess which of several debit accounts
owns an invoice or silently separate it from its recorded settlement.
"""
from collections import Counter,defaultdict
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import hmac
import re
import time
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import inspect,or_,select,update

from . import banking_cli,sync_service
from .bank_reconcile_web import bank_lock
from .import_models import (CollectionObservation,CurrentRecord,ImportRevision,PlanTransfer,
                            RecordObservation)
from .import_schema import canonical_json,VIEW_RECORD_TYPES
from .import_service import LINK_TYPES,record_identity,_hash
from .models import Account
from .plan_admin import is_archived
from .sync_auto import scope_key
from .sync_models import SyncDraft,SyncMatch,UploadCapability

SOURCES={"seb","nordea","kivra"}
FIELDS=[field for _,field in LINK_TYPES.values()] + ["reviewed_draft_id"]
MAX_RECORDS=2000


def routed_away(db,plan_id,source):
    if source not in SOURCES or not inspect(db.connection()).has_table("plan_transfers"):
        return False
    latest=db.scalar(select(PlanTransfer).where(PlanTransfer.source==source,
        or_(PlanTransfer.source_plan_id==plan_id,PlanTransfer.target_plan_id==plan_id))
        .order_by(PlanTransfer.revision.desc()).limit(1))
    return bool(latest and latest.source_plan_id==plan_id)


def _sign(secret,actor,fingerprint,expires):
    value=canonical_json([actor,fingerprint,expires]).encode()
    return str(expires)+"."+hmac.new(secret,value,"sha256").hexdigest()


def _token(secret,actor,fingerprint):
    return _sign(secret,actor,fingerprint,int(time.time())+1800)


def _verify(secret,actor,fingerprint,value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{64}",value):
        raise ValueError("PLAN_MOVE_PREVIEW_INVALID")
    expires=int(value.split(".",1)[0])
    now=int(time.time())
    if not now<=expires<=now+1800:
        raise ValueError("PLAN_MOVE_PREVIEW_EXPIRED")
    if not hmac.compare_digest(value,_sign(secret,actor,fingerprint,expires)):
        raise ValueError("PLAN_MOVE_PREVIEW_INVALID")


def _scope(source,owner,plan,alias,view):
    return scope_key(SimpleNamespace(source=source,source_user_alias=owner,account_id=plan,
                                    source_account_alias=alias,view_type=view))


def _plan(db,banks,source_id,target_id,source):
    if source not in SOURCES or source_id==target_id:
        raise ValueError("PLAN_MOVE_INVALID")
    origin,destination=db.get(Account,source_id),db.get(Account,target_id)
    if origin is None or destination is None:
        raise ValueError("PLAN_NOT_FOUND")
    if is_archived(db,source_id) or is_archived(db,target_id):
        raise ValueError("PLAN_ARCHIVED")
    now=datetime.now(timezone.utc)
    blockers=set()
    rows=list(db.scalars(select(CurrentRecord).where(CurrentRecord.account_id.in_([source_id,target_id]))))
    old={r.record_id:r for r in rows if r.account_id==source_id}
    target={r.record_id:r for r in rows if r.account_id==target_id}
    moving={rid for rid,r in old.items() if r.data.get("source")==source and r.record_type!="balance"}
    if any(r.data.get("source")==source and r.record_type!="balance" for r in target.values()):
        blockers.add("PLAN_MOVE_TARGET_HAS_SOURCE")
    # A mapped debit account is explicit evidence of where a booked
    # transaction belongs. Never transfer another account's settlement.
    bindings={alias for bank,s in banks.items() if s for alias,pid in s.get("balance_bindings",{}).items()
              if pid==target_id and bank==source}
    foreign_binding=any(pid==target_id and bank!=source for bank,s in banks.items() if s
                        for pid in s.get("balance_bindings",{}).values())
    if source!="kivra" and foreign_binding:
        blockers.add("PLAN_MOVE_WRONG_BANK")
    # Include independently observed bookings only when linked to the
    # selected source, and verified to belong to the destination account.
    for rid,row in old.items():
        data=row.data
        if row.record_type=="booked_transaction" and data.get("source")=="enable-banking-"+source:
            if any(data.get(field) in moving for field in FIELDS):
                if any(str(data.get("source_record_id","")).startswith(alias+":") for alias in bindings):
                    moving.add(rid)
                else:
                    blockers.add("PLAN_MOVE_BOOKED_OTHER_ACCOUNT")
    for row in rows:
        links={row.data.get(field) for field in FIELDS}-{None}
        if row.record_id in moving:
            if not links<=moving:
                blockers.add("PLAN_MOVE_EXTERNAL_LINK")
            if (not row.data.get("source_record_id") or row.conflicted
                    or row.data.get("data_classification")!="private"):
                blockers.add("PLAN_MOVE_RECORD_REVIEW")
        elif links&moving:
            blockers.add("PLAN_MOVE_EXTERNAL_LINK")
    if len(moving)>MAX_RECORDS:
        raise ValueError("PLAN_MOVE_TOO_MANY")
    id_map={rid:record_identity(old[rid].data["source"],old[rid].data["source_user_alias"],
        target_id,old[rid].record_type,old[rid].data["source_record_id"]) for rid in moving
        if old[rid].data.get("source_record_id") and old[rid].data.get("source_user_alias")}
    if len(id_map)!=len(moving):
        blockers.add("PLAN_MOVE_RECORD_REVIEW")
    if len(set(id_map.values()))!=len(id_map) or any(
        db.get(CurrentRecord,new) is not None and new!=rid for rid,new in id_map.items()):
        blockers.add("PLAN_MOVE_ID_CONFLICT")

    # Prevent known or likely destination duplicates with another source.
    # An equal amount/date alone never auto-merges or moves an invoice.
    from .invoice_identity import _compatible
    for rid in moving:
        r=old[rid]
        if r.record_type=="invoice" and any(_compatible(r.data,other.data) for other in old.values()
                if other.record_id not in moving and other.record_type=="invoice"):
            blockers.add("PLAN_MOVE_EXTERNAL_LINK")
    if moving:
        for other in db.scalars(select(CurrentRecord).where(CurrentRecord.account_id.notin_([source_id,target_id]))):
            if any(other.data.get(field) in moving for field in FIELDS):
                blockers.add("PLAN_MOVE_EXTERNAL_LINK")
    for rid in moving:
        r=old[rid]
        if r.record_type!="invoice":
            continue
        copy={**r.data,"account_id":target_id}
        for existing in target.values():
            if existing.record_type=="invoice" and _compatible(copy,existing.data):
                # The logical view would already safely coalesce these.
                continue
            if (existing.record_type=="invoice" and copy.get("reference")
                    and copy.get("reference")==existing.data.get("reference")
                    and copy.get("amount_minor")==existing.data.get("amount_minor")):
                blockers.add("PLAN_MOVE_POSSIBLE_DUPLICATE")

    caps=list(db.scalars(select(UploadCapability).where(UploadCapability.account_id==source_id,
                                                        UploadCapability.source==source)))
    active=[c for c in caps if c.revoked_at is None and c.expires_at>now]
    dest_active=list(db.scalars(select(UploadCapability).where(UploadCapability.account_id==target_id,
        UploadCapability.source==source,UploadCapability.revoked_at.is_(None),UploadCapability.expires_at>now)))
    if dest_active and active:
        blockers.add("PLAN_MOVE_TARGET_HAS_KEYS")
    cap_ids=[c.id for c in caps]
    if cap_ids and db.scalar(select(SyncDraft.id).where(SyncDraft.capability_id.in_(cap_ids),
                SyncDraft.status=="needs_review",SyncDraft.expires_at>now).limit(1)):
        blockers.add("PLAN_MOVE_PENDING_DRAFTS")
    scope_map={}
    debit_scopes=set()
    def remember_scope(owner,alias,view):
        if view not in {"invoices","payments"}:return
        before=_scope(source,owner,source_id,alias,view)
        after=_scope(source,owner,target_id,alias,view)
        scope_map[before]=after
        if alias is not None:debit_scopes.add(alias)
    for cap in caps:
        if cap.view_type in {"invoices","both"}:
            remember_scope(cap.source_user_alias,
                cap.invoice_source_account_alias if cap.view_type=="both" else cap.source_account_alias,"invoices")
        if cap.view_type in {"payments","both"}:
            remember_scope(cap.source_user_alias,cap.source_account_alias,"payments")

    collections=list(db.scalars(select(CollectionObservation).where(
        CollectionObservation.account_id.in_([source_id,target_id]))))
    chosen_collections=[]
    for col in collections:
        data=col.data
        view=data.get("view_type")
        if data.get("source")==source and view!="balances":
            alias=data.get("scope",{}).get("source_account_alias")
            if alias is not None:debit_scopes.add(alias)
            if col.account_id==source_id:
                remember_scope(data.get("source_user_alias"),alias,view)
                chosen_collections.append(col)
        elif (col.account_id==source_id and data.get("source")=="enable-banking-"+source
              and view=="booked_transactions"):
            # Only move entire booking collections; mixed collections
            # require a separate reviewed split instead of misrepresenting coverage.
            ids=set(db.scalars(select(RecordObservation.record_id).join(CurrentRecord,
                RecordObservation.record_id==CurrentRecord.record_id).where(
                RecordObservation.receipt_id==col.receipt_id,CurrentRecord.record_type=="booked_transaction")))
            if ids&moving:
                if not ids<=moving:
                    blockers.add("PLAN_MOVE_MIXED_BOOKINGS")
                else:
                    chosen_collections.append(col)
    for cap in dest_active:
        if cap.source_account_alias is not None:debit_scopes.add(cap.source_account_alias)
        if cap.invoice_source_account_alias is not None:debit_scopes.add(cap.invoice_source_account_alias)
    if len(debit_scopes)>1:
        blockers.add("PLAN_MOVE_MULTIPLE_SOURCE_ACCOUNTS")
    memories=list(db.scalars(select(SyncMatch).where(SyncMatch.record_id.in_(moving)))) if moving else []
    memory_moves=[]
    for memory in memories:
        new_scope=scope_map.get(memory.scope_hash)
        if not new_scope or memory.observation_source not in {None,source}:
            blockers.add("PLAN_MOVE_EXTERNAL_MATCH_MEMORY")
            continue
        key=(new_scope,memory.fingerprint,memory.occurrence)
        prior=db.get(SyncMatch,key)
        if prior is not None:
            blockers.add("PLAN_MOVE_MATCH_CONFLICT")
        memory_moves.append((memory,new_scope))
    if not (moving or active or chosen_collections):
        blockers.add("PLAN_MOVE_NOTHING")
    # Every collection retained in the target must remain a valid single
    # account scope for its source; preserve the bank importer's guard.
    moved_sources={col.data.get("source") for col in chosen_collections}
    for src in moved_sources:
        aliases={col.data.get("scope",{}).get("source_account_alias") for col in collections
                 if col.data.get("source")==src and (col.account_id==target_id or col in chosen_collections)}
        if len(aliases-{None})>1:
            blockers.add("PLAN_MOVE_MULTIPLE_SOURCE_ACCOUNTS")
    public_rows=[]
    for rid in sorted(moving):
        row=old[rid];d=row.data
        public_rows.append({"record_type":row.record_type,"source":d.get("source"),
            "counterparty":d.get("counterparty"),"amount_minor":d.get("amount_minor"),"currency":d.get("currency"),
            "date":d.get("invoice_due_date") or d.get("bank_payment_date") or d.get("booked_date"),
            "payment_state":d.get("payment_state"),"linked":any(d.get(field) for field in FIELDS)})
    revision=db.get(ImportRevision,1).revision
    public={"source_plan":origin.alias,"target_plan":destination.alias,"source":source,
            "records":public_rows,"counts":dict(Counter(r["record_type"] for r in public_rows)),
            "edge_connections":len(active),"collections":len(chosen_collections),
            "blockers":sorted(blockers),"balance_bound":bool(bindings),
            "connection_names":sorted(c.name or c.source for c in active)}
    fingerprint=_hash([source_id,target_id,source,revision,origin.alias,destination.alias,
        sorted(id_map.items()),sorted((rid,old[rid].data) for rid in moving),
        sorted((c.id,c.account_id,c.scope_key) for c in chosen_collections),
        sorted((m.scope_hash,m.fingerprint,m.occurrence,m.record_id,new_scope)
               for m,new_scope in memory_moves),
        sorted((c.id,c.account_id,c.source_account_alias,c.view_type) for c in active),
        sorted(bindings),public["blockers"]])
    public["fingerprint"]=fingerprint
    return public,old,id_map,chosen_collections,active,memory_moves


def _banks(root):
    return {bank:banking_cli.read_bank_session(root,bank) for bank in banking_cli.BANKS}


def preview(database,settings,source_id,target_id,source,actor,secret):
    with bank_lock(settings) as root:
        with database.session() as db:
            report,*_=_plan(db,_banks(root),source_id,target_id,source)
    if not report["blockers"]:
        report["preview_token"]=_token(secret,actor,report["fingerprint"])
    return report


def commit(database,settings,source_id,target_id,source,actor,secret,fingerprint,token):
    _verify(secret,actor,fingerprint,token)
    with bank_lock(settings) as root:
        with database.session() as db:
            sync_service._lock(db)
            db.execute(update(ImportRevision).where(ImportRevision.id==1)
                       .values(revision=ImportRevision.revision))
            report,old,ids,collections,caps,memories=_plan(db,_banks(root),source_id,target_id,source)
            if report["blockers"]:
                raise ValueError("PLAN_MOVE_BLOCKED")
            if report["fingerprint"]!=fingerprint:
                raise ValueError("PLAN_MOVE_STALE")
            # Insert destination identities before repointing the foreign
            # keys. Original observation JSON and receipt provenance survive.
            for rid,new_id in ids.items():
                current=old[rid]
                data=deepcopy(current.data)
                data["account_id"]=target_id;data["record_id"]=new_id
                for field in FIELDS:
                    if data.get(field) in ids:data[field]=ids[data[field]]
                if new_id==rid:
                    current.account_id=target_id;current.data=data
                else:
                    db.add(CurrentRecord(record_id=new_id,account_id=target_id,
                        record_type=current.record_type,observed_at=current.observed_at,
                        data=data,conflicted=current.conflicted))
            db.flush()
            # Copy matching memory into the new scope, then retire only the
            # old index rows. The original source identity is unchanged.
            for memory,new_scope in memories:
                db.add(SyncMatch(scope_hash=new_scope,fingerprint=memory.fingerprint,
                    occurrence=memory.occurrence,record_id=ids[memory.record_id],
                    identity=deepcopy(memory.identity),observation_source=memory.observation_source,
                    last_seen_at=memory.last_seen_at))
                db.delete(memory)
            db.flush()
            for rid,new_id in ids.items():
                if rid==new_id:continue
                db.execute(update(RecordObservation).where(RecordObservation.record_id==rid)
                           .values(record_id=new_id))
                db.delete(old[rid])
            # Collection JSON is the original observation. The index and
            # logical account association now point at the destination.
            collection_audit=[]
            for col in collections:
                data=col.data
                collection_audit.append({"id":col.id,"old_scope_key":col.scope_key})
                col.account_id=target_id
                col.scope_key=_hash([data["source"],data["source_user_alias"],target_id,
                                      data["view_type"],data["scope"]])
            for capability in caps:
                capability.account_id=target_id
            revision=db.get(ImportRevision,1)
            revision.revision+=1
            event=PlanTransfer(id=str(uuid4()),source_plan_id=source_id,target_plan_id=target_id,
                source=source,actor=actor,revision=revision.revision,
                detail={"record_ids":ids,"collections":collection_audit,
                        "capability_ids":[c.id for c in caps],"counts":report["counts"]})
            db.add(event)
            db.flush()
            return {"transfer_id":event.id,"counts":report["counts"],
                    "edge_connections":len(caps),"collections":len(collections)}
