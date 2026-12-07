"""Deterministic SEK observations with opt-in, loopback-only model review."""
import asyncio
import ipaddress
import json
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal

from .spending import EXPENSE_TYPES, monthly_details


@dataclass(frozen=True)
class LocalEndpoint:
    url: str
    model: str
    timeout: int


def read_endpoint(env):
    url = env.get("HOUSEHOLD_FINANCE_AI_URL", "")
    if not url:
        return None
    parts = urlsplit(url)
    if (parts.scheme not in {"http", "https"} or parts.username is not None or
            parts.password is not None or parts.query or parts.fragment or
            parts.path != "/v1/chat/completions" or not ipaddress.ip_address(parts.hostname or "").is_loopback):
        raise ValueError("INVALID_AI_CONFIG")
    if parts.port == 0:
        raise ValueError("INVALID_AI_PORT")
    model = env.get("HOUSEHOLD_FINANCE_AI_MODEL", "").strip()
    timeout = int(env.get("HOUSEHOLD_FINANCE_AI_TIMEOUT", "15"))
    if not model or len(model) > 128 or not 1 <= timeout <= 60:
        raise ValueError("INVALID_AI_CONFIG")
    return LocalEndpoint(url, model, timeout)


def observed(database, month):
    rows = monthly_details(database, month.year, month.month)["rows"]
    sek = [r for r in rows if r["currency"] == "SEK"]
    return {"bookings": len(sek), "unknown": sum(r["event_type"] == "unknown" for r in sek),
            "spending_minor": -sum(r["amount_minor"] for r in sek if r["event_type"] in EXPENSE_TYPES)}


def evidence(database, month):
    now = observed(database, month)
    facts = []
    if now["bookings"]:
        facts.append({"id":"observed_spending", "amount_minor":now["spending_minor"], "count":now["bookings"]})
    else:
        facts.append({"id":"missing_bookings"})
    if now["unknown"]:
        facts.append({"id":"unclassified", "count":now["unknown"]})
    if now["bookings"] and month.year > 1:
        prev = observed(database, month - timedelta(days=1))
        if prev["bookings"]:
            facts.append({"id":"observed_change", "amount_minor":now["spending_minor"] - prev["spending_minor"]})
    return facts


class ModelSelection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    priority: list[Literal["observed_spending", "missing_bookings", "unclassified", "observed_change"]] = Field(
        min_length=1, max_length=3)


async def prioritize(endpoint, facts, *, transport=None):
    # Entire prompt is generated from approved numeric facts and fixed IDs.
    prompt = [{"role":"system", "content":'Choose 1 to 3 supplied fact IDs for household review. '
               'Return only a JSON object with the single key "priority", an ordered array of IDs.'},
              {"role":"user", "content":json.dumps(facts, allow_nan=False)}]
    payload = {"model":endpoint.model, "messages":prompt, "temperature":0, "max_tokens":160}
    async with asyncio.timeout(endpoint.timeout):
        async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False,
                                     timeout=endpoint.timeout) as client:
            async with client.stream("POST", endpoint.url, json=payload, headers={"Accept-Encoding":"identity"}) as res:
                res.raise_for_status()
                if res.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ValueError("INVALID_AI_RESPONSE")
                body = bytearray()
                async for chunk in res.aiter_raw():
                    if len(chunk) + len(body) > 32768:
                        raise ValueError("INVALID_AI_RESPONSE")
                    body.extend(chunk)
    message = json.loads(body)["choices"][0]["message"]["content"]
    choice = ModelSelection.model_validate_json(message).priority
    valid = {f["id"] for f in facts}
    if len(set(choice)) != len(choice) or not set(choice) <= valid:
        raise ValueError("INVALID_AI_EVIDENCE")
    return choice


async def review(env, facts, lock):
    result = {"facts":facts, "priority":[], "model_status":"disabled"}
    try:
        endpoint = read_endpoint(env)
        if endpoint is None:
            return result
        if lock.locked():
            return {**result, "model_status":"busy"}
        async with lock:
            result["priority"] = await prioritize(endpoint, facts)
        result["model_status"] = "available"
    except (ValueError, TypeError, KeyError, IndexError, TimeoutError, httpx.HTTPError,
            ValidationError, RecursionError):
        result["model_status"] = "unavailable"
    return result
