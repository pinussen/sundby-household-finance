"""Private bank administration, using the same lock as scheduled sync."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
import time
from sqlalchemy import select

from . import banking_cli as cli
from .bank_reconcile_web import bank_lock, open_client
from .enable_banking import save_session
from .import_models import CurrentRecord
from .models import Account


def admin_names(environ):
    import os
    env=os.environ if environ is None else environ
    return frozenset(n.strip() for n in env.get("HOUSEHOLD_FINANCE_BANK_ADMINS","").split(",")
                     if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}",n.strip()))


def _sessions(root):
    return {bank:cli.read_bank_session(root,bank) for bank in cli.BANKS}


def _status(session):
    if not session:
        return {"connected":False,"valid_until":None,"auto_sync":False,"accounts":[]}
    mappings=session.get("balance_bindings",{})
    accounts=[]
    active=set()
    for a in session["accounts"]:
        alias=a["alias"];active.add(alias)
        tail=a.get("tail")
        accounts.append({"alias":alias,"kind":a["kind"],"currency":a["currency"],
            "tail":tail if isinstance(tail,str) and re.fullmatch(r"[0-9]{4}",tail) else None,
            "plan_id":mappings.get(alias),"active":True})
    for alias,plan in mappings.items():
        if alias not in active:
            accounts.append({"alias":alias,"kind":"bank","currency":"SEK","tail":None,
                             "plan_id":plan,"active":False})
    result=session.get("last_sync_result")
    public_result=None
    if isinstance(result,dict):
        public_result={key:result[key] for key in ("at","error","result","inserted","updated","unchanged",
                     "accepted","balance_accounts","from","to") if key in result}
    return {"connected":cli._expiry(session["valid_until"])>datetime.now(timezone.utc),
        "valid_until":session["valid_until"],"balance_access":session.get("balance_access") is True,
        "auto_sync":session.get("auto_sync",True) is True,"last_sync_on":session.get("last_sync_on"),
        "last_sync_result":public_result,"accounts":accounts}


def status(database,settings):
    with bank_lock(settings) as root:
        sessions=_sessions(root)
        banks={bank:_status(session) for bank,session in sessions.items()}
        from .plan_admin import summaries
        with database.session() as db:
            plans=summaries(db,sessions)
    return {"banks":banks,"plans":[p for p in plans if not p["archived"]],"all_plans":plans}


def set_auto(settings,bank,enabled):
    with bank_lock(settings) as root:
        session=cli.read_bank_session(root,bank)
        if session is None:raise ValueError("BANKING_CONNECT_REQUIRED")
        save_session(cli.bank_directory(root,bank),{**session,"auto_sync":enabled})
        return _status({**session,"auto_sync":enabled})


def bind(database,settings,bank,alias,plan_id):
    with bank_lock(settings) as root:
        sessions=_sessions(root);session=sessions[bank]
        if not session:raise ValueError("BANKING_CONNECT_REQUIRED")
        if not session.get("balance_access"):raise ValueError("BANKING_BALANCE_CONSENT_REQUIRED")
        with database.session() as db:
            if db.get(Account,plan_id) is None:raise ValueError("BANKING_BALANCE_PLAN_MISSING")
            from .plan_admin import is_archived
            if is_archived(db,plan_id):raise ValueError("BANKING_PLAN_ARCHIVED")
            # A plan with imported balance history belongs to that real
            # account. Never silently replace its baseline with another.
            for rec in db.scalars(select(CurrentRecord).where(CurrentRecord.account_id==plan_id,
                    CurrentRecord.record_type=="balance")):
                row=rec.data
                if str(row.get("source","")).startswith("enable-banking-") and (
                        row["source"]!="enable-banking-"+bank or
                        row.get("source_record_id") not in {alias+":booked",alias+":available"}):
                    raise ValueError("BANKING_BALANCE_HISTORY_CONFLICT")
        updated={**session,"balance_bindings":cli.balance_binding(session,alias,plan_id)}
        sessions[bank]=updated
        cli._check_plan_bindings(sessions.values())
        save_session(cli.bank_directory(root,bank),updated)
        return _status(updated)


def unlink(settings,bank,alias,expected_plan):
    with bank_lock(settings) as root:
        session=cli.read_bank_session(root,bank)
        if not session:raise ValueError("BANKING_CONNECT_REQUIRED")
        mappings=dict(session.get("balance_bindings",{}))
        if mappings.get(alias)!=expected_plan:raise ValueError("BANKING_BINDING_CHANGED")
        del mappings[alias]
        updated={**session,"balance_bindings":mappings}
        save_session(cli.bank_directory(root,bank),updated)
        return _status(updated)


def sync(database,settings,bank,environ=None):
    with bank_lock(settings) as root:
        sessions=_sessions(root)
        cli._check_plan_bindings(sessions.values())
        with open_client(environ) as client:
            if bank=="all":
                return cli.run_all_banks(client,database,root,scheduled=False)
            session=sessions[bank]
            if not session:raise ValueError("BANKING_CONNECT_REQUIRED")
            directory=cli.bank_directory(root,bank)
            try:
                result=cli.run_sync(client,database,directory,session)
            except Exception as exc:
                result={"error":cli._error_code(exc)}
                save_session(directory,{**session,"last_sync_result":{
                    **result,"at":datetime.now(timezone.utc).isoformat()}})
                return {"result":"BANKING_SYNC_PARTIAL","banks":{bank:result}}
            return {"result":"BANKING_SYNC_DONE","banks":{bank:result}}


def _session_marker(session):
    return sha256(session["session_id"].encode()).hexdigest() if session else None


class Authorizations:
    """Short-lived server-side BankID challenges; no code or URL is stored."""
    def __init__(self):
        self.pending={}

    def start(self,settings,bank,actor,environ=None):
        with bank_lock(settings) as root:
            self.pending={k:v for k,v in self.pending.items()
                          if v[0].deadline>time.monotonic() and not v[0].used}
            if len(self.pending)>=32 and (actor,bank) not in self.pending:
                raise ValueError("BANKING_AUTH_LIMIT")
            callback=cli.Callback()
            previous=cli.read_bank_session(root,bank)
            with open_client(environ) as client:
                raw=client.start_authorization({
                    "access":{"valid_until":(datetime.now(timezone.utc)+timedelta(days=10)).isoformat(),
                              "transactions":True,"balances":True},
                    "aspsp":cli.BANKS[bank],"state":callback.state,"redirect_url":cli.REDIRECT,
                    "psu_type":"personal","language":"sv"})
            url=cli.authorization_url(raw.get("url"))
            self.pending[(actor,bank)]=(callback,_session_marker(previous))
            return {"url":url}

    def finish(self,settings,bank,actor,url,environ=None):
        with bank_lock(settings) as root:
            pending=self.pending.pop((actor,bank),None)
            if pending is None:raise ValueError("BANKING_CALLBACK_EXPIRED_OR_USED")
            callback,marker=pending
            previous=cli.read_bank_session(root,bank)
            if _session_marker(previous)!=marker:raise ValueError("BANKING_BINDING_CHANGED")
            code=callback.take(url)
            with open_client(environ) as client:
                renewed=cli.normalize_session(client.exchange_code(code),previous,bank=bank)
            sessions=_sessions(root);sessions[bank]=renewed
            cli._check_plan_bindings(sessions.values())
            save_session(cli.bank_directory(root,bank),renewed)
            return _status(renewed)
