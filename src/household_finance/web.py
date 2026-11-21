"""Authenticated private panel; imports write only to this application's DB."""

from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime
from functools import partial
from importlib.resources import files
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
from .import_schema import ImportError as ImportFailure
from .import_service import commit_import, load_account_data, preview_import
from .models import Account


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


def create_app(settings: Settings | None = None, *, database=None, environ=None) -> FastAPI:
    settings = settings or Settings.from_env(environ)
    config = WebSettings.from_env(settings, environ)
    sessions = Sessions(config.auth_file)
    own_database = database is None
    database = database or create_database(settings)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if own_database:
            database.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.sessions = sessions
    app.state.database = database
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

    @app.get("/", response_class=HTMLResponse)
    def index():
        return files("household_finance").joinpath("static/index.html").read_text(encoding="utf-8")

    @app.get("/assets/{name}")
    def asset(name: str):
        types = {"app.js": "application/javascript", "app.css": "text/css"}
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

    @app.get("/api/accounts")
    def accounts(_user=Depends(current_user)):
        with database.session() as session:
            rows = session.scalars(select(Account).order_by(Account.alias)).all()
            return _reply({"accounts": [{"id": row.id, "alias": row.alias} for row in rows]})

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
        return _reply(await run_in_threadpool(commit_import, database, value.preview_id, user["username"]))

    @app.get("/api/overview")
    def overview(account_id: str, as_of: date | None = None, days: int = 30,
                 buffer_minor: int = 200000, _user=Depends(current_user)):
        if days not in {30, 60, 90} or not 0 <= buffer_minor <= 2**63 - 1:
            raise WebError("INVALID_FORECAST_SETTINGS")
        data = load_account_data(database, account_id)
        result = build_overview(
            data["records"], data["collections"],
            as_of=as_of or datetime.now(ZoneInfo("Europe/Stockholm")).date(),
            days=days, buffer_minor=buffer_minor,
        )
        result["revision"] = data["revision"]
        result["synthetic_only"] = data.get("synthetic_only", False)
        return _reply(result)

    return app
