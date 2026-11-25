"""Opt-in, read-only Enable Banking adapter. Never logs provider payloads."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import re
import logging

import httpx

API = "https://api.enablebanking.com/"


def _private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("SESSION_DIRECTORY_NOT_PRIVATE")


def save_session(directory: Path, session: dict) -> Path:
    """Persist only session metadata, atomically and with owner-only permissions."""
    if (not isinstance(session, dict) or not isinstance(session.get("session_id"), str)
            or not session["session_id"] or not isinstance(session.get("accounts", []), list)):
        raise ValueError("INVALID_SESSION")
    _private_dir(directory)
    path = directory / "enable-banking-session.json"
    temporary = directory / f".{secrets.token_hex(12)}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(session, stream, ensure_ascii=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def load_session(directory: Path) -> dict:
    path = directory / "enable-banking-session.json"
    _private_dir(directory)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("SESSION_FILE_NOT_PRIVATE")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("INVALID_SESSION_FILE") from None
    if not isinstance(data, dict) or not isinstance(data.get("session_id"), str):
        raise ValueError("INVALID_SESSION_FILE")
    return data


class EnableBankingClient:
    def __init__(self, token, *, transport=None, base_url: str = API):
        if not token:
            raise ValueError("MISSING_AUTH")
        self._token = token
        # HTTPX INFO logs include account paths; HTTP core DEBUG can expose headers.
        for name in ("httpx", "httpcore", "httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy"):
            logging.getLogger(name).setLevel(logging.CRITICAL + 1)
        self._client = httpx.Client(base_url=base_url, transport=transport, timeout=30, follow_redirects=False, trust_env=False)

    def close(self):
        self._client.close()

    def _request(self, method: str, path: str, *, params=None, body=None) -> dict:
        try:
            token = self._token() if callable(self._token) else self._token
            response = self._client.request(method, path, headers={"Authorization": f"Bearer {token}"}, params=params, json=body)
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError("ENABLE_BANKING_HTTP_" + str(exc.response.status_code)) from None
        except (httpx.HTTPError, ValueError):
            raise RuntimeError("ENABLE_BANKING_REQUEST_FAILED") from None
        if not isinstance(payload, dict):
            raise RuntimeError("ENABLE_BANKING_INVALID_RESPONSE")
        return payload

    def start_authorization(self, body: dict) -> dict:
        return self._request("POST", "/auth", body=body)

    def exchange_code(self, code: str) -> dict:
        return self._request("POST", "/sessions", body={"code": code})

    def transactions(self, account: dict, *, date_from=None, date_to=None, max_pages: int = 500) -> list[dict]:
        """Follow continuation_key cursors with loop/page bounds; no partial success."""
        if (not isinstance(account, dict) or not isinstance(account.get("uid"), str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", account["uid"])):
            raise ValueError("INVALID_ACCOUNT")
        rows, cursor, seen = [], None, set()
        for _ in range(max_pages):
            params = {"transaction_status": "BOOK"}
            if date_from is not None:
                params["date_from"] = date_from.isoformat()
            if date_to is not None:
                params["date_to"] = date_to.isoformat()
            if cursor:
                params["continuation_key"] = cursor
            page = self._request("GET", f"/accounts/{account['uid']}/transactions", params=params)
            batch = page.get("transactions")
            if not isinstance(batch, list):
                raise RuntimeError("ENABLE_BANKING_INVALID_RESPONSE")
            rows.extend(batch)
            if len(rows) > 100000:
                raise RuntimeError("ENABLE_BANKING_ROW_LIMIT")
            cursor = page.get("continuation_key")
            if cursor is None or cursor == "":
                return rows
            if not isinstance(cursor, str) or cursor in seen:
                raise RuntimeError("ENABLE_BANKING_PAGINATION_LOOP")
            seen.add(cursor)
        raise RuntimeError("ENABLE_BANKING_PAGE_LIMIT")


def _event(item: dict) -> str:
    # Intentionally conservative: generic unknown bookings are not categorized as spending.
    kind = str(item.get("transaction_type", "")).casefold()
    if kind in {"card", "purchase"}:
        return "purchase"
    return "unknown"


def adapt_transactions(items: list[dict], *, alias: str, kind: str = "bank", currency: str = "SEK") -> dict:
    """Map only booked rows; require stable entry_reference (never transaction_id fallback)."""
    mapped = []
    seen = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("status"), str) or item["status"].casefold() not in {"book", "booked", "booking"}:
            continue
        reference = item.get("entry_reference")
        amount = item.get("transaction_amount")
        if not isinstance(reference, str) or not reference.strip() or not isinstance(amount, dict):
            continue
        value = amount.get("amount")
        curr = amount.get("currency")
        try:
            booked = date.fromisoformat(item.get("booking_date", ""))
            numeric = Decimal(str(value))
        except (TypeError, ValueError, InvalidOperation):
            continue
        if not curr or curr != currency or not numeric.is_finite() or numeric == 0:
            continue
        direction = item.get("credit_debit_indicator")
        if isinstance(direction, str) and direction in {"DBIT", "CRDT"}:
            numeric = -abs(numeric) if direction == "DBIT" else abs(numeric)
        elif item["status"].casefold() == "book" or direction is not None:
            continue
        if abs(numeric) > Decimal("90000000000000") or numeric * 100 != (numeric * 100).to_integral_value():
            continue
        # Namespaced hash avoids exposing provider IDs while remaining stable for the source entry.
        source_id = hashlib.sha256(("enable-banking:" + reference).encode()).hexdigest()
        party = item.get("creditor" if numeric < 0 else "debtor")
        name = party.get("name") if isinstance(party, dict) else None
        remittance = item.get("remittance_information")
        if not isinstance(remittance, list):
            remittance = []
        merchant = name.strip() if isinstance(name, str) and name.strip() else next((x.strip() for x in remittance if isinstance(x, str) and x.strip()), "Okänd mottagare")
        merchant = " ".join(merchant.split()) or "Okänd mottagare"
        row = {"source_id": source_id, "merchant": merchant[:200], "booked_on": booked.isoformat(),
               "amount": str(numeric), "currency": curr, "type": _event(item) if numeric < 0 else "unknown"}
        if source_id in seen:
            if seen[source_id] != row:
                raise ValueError("CONFLICTING_ENTRY_REFERENCE")
            continue
        seen[source_id] = row
        mapped.append(row)
    return {"version": 1, "transport": "enable-banking", "account": {"alias": alias, "kind": kind, "currency": currency}, "transactions": mapped}
