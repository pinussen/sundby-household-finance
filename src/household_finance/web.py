"""Authenticated private panel; imports write only to this application's DB."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timedelta
from functools import partial
from hashlib import sha256
from importlib.resources import files
from typing import Literal
from uuid import UUID

from . import savings
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .auth import AuthError, Sessions, WebSettings
from .config import Settings
from .database import DatabaseError, create_database
from .forecast import build_overview
from .image_ingest import ImageError, ImageStore
from .image_review import candidates, commit_image_review, image_receipt, preview_image_review
from .import_models import ImportPreview
from .import_schema import ImportError as ImportFailure
from .import_schema import Identifier
from .import_service import commit_import, load_account_data, preview_import
from .models import Account, PlanArchive
from . import sync_service
from .budget import monthly_budget, set_target
from .spending import classify_transaction, monthly_details
from . import amex_csv, amex_pdf, amex_import
from . import bank_reconcile_web, bank_admin, plan_admin, plan_transfer


COOKIE = "household_session"


class WebError(ValueError):
    def __init__(self, code: str, status: int = 400):
        self.code, self.status = code, status
        super().__init__(code)


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    alias: str = Field(min_length=1, max_length=100)


class CommitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    preview_id: str = Field(min_length=1, max_length=100)


class ImageUploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    bank: Literal["seb", "nordea"]
    account_id: str = Field(min_length=1, max_length=36)
    source_user_alias: Identifier
    source_account_alias: Identifier | None = None
    view_type: Literal["invoices", "payments", "direct_debits", "booked_transactions", "balances"]


class BudgetTargetInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    category: str = Field(min_length=1, max_length=100)
    amount_minor: int = Field(ge=0, le=9_000_000_000_000_000)


class SpendingClassificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    event_type: Literal["purchase", "refund", "fee", "interest", "transfer", "card_payment", "unknown"] | None = None
    category: str | None = Field(default=None, min_length=1, max_length=100)
    remember_merchant: bool = False
    forget_merchant: bool = False


class AmexPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    csv_text: str = Field(min_length=1, max_length=2*1024*1024)
    date_order: Literal["dmy","mdy"]
    positive_charges: bool


class AmexCommitInput(AmexPreviewInput):
    preview_token: str = Field(min_length=1,max_length=100)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class PlanMoveInput(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True,hide_input_in_errors=True)
    source_plan_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    target_plan_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    source: Literal["seb","nordea","kivra"]


class PlanMoveCommitInput(PlanMoveInput):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    preview_token: str = Field(min_length=1,max_length=100)


class PlanArchiveInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    archived: bool


class BankAdminAutoInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    enabled: bool


class BankAdminBindingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    account_alias: str = Field(pattern=r"^(?:seb|nordea)-bank-[a-f0-9]{32}$")
    plan_id: str = Field(pattern=r"^[a-f0-9-]{36}$")


class BankAdminCallbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    callback_url: str = Field(min_length=1,max_length=16384)


class BankReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    account_id: str = Field(min_length=1, max_length=36)
    days: Literal[30, 60, 90] = 90


class BankReviewChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    row: int = Field(ge=0, lt=500)
    choice: int = Field(ge=0, lt=25)


class BankReviewCommitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    account_id: str = Field(min_length=1, max_length=36)
    preview_id: str = Field(min_length=36, max_length=36)
    selections: list[BankReviewChoice] = Field(min_length=1, max_length=500)


class SyncCapabilityInput(sync_service.CapabilityInput):
    pass


def _public_image_job(job):
    fields = ("id", "bank", "account_id", "source_user_alias", "source_account_alias",
              "view_type", "captured_at", "expires_at", "ocr", "preview_id")
    return {key: job.get(key) for key in fields}


def _json_data(value, key=""):
    # JSON numbers lose integer precision in browsers above 2**53. Monetary
    # minor units are decimal strings in the web API, never floating point.
    if isinstance(value, dict):
        return {k: _json_data(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_data(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if key.endswith("_minor") and type(value) is int:
        return str(value)
    return value


def _reply(value, status=200):
    return JSONResponse(_json_data(value), status_code=status)


async def _body(request: Request, limit=2 * 1024 * 1024) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise WebError("JSON_CONTENT_TYPE_REQUIRED", 415)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise WebError("IMPORT_TOO_LARGE", 413)
        chunks.append(chunk)
    return b"".join(chunks)


async def _pdf_body(request: Request) -> bytes:
    if request.headers.get("content-type","").split(";",1)[0].lower()!="application/pdf":
        raise WebError("AMEX_PDF_CONTENT_TYPE_REQUIRED",415)
    chunks,size=[],0
    async for chunk in request.stream():
        size+=len(chunk)
        if size>amex_pdf.MAX_PDF_BYTES:
            raise WebError("IMPORT_TOO_LARGE",413)
        chunks.append(chunk)
    return b"".join(chunks)


async def _image_body(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() not in {"image/png", "image/jpeg"}:
        raise WebError("IMAGE_CONTENT_TYPE_REQUIRED", 415)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 8 * 1024 * 1024:
            raise WebError("IMAGE_TOO_LARGE", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def create_app(settings: Settings | None = None, *, database=None, environ=None, image_store=None) -> FastAPI:
    settings = settings or Settings.from_env(environ)
    config = WebSettings.from_env(settings, environ)
    sessions = Sessions(config.auth_file)
    bank_admin_users = bank_admin.admin_names(environ)
    analysis_lock = asyncio.Lock()
    bank_authorizations = bank_admin.Authorizations()
    plan_move_secret = secrets.token_bytes(32)
    amex_preview_secret = secrets.token_bytes(32)
    own_database = database is None
    database = database or create_database(settings)
    images = image_store or ImageStore(settings)

    async def clean_images():
        while True:
            await asyncio.sleep(60)
            try:
                await run_in_threadpool(images.purge_expired)
                await run_in_threadpool(sync_service.purge_expired, database)
                await run_in_threadpool(bank_reconcile_web.purge_expired_reviews, database)
            except Exception:
                logging.getLogger("household_finance").warning("PRIVATE_DRAFT_CLEANUP_FAILED")

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(images.purge_expired)
        await run_in_threadpool(sync_service.purge_expired, database)
        await run_in_threadpool(bank_reconcile_web.purge_expired_reviews, database)
        cleanup = asyncio.create_task(clean_images())
        try:
            yield
        finally:
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup
            if own_database:
                database.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.sessions = sessions
    app.state.database = database
    app.state.image_jobs = images
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[config.host])

    @app.middleware("http")
    async def private_responses(request, call_next):
        try:
            if config.secure_cookie and request.url.scheme != "https":
                response = _reply({"error": "HTTPS_REQUIRED"}, 403)
            else:
                response = await call_next(request)
        except Exception:
            # Do not let raw driver/validation failures reach access/error logs.
            response = _reply({"error": "REQUEST_FAILED"}, 500)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(WebError)
    async def web_error(_request, error):
        return _reply({"error": error.code}, error.status)

    @app.exception_handler(AuthError)
    async def auth_error(_request, error):
        code = str(error)
        return _reply({"error": code}, 429 if code == "AUTH_TRY_LATER" else 401)

    @app.exception_handler(ImportFailure)
    async def import_error(_request, error):
        conflict = any(part in error.code for part in ("CONFLICT", "STALE", "EXPIRED"))
        return _reply({"error": error.code}, 409 if conflict else 400)

    @app.exception_handler(DatabaseError)
    async def database_error(_request, _error):
        return _reply({"error": "DATABASE_OPERATION_FAILED"}, 503)

    @app.exception_handler(ImageError)
    async def image_error(_request, error):
        code = error.code
        status = 404 if code in {"IMAGE_JOB_NOT_FOUND", "IMAGE_JOB_EXPIRED"} else 400
        if code == "IMAGE_TOO_LARGE":
            status = 413
        return _reply({"error": code}, status)

    @app.exception_handler(sync_service.SyncError)
    async def sync_error(_request, error):
        return _reply({"error": error.code}, error.status)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def invalid_input(_request, _error):
        return _reply({"error": "INVALID_REQUEST"}, 400)

    def require_origin(request):
        if (
            request.headers.get("origin") != config.origin
            or request.headers.get("x-household-request") != "1"
        ):
            raise WebError("REQUEST_ORIGIN_DENIED", 403)

    def current_user(request: Request):
        session = sessions.get(request.cookies.get(COOKIE))
        if request.method not in {"GET", "HEAD"}:
            require_origin(request)
            if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), session["csrf"]):
                raise WebError("REQUEST_CSRF_DENIED", 403)
        return session

    def require_bank_admin(user=Depends(current_user)):
        if user["username"] not in bank_admin_users:
            raise WebError("BANKING_ADMIN_REQUIRED",403)
        return user

    @app.get("/", response_class=HTMLResponse)
    def index():
        return files("household_finance").joinpath("static/index.html").read_text(encoding="utf-8")

    @app.get("/assets/{name}")
    def asset(name: str):
        types = {"app.js": "application/javascript", "image-import.js": "application/javascript",
                 "extension-sync.js": "application/javascript", "panel-tabs.js": "application/javascript",
                 "budget.js": "application/javascript",
                 "spending-trends.js": "application/javascript",
                 "spending.js": "application/javascript",
                 "financial-history.js": "application/javascript",
                 "amex-import.js": "application/javascript",
                 "bank-reconcile.js": "application/javascript",
                 "local-analysis.js": "application/javascript",
                 "bank-admin.js": "application/javascript",
                 "status-strip.js": "application/javascript",
                 "theme.js": "application/javascript", "preparedness.js": "application/javascript",
                 "logo.svg": "image/svg+xml",
                 "app.css": "text/css"}
        types["savings.js"] = "application/javascript"
        if name not in types:
            raise WebError("NOT_FOUND", 404)
        return Response(files("household_finance").joinpath("static", name).read_bytes(), media_type=types[name])

    @app.post("/api/login")
    async def login(request: Request):
        require_origin(request)
        value = LoginInput.model_validate_json(await _body(request, 8192))
        token, session = await run_in_threadpool(
            sessions.login, value.username, value.password,
            request.client.host if request.client else "unknown",
        )
        response = _reply({"username": session["username"], "csrf": session["csrf"]})
        response.set_cookie(COOKIE, token, httponly=True, secure=config.secure_cookie,
                            samesite="strict", max_age=sessions.lifetime, path="/")
        return response

    @app.get("/api/session")
    def session(user=Depends(current_user)):
        return _reply({"username": user["username"], "csrf": user["csrf"],
                       "today": datetime.now(ZoneInfo("Europe/Stockholm")).date()})

    @app.post("/api/logout")
    def logout(request: Request, _user=Depends(current_user)):
        sessions.logout(request.cookies.get(COOKIE))
        response = _reply({"ok": True})
        response.delete_cookie(COOKIE, path="/", secure=config.secure_cookie, httponly=True, samesite="strict")
        return response

    def amex_error(exc):
        code=str(exc)
        return WebError(code if re.fullmatch(r"AMEX_[A-Z0-9_]+",code) else "AMEX_FILE_INVALID",
                        409 if code in {"AMEX_REFERENCE_CONFLICT","AMEX_PREVIEW_EXPIRED",
                                        "AMEX_PREVIEW_STALE","AMEX_OVERLAP_REVIEW_REQUIRED"} else 400)

    @app.post("/api/spending/amex/preview")
    async def amex_preview(request: Request, user=Depends(current_user)):
        value=AmexPreviewInput.model_validate_json(await _body(request, 8*1024*1024))
        try:
            def prepare():
                payload,skipped=amex_csv.parse_activity(value.csv_text,date_order=value.date_order,
                    positive_charges=value.positive_charges)
                report=amex_import.preview_csv(database,payload)
                report["duplicates_in_file"]=skipped
                if not report["counts"]["conflict"]:
                    report["preview_token"]=amex_csv.token(amex_preview_secret,user["username"],
                        value.csv_text+"\x00"+report["fingerprint"],value.date_order,value.positive_charges)
                return report
            return _reply(await run_in_threadpool(prepare))
        except ValueError as exc:
            raise amex_error(exc) from None

    @app.post("/api/spending/amex/commit")
    async def amex_commit(request: Request, user=Depends(current_user)):
        value=AmexCommitInput.model_validate_json(await _body(request,8*1024*1024))
        try:
            amex_csv.verify_token(amex_preview_secret,user["username"],
                value.csv_text+"\x00"+value.fingerprint,value.date_order,value.positive_charges,value.preview_token)
            def commit():
                payload,_=amex_csv.parse_activity(value.csv_text,date_order=value.date_order,
                    positive_charges=value.positive_charges)
                return amex_import.commit_csv(database,payload,value.fingerprint)
            return _reply(await run_in_threadpool(commit))
        except ValueError as exc:
            raise amex_error(exc) from None

    def amex_plan(request):
        plan=request.headers.get("x-amex-plan") or None
        if plan is not None and not re.fullmatch(r"[a-f0-9-]{36}",plan):
            raise WebError("AMEX_PLAN_INVALID")
        return plan

    @app.post("/api/spending/amex/pdf/preview")
    async def amex_pdf_preview(request: Request, user=Depends(current_user)):
        plan=amex_plan(request)
        raw=await _pdf_body(request)
        try:
            def prepare():
                statement=amex_pdf.parse_pdf(raw)
                report=amex_import.preview_pdf(database,statement,plan)
                if not report["counts"]["conflict"] and report["invoice"]["action"]!="conflict":
                    context=sha256(raw).hexdigest()+":"+(plan or "")+":"+report["fingerprint"]
                    report["preview_token"]=amex_csv.token(amex_preview_secret,user["username"],context,"pdf",True)
                return report
            return _reply(await run_in_threadpool(prepare))
        except ValueError as exc:
            raise amex_error(exc) from None

    @app.post("/api/spending/amex/pdf/commit")
    async def amex_pdf_commit(request: Request, user=Depends(current_user)):
        plan=amex_plan(request)
        raw=await _pdf_body(request)
        fingerprint=request.headers.get("x-amex-fingerprint","")
        token=request.headers.get("x-amex-preview","")
        if not re.fullmatch(r"[a-f0-9]{64}",fingerprint):
            raise WebError("AMEX_PREVIEW_INVALID")
        try:
            context=sha256(raw).hexdigest()+":"+(plan or "")+":"+fingerprint
            amex_csv.verify_token(amex_preview_secret,user["username"],context,"pdf",True,token)
            def commit():
                statement=amex_pdf.parse_pdf(raw)
                return amex_import.commit_pdf(database,statement,plan,user["username"],fingerprint)
            return _reply(await run_in_threadpool(commit))
        except ValueError as exc:
            raise amex_error(exc) from None

    @app.get("/api/status-summary")
    def status_summary(_user=Depends(current_user)):
        from .invoice_allocation import project,mark_overview
        from .financial_history import history_report
        from .status_summary import bill_counts,mini_history
        from .banking_cli import BANKS,read_bank_session,retry_active
        end=datetime.now(ZoneInfo("Europe/Stockholm")).date()
        verified=verified_plan_bindings(settings)
        with database.session() as db:
            archived=set(db.scalars(select(PlanArchive.account_id)))
            plans=[p.id for p in db.scalars(select(Account)) if p.id not in archived]
        projected,inbox,assignments=project({pid:load_account_data(database,pid) for pid in plans},
                                            as_of=end,verified_plans=verified)
        views={pid:mark_overview(build_overview(data["records"],data["collections"],
                        as_of=end,days=30,buffer_minor=0),assignments) for pid,data in projected.items()}
        pending=mark_overview(build_overview(inbox,[],as_of=end,days=30,buffer_minor=0),assignments)
        forecasts={alias:views[pid] for pid,alias in verified.items() if alias and pid in views}
        report=history_report(database,end,30,forecasts=forecasts)
        banks=[]
        try:
            with bank_reconcile_web.bank_lock(settings) as root:
                for bank in BANKS:
                    stored=read_bank_session(root,bank)
                    if stored:
                        result=stored.get("last_sync_result") or {}
                        banks.append({"bank":bank,"valid_until":stored["valid_until"],
                            "last_sync_on":stored.get("last_sync_on"),"auto_sync":stored.get("auto_sync",True),
                            "last_sync_error":bool(result.get("error")),"retry_not_before":retry_active(stored)})
        except (ValueError,OSError):
            banks=None
        return _reply({"today":end.isoformat(),"counts":bill_counts([*views.values(),pending],end),
                       "history":mini_history(report),"banks":banks})

    @app.post("/api/local-analysis")
    async def local_review(month: str, _user=Depends(current_user)):
        from .local_analysis import evidence, review
        period = budget_month(month)
        try:
            facts = await run_in_threadpool(evidence, database, period)
        except ValueError:
            raise WebError("INVALID_SPENDING_REPORT") from None
        return _reply(await review(os.environ if environ is None else environ, facts, analysis_lock))

    @app.get("/api/financial-history/transactions")
    def history_transactions(days: int = 90, month: str = "", account_id: str = "", offset: int = 0,
                             match_filter: Literal["all", "shared", "paired", "unpaired"] = "all",
                             _user=Depends(current_user)):
        if days not in {30, 90, 180, 365} or offset < 0 or (month and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month)):
            raise WebError("INVALID_FORECAST_SETTINGS")
        from .financial_history import flow_transactions
        today = datetime.now(ZoneInfo("Europe/Stockholm")).date()
        return _reply(flow_transactions(database, today, days, month, account_id, offset, match_filter))

    @app.get("/api/financial-history")
    def history(days: int=90, _user=Depends(current_user)):
        if days not in {30,90,180,365}:
            raise WebError("INVALID_FORECAST_SETTINGS")
        from .financial_history import history_report
        from .invoice_allocation import project
        end=datetime.now(ZoneInfo("Europe/Stockholm")).date()
        verified=verified_plan_bindings(settings)
        with database.session() as db:
            archived=set(db.scalars(select(PlanArchive.account_id)))
            plans=[p.id for p in db.scalars(select(Account)) if p.id not in archived]
        bundles={pid:load_account_data(database,pid) for pid in plans}
        projected,inbox,_=project(bundles,as_of=end,verified_plans=verified)
        forecasts={}
        views={pid:build_overview(data["records"],data["collections"],as_of=end,days=30,buffer_minor=0)
               for pid,data in projected.items()}
        for pid,alias in verified.items():
            if alias and pid in views:forecasts[alias]=views[pid]
        from .forecast import _payment_schedule
        pending=build_overview(inbox,[],as_of=end,days=30,buffer_minor=0)
        # Sum known obligations regardless of whether a physical balance or
        # debit account is available. This is not a forecast of the balance.
        events=[event for view in [*views.values(),pending] for event in view["events"]
                if event["kind"]!="unverified_booking"]
        schedule=_payment_schedule(events,end,end+timedelta(days=30),[],[])
        return _reply(history_report(database,end,days,forecasts=forecasts,unassigned=len(inbox),
                                     needs=schedule["daily"]))

    def budget_month(value):
        try:
            month = date.fromisoformat(value + "-01")
            if len(value) != 7 or month.year > 9998:
                raise ValueError
            return month
        except ValueError:
            raise WebError("INVALID_MONTH") from None

    @app.get("/api/budget")
    def budget_report(month: str, _user=Depends(current_user)):
        return _reply(monthly_budget(database, budget_month(month)))

    @app.get("/api/savings")
    def savings_list(_user=Depends(current_user)):
        return _reply(savings.list_proposals(database))

    @app.put("/api/savings/{key}")
    def savings_register(key: UUID, quote: savings.Quote, _user=Depends(current_user)):
        if not savings.register(database, key, quote):
            raise WebError("PROPOSAL_ID_CONFLICT", 409)
        return _reply({"ok": True})

    @app.post("/api/savings/{key}/decision")
    def savings_decision(key: UUID, body: savings.Decision, _user=Depends(current_user)):
        if not savings.decide(database, key, body):
            raise WebError("PROPOSAL_CHANGED", 409)
        return _reply({"ok": True})

    @app.post("/api/budget/targets")
    def budget_target(body: BudgetTargetInput, _user=Depends(current_user)):
        category = body.category.strip()
        if not category:
            raise WebError("INVALID_REQUEST")
        set_target(database, budget_month(body.month), category, body.amount_minor)
        return _reply({"ok": True})

    @app.get("/api/spending-trends")
    def trends(month: str, periods: int = 3, account_id: str | None = None, _user=Depends(current_user)):
        from .spending_trends import spending_trends
        try:
            return _reply(spending_trends(database, budget_month(month), periods, account_id))
        except ValueError:
            raise WebError("INVALID_SPENDING_REPORT") from None

    @app.get("/api/spending")
    def spending_report(month: str, _user=Depends(current_user)):
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise WebError("INVALID_MONTH")
        try:
            start = date.fromisoformat(month + "-01")
            return _reply(monthly_details(database, start.year, start.month))
        except ValueError:
            raise WebError("INVALID_SPENDING_REPORT") from None

    @app.post("/api/spending/{transaction_id}/classification")
    def spending_classification(transaction_id: str, body: SpendingClassificationInput,
                                _user=Depends(current_user)):
        if not re.fullmatch(r"[0-9a-f-]{36}", transaction_id):
            raise WebError("INVALID_REQUEST")
        try:
            classify_transaction(database, transaction_id, body.event_type, body.category,
                                 remember_merchant=body.remember_merchant,forget_merchant=body.forget_merchant)
        except ValueError:
            raise WebError("INVALID_SPENDING_CLASSIFICATION") from None
        return _reply({"ok": True})

    def bank_review_call(action):
        try:
            return _reply(action())
        except (ImportFailure, DatabaseError):
            raise
        except (ValueError, RuntimeError) as exc:
            code = str(exc)
            if not re.fullmatch(r"(?:BANKING|ENABLE_BANKING|SESSION|CONFIG)_[A-Z0-9_]+",code):
                code = "BANKING_COMMAND_FAILED"
            raise WebError(code, 409 if code in {"BANKING_BUSY","BANKING_RECONCILE_STALE",
                                                "BANKING_RECONCILE_SELECTION_CONFLICT"} else 400) from None

    def plan_admin_call(action):
        try:
            return _reply(action())
        except DatabaseError:
            raise
        except ValueError as exc:
            code=str(exc)
            raise WebError(code if re.fullmatch(r"(?:PLAN|BANKING|SESSION|CONFIG|SYNC)_[A-Z0-9_]+",code) else "PLAN_ACTION_FAILED",409) from None

    @app.post("/api/bank-admin/plans")
    def create_plan(body: AccountInput,_user=Depends(require_bank_admin)):
        return plan_admin_call(lambda: plan_admin.create(database,body.alias))

    @app.post("/api/bank-admin/plans/{account_id}/rename")
    def rename_plan(account_id:str,body:AccountInput,_user=Depends(require_bank_admin)):
        return plan_admin_call(lambda: plan_admin.rename(database,account_id,body.alias))

    @app.post("/api/bank-admin/plans/{account_id}/archive")
    def archive_plan(account_id:str,body:PlanArchiveInput,_user=Depends(require_bank_admin)):
        return plan_admin_call(lambda: plan_admin.set_archived(database,settings,account_id,body.archived))

    @app.post("/api/bank-admin/plan-move/preview")
    def plan_move_preview(body:PlanMoveInput,user=Depends(require_bank_admin)):
        return plan_admin_call(lambda: plan_transfer.preview(database,settings,
            body.source_plan_id,body.target_plan_id,body.source,user["username"],plan_move_secret))

    @app.post("/api/bank-admin/plan-move/commit")
    def plan_move_commit(body:PlanMoveCommitInput,user=Depends(require_bank_admin)):
        return plan_admin_call(lambda: plan_transfer.commit(database,settings,
            body.source_plan_id,body.target_plan_id,body.source,user["username"],plan_move_secret,
            body.fingerprint,body.preview_token))

    @app.get("/api/bank-admin")
    def bank_admin_status(_user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_admin.status(database,settings))

    @app.post("/api/bank-admin/{bank}/auto")
    def bank_admin_auto(bank: Literal["seb","nordea"], body: BankAdminAutoInput,
                        _user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_admin.set_auto(settings,bank,body.enabled))

    @app.post("/api/bank-admin/{bank}/bind")
    def bank_admin_bind(bank: Literal["seb","nordea"], body: BankAdminBindingInput,
                        _user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_admin.bind(database,settings,bank,body.account_alias,body.plan_id))

    @app.post("/api/bank-admin/{bank}/unlink")
    def bank_admin_unlink(bank: Literal["seb","nordea"], body: BankAdminBindingInput,
                          _user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_admin.unlink(settings,bank,body.account_alias,body.plan_id))

    @app.post("/api/bank-admin/{bank}/sync")
    def bank_admin_sync(bank: Literal["seb","nordea","all"], _user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_admin.sync(database,settings,bank,environ))

    @app.post("/api/bank-admin/{bank}/authorize")
    def bank_admin_authorize(bank: Literal["seb","nordea"],user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_authorizations.start(settings,bank,user["username"],environ))

    @app.post("/api/bank-admin/{bank}/callback")
    def bank_admin_callback(bank: Literal["seb","nordea"],body: BankAdminCallbackInput,
                            user=Depends(require_bank_admin)):
        return bank_review_call(lambda: bank_authorizations.finish(settings,bank,user["username"],body.callback_url,environ))

    @app.post("/api/bank-reconcile/preview")
    async def bank_review_preview(request: Request, user=Depends(current_user)):
        value=BankReviewInput.model_validate_json(await _body(request,8192))
        return await run_in_threadpool(bank_review_call, lambda: bank_reconcile_web.preview_review(
            database, settings, value.account_id,user["username"],days=value.days,environ=environ))

    @app.post("/api/bank-reconcile/commit")
    async def bank_review_commit(request: Request, user=Depends(current_user)):
        value=BankReviewCommitInput.model_validate_json(await _body(request,65536))
        return await run_in_threadpool(bank_review_call, lambda: bank_reconcile_web.commit_review(
            database,settings,value.account_id,user["username"],value.preview_id,
            [s.model_dump() for s in value.selections]))

    @app.get("/api/accounts")
    def accounts(_user=Depends(current_user)):
        with database.session() as session:
            rows = session.scalars(select(Account).order_by(Account.alias)).all()
            archived=set(session.scalars(select(PlanArchive.account_id)))
            return _reply({"accounts": [{"id": row.id, "alias": row.alias} for row in rows if row.id not in archived],
                           "archived_accounts":[{"id": row.id, "alias": row.alias} for row in rows if row.id in archived]})

    @app.post("/api/accounts")
    async def add_account(request: Request, _user=Depends(current_user)):
        value = AccountInput.model_validate_json(await _body(request, 8192))
        if not value.alias.strip() or "\x00" in value.alias:
            raise WebError("INVALID_ACCOUNT_ALIAS")
        def save():
            with database.session() as session:
                row = Account(alias=value.alias)
                session.add(row)
                session.flush()
                return {"id": row.id, "alias": row.alias}
        return _reply(await run_in_threadpool(save), 201)

    @app.post("/api/import/preview")
    async def preview(request: Request, account_id: str, confirm_account_mapping: bool = False,
                      user=Depends(current_user)):
        raw = await _body(request)
        result = await run_in_threadpool(partial(
            preview_import, database, raw, account_id, user["username"],
            confirm_account_mapping=confirm_account_mapping,
        ))
        return _reply(result)

    @app.post("/api/import/commit")
    async def commit(request: Request, user=Depends(current_user)):
        value = CommitInput.model_validate_json(await _body(request, 8192))
        def commit_json():
            with database.session() as session:
                preview = session.get(ImportPreview, value.preview_id)
                if (preview is not None and preview.actor == user["username"]
                        and preview.payload.get("parser_version") == "image-review-v1"):
                    raise ImportFailure("IMAGE_PREVIEW_REQUIRES_IMAGE_ROUTE")
                if (preview is not None and preview.actor == user["username"]
                        and preview.payload.get("parser_version") in {sync_service.SYNC_PARSER_VERSION, sync_service.AUTO_PARSER_VERSION}):
                    raise ImportFailure("SYNC_PREVIEW_REQUIRES_SYNC_ROUTE")
                if (preview is not None and preview.payload.get("parser_version")==bank_reconcile_web.PARSER):
                    raise ImportFailure("BANK_RECONCILE_PREVIEW_REQUIRES_BANK_ROUTE")
            return commit_import(database, value.preview_id, user["username"])
        return _reply(await run_in_threadpool(commit_json))

    @app.post("/api/image-import/jobs")
    async def image_upload(request: Request, user=Depends(current_user)):
        query = dict(request.query_params)
        if query.get("source_account_alias") == "":
            query["source_account_alias"] = None
        context = ImageUploadInput.model_validate(query)
        if context.view_type != "invoices" and context.source_account_alias is None:
            raise WebError("IMAGE_SOURCE_ACCOUNT_REQUIRED")
        def account_exists():
            with database.session() as session:
                return session.get(Account, context.account_id) is not None
        if not await run_in_threadpool(account_exists):
            raise WebError("ACCOUNT_NOT_FOUND", 404)
        raw = await _image_body(request)
        receipt = await run_in_threadpool(
            image_receipt, database, context.bank, context.source_user_alias,
            context.account_id, sha256(raw).hexdigest(),
        )
        if receipt is not None:
            return _reply({"already_imported": True, "receipt": receipt})
        job = await run_in_threadpool(images.create, raw, user["username"], context.model_dump())
        return _reply({"already_imported": False, "job": _public_image_job(job)}, 201)

    @app.get("/api/image-import/examples/{name}")
    def image_example(name: str, _user=Depends(current_user)):
        if name not in {"seb-invoice.png", "nordea-payment.png"}:
            raise WebError("NOT_FOUND", 404)
        raw = files("household_finance").joinpath("demo", name).read_bytes()
        return Response(raw, media_type="image/png", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/image-import/jobs/{job_id}")
    def image_job(job_id: str, user=Depends(current_user)):
        return _reply({"job": _public_image_job(images.get(job_id, user["username"]))})

    @app.get("/api/image-import/jobs/{job_id}/image")
    def image_content(job_id: str, user=Depends(current_user)):
        return Response(images.image(job_id, user["username"]), media_type="image/png")

    @app.get("/api/image-import/jobs/{job_id}/candidates")
    def image_candidates(job_id: str, record_type: str, user=Depends(current_user)):
        job = images.get(job_id, user["username"])
        return _reply({"records": candidates(database, job, record_type)})

    @app.post("/api/image-import/jobs/{job_id}/preview")
    async def image_preview(job_id: str, request: Request, user=Depends(current_user)):
        actor = user["username"]
        job = await run_in_threadpool(images.get, job_id, actor)
        payload = await _body(request)
        # A changed review invalidates the previous commit button server-side too.
        await run_in_threadpool(images.set_preview, job_id, actor, None)
        result = await run_in_threadpool(preview_image_review, database, job, payload, actor)
        await run_in_threadpool(images.set_preview, job_id, actor, result["preview_id"])
        return _reply(result)

    @app.post("/api/image-import/jobs/{job_id}/commit")
    async def image_commit(job_id: str, request: Request, user=Depends(current_user)):
        value = CommitInput.model_validate_json(await _body(request, 8192))
        actor = user["username"]
        try:
            job = await run_in_threadpool(images.get, job_id, actor)
        except ImageError as error:
            if error.code not in {"IMAGE_JOB_NOT_FOUND", "IMAGE_JOB_EXPIRED"}:
                raise
            job = None
        receipt = await run_in_threadpool(commit_image_review, database, job, value.preview_id, actor)
        if job is not None:
            await run_in_threadpool(images.delete, job_id, actor)
        return _reply(receipt)

    @app.delete("/api/image-import/jobs/{job_id}")
    def image_cancel(job_id: str, user=Depends(current_user)):
        images.delete(job_id, user["username"])
        return _reply({"ok": True})

    @app.get("/api/extension-sync/capabilities")
    def sync_capabilities(user=Depends(current_user)):
        return _reply({"capabilities": sync_service.list_capabilities(database, user["username"])})

    @app.post("/api/extension-sync/capabilities")
    async def sync_issue(request: Request, user=Depends(current_user)):
        if not config.secure_cookie:
            raise WebError("SYNC_HTTPS_REQUIRED", 403)
        value = SyncCapabilityInput.model_validate_json(await _body(request, 8192))
        return _reply(await run_in_threadpool(
            sync_service.issue_capability, database, value.model_dump(), user["username"],
        ), 201)

    @app.delete("/api/extension-sync/capabilities/{capability_id}")
    def sync_revoke(capability_id: str, user=Depends(current_user)):
        return _reply(sync_service.revoke_capability(database, capability_id, user["username"]))

    @app.post("/api/extension-sync/capabilities/{capability_id}/reveal")
    async def sync_reveal(capability_id: str, request: Request, user=Depends(current_user)):
        if not config.secure_cookie:
            raise WebError("SYNC_HTTPS_REQUIRED", 403)
        sync_service.parse_input(await _body(request, 8192), sync_service.RevealInput, maximum=8192)
        return _reply(await run_in_threadpool(
            sync_service.reveal_capability, database, capability_id, user["username"],
        ))

    @app.post("/api/extension-sync/capabilities/{capability_id}/replace")
    async def sync_replace(capability_id: str, request: Request, user=Depends(current_user)):
        if not config.secure_cookie:
            raise WebError("SYNC_HTTPS_REQUIRED", 403)
        raw = await _body(request, 8192)
        return _reply(await run_in_threadpool(
            sync_service.replace_capability, database, capability_id, raw, user["username"],
        ), 201)

    @app.post("/api/extension-sync/observations")
    async def sync_receive(request: Request):
        # This upload-only boundary never borrows a household browser session.
        # Reading/reviewing/committing requires the separate cookie+CSRF routes.
        if request.url.scheme != "https":
            raise WebError("SYNC_HTTPS_REQUIRED", 403)
        authorizations = request.headers.getlist("authorization")
        if request.headers.get("cookie") or len(authorizations) != 1:
            raise WebError("SYNC_AUTH_REQUIRED", 401)
        match = re.fullmatch(r"Bearer (hf_sync_[A-Za-z0-9_-]{43})", authorizations[0])
        if match is None:
            raise WebError("SYNC_AUTH_REQUIRED", 401)
        raw = await _body(request, sync_service.MAX_SYNC_BYTES)
        result = await run_in_threadpool(sync_service.receive_observation, database, match[1], raw)
        return _reply(result, 200 if result["replayed"] else 201)

    @app.get("/api/extension-sync/drafts")
    def sync_drafts(account_id: str | None = None, user=Depends(current_user)):
        return _reply({"drafts": sync_service.list_drafts(database, user["username"], account_id)})

    @app.get("/api/extension-sync/drafts/{draft_id}")
    def sync_draft(draft_id: str, user=Depends(current_user)):
        return _reply({"draft": sync_service.get_draft(database, draft_id, user["username"])})

    @app.get("/api/extension-sync/drafts/{draft_id}/candidates")
    def sync_candidates(draft_id: str, record_type: str, user=Depends(current_user)):
        return _reply({"records": sync_service.draft_candidates(database, draft_id, user["username"], record_type)})

    @app.post("/api/extension-sync/drafts/{draft_id}/preview")
    async def sync_preview(draft_id: str, request: Request, user=Depends(current_user)):
        payload = await _body(request)
        return _reply(await run_in_threadpool(
            sync_service.preview_draft, database, draft_id, payload, user["username"],
        ))

    @app.post("/api/extension-sync/drafts/{draft_id}/commit")
    async def sync_commit(draft_id: str, request: Request, user=Depends(current_user)):
        value = CommitInput.model_validate_json(await _body(request, 8192))
        return _reply(await run_in_threadpool(
            sync_service.commit_draft, database, draft_id, value.preview_id, user["username"],
        ))

    @app.delete("/api/extension-sync/drafts/{draft_id}")
    def sync_discard(draft_id: str, user=Depends(current_user)):
        return _reply(sync_service.discard_draft(database, draft_id, user["username"]))

    @app.get("/api/overview")
    def overview(account_id: str, as_of: date | None = None, days: int = 30,
                 buffer_minor: int = 200000, _user=Depends(current_user)):
        if days not in {30, 60, 90} or not 0 <= buffer_minor <= 2**63 - 1:
            raise WebError("INVALID_FORECAST_SETTINGS")
        selected_day=as_of or datetime.now(ZoneInfo("Europe/Stockholm")).date()
        from collections import Counter
        from .invoice_allocation import project,mark_overview
        with database.session() as db:
            archived=set(db.scalars(select(PlanArchive.account_id)))
            plans=[(p.id,p.alias) for p in db.scalars(select(Account).order_by(Account.alias)) if p.id not in archived]
        bundles={pid:load_account_data(database,pid) for pid,_ in plans}
        verified=verified_plan_bindings(settings)
        projected,inbox,assignments=project(bundles,as_of=selected_day,verified_plans=verified)
        def individual(pid):
            data=projected.get(pid)
            if data is None: # archived plans remain readable as stored history
                data=load_account_data(database,pid)
            result=build_overview(data["records"],data["collections"],
                                  as_of=selected_day,days=days,buffer_minor=buffer_minor)
            result["revision"]=data["revision"]
            result["synthetic_only"]=data.get("synthetic_only",False)
            result["account_id"]=pid
            result["account_alias"]=data["account_alias"]
            result["record_counts"]=dict(Counter(r["record_type"] for r in data["records"]))
            return mark_overview(result,assignments)
        unassigned=None
        if inbox:
            unassigned=mark_overview(build_overview(inbox,[],as_of=selected_day,days=days,
                                                     buffer_minor=buffer_minor),assignments)
        if account_id=="all":
            return _reply({"view_mode":"all_plans","as_of":selected_day.isoformat(),
                           "days":days,"plans":[{"id":pid,"alias":alias,"overview":individual(pid)}
                                                for pid,alias in plans],"unassigned":unassigned})
        result=individual(account_id)
        result["unassigned"]=unassigned
        return _reply(result)

    return app


def verified_plan_bindings(settings):
    # No bank API call: read the private existing binding metadata.
    from .banking_cli import BANKS,read_bank_session
    from .bank_reconcile_web import bank_lock
    verified={}
    try:
        with bank_lock(settings) as root:
            for bank in BANKS:
                stored=read_bank_session(root,bank)
                if stored:
                    active={a["alias"] for a in stored["accounts"] if a["kind"]=="bank"}
                    for alias,pid in stored.get("balance_bindings",{}).items():
                        if alias in active:
                            if pid in verified:verified[pid]=None
                            else:verified[pid]=alias
    except (ValueError,OSError):
        verified={}
    return verified
