"""Private screenshot drafts and bounded, local OCR; never a bank connection."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import threading
import time
import warnings
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from .config import ConfigurationError, _private_path


MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
MAX_IMAGE_EDGE = 8192
MAX_CANONICAL_BYTES = 64 * 1024 * 1024
MAX_OCR_BYTES = 256 * 1024
MAX_OCR_TEXT = 32_000
MAX_JOB_BYTES = 512 * 1024
JOB_TTL = timedelta(minutes=30)
MAX_ACTOR_JOBS = 10
MAX_ACTIVE_JOBS = 50
_JOB_ID = re.compile(r"^[a-f0-9]{32}$")
_OCR_SLOT = threading.Lock()
_VIEWS = {
    "invoices": "invoice", "payments": "payment", "direct_debits": "direct_debit",
    "booked_transactions": "booked_transaction", "balances": "balance",
}


class _NoImageDiagnostics(logging.Filter):
    def filter(self, _record):
        return False


_IMAGE_LOG_FILTER = _NoImageDiagnostics()


def _silence_image_diagnostics():
    # Pillow's PNG and EXIF diagnostics can include embedded private metadata.
    # Filter the emitting loggers, including direct handlers, before decoding.
    for name in ("PIL.Image", "PIL.ImageFile", "PIL.PngImagePlugin", "PIL.TiffImagePlugin"):
        logging.getLogger(name).addFilter(_IMAGE_LOG_FILTER)


class ImageError(ValueError):
    """Public errors contain a code, never file names or recognized content."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _now():
    return datetime.now(UTC)


def _instant(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Timezone required")
    return result.astimezone(UTC)


def _empty_record(view_type):
    kind = _VIEWS[view_type]
    record = {"record_type": kind, "counterparty": None, "reference": None,
              "amount_minor": None, "currency": "SEK", "status_original": None}
    if kind == "invoice":
        record.update(invoice_state="unknown", payment_state="unknown", invoice_due_date=None)
    elif kind == "balance":
        record.update(balance_type="unknown", effective_at=None, reservations_included=None)
    else:
        record.update(direction="out", payment_state="booked" if kind == "booked_transaction" else "unknown")
        record["booked_date" if kind == "booked_transaction" else "expected_debit_date"] = None
    return record


def _fallback(view_type, code, status="failed"):
    return {"status": status, "text": "", "warnings": [code, "OCR_REVIEW_REQUIRED"],
            "suggestions": [_empty_record(view_type)]}


def _canonical_png(raw):
    if not isinstance(raw, bytes) or not raw:
        raise ImageError("IMAGE_INVALID")
    if len(raw) > MAX_IMAGE_BYTES:
        raise ImageError("IMAGE_TOO_LARGE")
    _silence_image_diagnostics()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as opened:
                width, height = opened.size
                if (min(width, height) < 1 or max(width, height) > MAX_IMAGE_EDGE
                        or width * height > MAX_IMAGE_PIXELS):
                    raise ImageError("IMAGE_DIMENSIONS_EXCEEDED")
                if getattr(opened, "n_frames", 1) != 1:
                    raise ImageError("IMAGE_ANIMATION_NOT_ALLOWED")
                opened.verify()
            with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as opened:
                opened.load()
                upright = ImageOps.exif_transpose(opened).convert("RGBA")
                # Fresh pixels deliberately discard EXIF, comments and PNG text.
                clean = Image.new("RGB", upright.size, "white")
                clean.paste(upright, mask=upright.getchannel("A"))
                result = io.BytesIO()
                clean.save(result, format="PNG")
                encoded = result.getvalue()
                if len(encoded) > MAX_CANONICAL_BYTES:
                    raise ImageError("IMAGE_TOO_LARGE")
                return encoded
    except ImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageError("IMAGE_DIMENSIONS_EXCEEDED") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, OverflowError, Warning):
        raise ImageError("IMAGE_INVALID") from None


def _stop_process(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=3)


def _run_bounded(argv, *, timeout, limit):
    """Drain a pipe with a time/byte cap; stderr is never captured or logged."""
    environment = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TESSDATA_PREFIX")
                   if key in os.environ}
    environment["OMP_THREAD_LIMIT"] = "1"
    process = None
    try:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True, env=environment,
        )
        deadline, output = time.monotonic() + timeout, bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ImageError("OCR_TIMEOUT")
                if not selector.select(min(remaining, 0.2)):
                    continue
                chunk = os.read(process.stdout.fileno(), min(65536, limit + 1))
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > limit:
                    raise ImageError("OCR_OUTPUT_LIMIT")
        if process.wait(timeout=max(0.01, deadline - time.monotonic())) != 0:
            raise ImageError("OCR_FAILED")
        return bytes(output)
    except ImageError:
        raise
    except subprocess.TimeoutExpired:
        raise ImageError("OCR_TIMEOUT") from None
    except (OSError, ValueError):
        raise ImageError("OCR_FAILED") from None
    finally:
        if process is not None:
            if process.poll() is None:
                _stop_process(process)
            if process.stdout is not None:
                process.stdout.close()


def _tsv_text(raw):
    try:
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8")), delimiter="\t")
        lines, previous, low_confidence = [], None, False
        for count, row in enumerate(rows):
            if count > 5000:
                raise ImageError("OCR_OUTPUT_LIMIT")
            value = (row.get("text") or "").strip().replace("\x00", "")
            if not value:
                continue
            key = tuple(row[name] for name in ("page_num", "block_num", "par_num", "line_num"))
            if key != previous:
                lines.append([])
                previous = key
            lines[-1].append(value)
            confidence = float(row["conf"])
            low_confidence |= 0 <= confidence < 60
        text = "\n".join(" ".join(line) for line in lines)
        if len(text) > MAX_OCR_TEXT:
            raise ImageError("OCR_OUTPUT_LIMIT")
        return text, low_confidence
    except ImageError:
        raise
    except (UnicodeError, KeyError, ValueError, TypeError, csv.Error):
        raise ImageError("OCR_FAILED") from None


# Caption vocabulary only, deliberately not a claim of verified bank layouts.
# Each bank has its own entry so local observation can refine it independently.
_COMMON_LABELS = {
    "counterparty": ("Mottagare", "Betalningsmottagare", "Faktura från", "Avsändare"),
    "reference": ("OCR-nummer", "OCR nummer", "OCR", "Referensnummer", "Referens"),
    "amount_minor": ("Belopp", "Fakturabelopp", "Betalningsbelopp", "Att betala", "Summa"),
    "invoice_due_date": ("Förfallodatum", "Förfallodag", "Förfaller"),
    "bank_payment_date": ("Betalningsdatum", "Betalningsdag"),
    "expected_debit_date": ("Dragningsdatum", "Dragningsdag", "Debiteringsdatum"),
    "booked_date": ("Bokföringsdatum", "Bokföringsdag"),
    "funds_required_by": ("Täckningsdatum", "Täckning senast"),
    "status_original": ("Status", "Betalningsstatus", "Fakturastatus"),
    "booked_balance": ("Bokfört saldo",),
    "available_balance": ("Disponibelt belopp", "Tillgängligt belopp", "Disponibelt saldo"),
    "unknown_balance": ("Saldo",),
}
_BANK_LABELS = {"seb": dict(_COMMON_LABELS), "nordea": dict(_COMMON_LABELS)}


def _label_values(text, labels):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    values = []
    pattern = re.compile(r"^(?:" + "|".join(re.escape(label) for label in labels)
                         + r")(?:\s*:\s*|\s+|$)(.*)$", re.IGNORECASE)
    all_labels = tuple(label for field in _COMMON_LABELS.values() for label in field)
    next_label = re.compile(r"^(?:" + "|".join(re.escape(label) for label in all_labels)
                            + r")(?:\s*:|\s|$)", re.IGNORECASE)
    for index, line in enumerate(lines):
        match = pattern.fullmatch(line)
        if match is None:
            continue
        value = match[1].strip()
        if not value and index + 1 < len(lines) and not next_label.match(lines[index + 1]):
            value = lines[index + 1]
        if value:
            values.append(value)
    return list(dict.fromkeys(values))


def _money(value):
    text = value.replace("\u00a0", " ").replace("\u202f", " ").replace("−", "-").strip()
    text = re.sub(r"\s*(?:SEK|EUR|USD|NOK|DKK|kr)\s*$", "", text, flags=re.IGNORECASE)
    if not re.fullmatch(r"-?(?:\d{1,3}(?: \d{3})+|\d+)(?:[,.]\d{2})?", text):
        return None
    whole, _, fraction = text.replace(" ", "").replace(",", ".").partition(".")
    if len(whole.lstrip("-")) > 17:
        return None
    negative = whole.startswith("-")
    result = abs(int(whole)) * 100 + int(fraction or "0")
    result = -result if negative else result
    return result if -(2**63) <= result <= 2**63 - 1 else None


def _bank_date(value):
    value = value.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
        if re.fullmatch(r"\d{2}[/.]\d{2}[/.]\d{4}", value):
            day, month, year = map(int, re.split(r"[/.]", value))
            return date(year, month, day).isoformat()
    except ValueError:
        pass
    return None


# This recognizer is deliberately limited to the observed SEB list structure.
# A date column without its heading is evidence of a date, not of its meaning.
_TABLE_ACTIONS = re.compile(
    r"(?:^|\s)Visa(?:\s+(?:Ändra|Andra))?(?:\s+Ta\s+bort)?\s*$", re.IGNORECASE,
)
_TABLE_DATE = re.compile(r"(?<!\S)[0-9]{4}-[0-9]{2}-[0-9]{2}(?!\S)")
_TABLE_CHECKBOX = re.compile(r"^(?:(?:CO|C0|O|0|[□▢☐☑☒✓✔○◯])\s+)+")
_TABLE_NON_ROW = re.compile(
    r"^(?:Summa|Totalt|Total|Saldo|OCR(?:-nummer)?|Referens(?:nummer)?|"
    r"Mottagare|Betalningsmottagare|Belopp|Status|Meny|Hem|Nästa\s+sida)"
    r"(?:\s|:|$)", re.IGNORECASE,
)


def _table_money(value):
    # OCR may turn a grouping space into a dot. Only accept complete groups
    # followed by an explicit decimal comma; never repair a damaged digit.
    grouped = re.fullmatch(
        r"([0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{2})(\s*(?:SEK|EUR|USD|NOK|DKK|kr))?",
        value, re.IGNORECASE,
    )
    if grouped:
        value = grouped[1].replace(".", " ") + (grouped[2] or "")
    return _money(value)


def _seb_payment_rows(text, view_type):
    if view_type not in {"invoices", "payments"}:
        return None
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    # Controls identify the list; navigation and a detail's standalone buttons
    # cannot establish a row. A clipped last row may have lost its buttons.
    candidates = []
    for line in lines:
        actions = _TABLE_ACTIONS.search(line)
        body = line[:actions.start()].strip() if actions else line
        body = _TABLE_CHECKBOX.sub("", body)
        if body and not _TABLE_NON_ROW.match(body):
            candidates.append((body, actions is not None))
    if not any(has_actions for _, has_actions in candidates):
        return None
    records, codes = [], ["OCR_REVIEW_REQUIRED", "OCR_TABLE_REVIEW_REQUIRED",
                          "OCR_DATE_MEANING_UNCONFIRMED"]
    currencies = set(re.findall(r"\b(?:SEK|EUR|USD|NOK|DKK)\b", text.upper()))
    if re.search(r"\bkr\b", text, re.IGNORECASE):
        currencies.add("SEK")
    currency = next(iter(currencies)) if len(currencies) == 1 else "SEK"
    for body, has_actions in candidates:
        dates = list(_TABLE_DATE.finditer(body))
        name = raw_amount = None
        observed_date = amount = None
        if len(dates) == 1:
            match = dates[0]
            name, raw_amount = body[:match.start()].strip(), body[match.end():].strip()
            observed_date, amount = _bank_date(match[0]), _table_money(raw_amount)
            if not name or len(name) > 200 or not any(char.isalpha() for char in name):
                name = None
            if amount is not None and amount < 0:
                amount = None
        if not has_actions and not (name and observed_date and amount is not None):
            continue
        record = _empty_record(view_type)
        row_currency = re.search(r"\s*(SEK|EUR|USD|NOK|DKK|kr)$", raw_amount or "", re.IGNORECASE)
        chosen_currency = currency
        if row_currency:
            chosen_currency = "SEK" if row_currency[1].lower() == "kr" else row_currency[1].upper()
        elif len(currencies) != 1:
            codes.append("OCR_CURRENCY_UNCONFIRMED")
        record.update(counterparty=name, amount_minor=amount, currency=chosen_currency,
                      unclassified_date=observed_date)
        if name is None or amount is None or observed_date is None:
            codes.append("OCR_AMBIGUOUS_FIELDS")
        records.append(record)
    if not records:
        return None
    if len(records) > 50:
        codes.append("OCR_TABLE_LIMIT")
    # Do not deduplicate: even visually identical rows may be separate payments.
    return records[:50], list(dict.fromkeys(codes))


def suggest_fields(text, bank, view_type):
    """Offer conservative detail/list drafts; every field needs human review."""
    if bank not in _BANK_LABELS or view_type not in _VIEWS:
        raise ImageError("IMAGE_CONTEXT_INVALID")
    if bank == "seb" and (table := _seb_payment_rows(text, view_type)) is not None:
        return table
    record, codes = _empty_record(view_type), ["OCR_REVIEW_REQUIRED"]
    labels = _BANK_LABELS[bank]
    for field in ("counterparty", "reference", "status_original", "amount_minor",
                  "invoice_due_date", "bank_payment_date", "expected_debit_date",
                  "funds_required_by", "booked_date"):
        if field == "booked_date" and view_type != "booked_transactions":
            continue
        values = _label_values(text, labels[field])
        if len(values) > 1:
            codes.append("OCR_AMBIGUOUS_FIELDS")
            continue
        if not values:
            continue
        value = values[0]
        if field == "amount_minor":
            parsed = _money(value)
            if parsed is not None and (parsed >= 0 or view_type == "balances"):
                record[field] = parsed
            else:
                codes.append("OCR_AMBIGUOUS_FIELDS")
        elif field.endswith("date") or field == "funds_required_by":
            parsed = _bank_date(value)
            if parsed:
                record[field] = parsed
            else:
                codes.append("OCR_AMBIGUOUS_FIELDS")
        else:
            maximum = {"counterparty": 200, "reference": 160, "status_original": 300}[field]
            if field == "reference" and re.fullmatch(r"[\d\s]+", value):
                value = re.sub(r"\s+", "", value)
            if len(value) <= maximum:
                record[field] = value
            else:
                codes.append("OCR_AMBIGUOUS_FIELDS")
    currencies = set(re.findall(r"\b(?:SEK|EUR|USD|NOK|DKK)\b", text.upper()))
    if re.search(r"\bkr\b", text, re.IGNORECASE):
        currencies.add("SEK")
    if len(currencies) == 1:
        record["currency"] = currencies.pop()
    else:
        codes.append("OCR_CURRENCY_UNCONFIRMED")
    if view_type == "balances":
        balances = [(kind, value) for field, kind in (
            ("booked_balance", "booked"), ("available_balance", "available"), ("unknown_balance", "unknown")
        ) for value in _label_values(text, labels[field])]
        if len(balances) == 1 and _money(balances[0][1]) is not None:
            record["balance_type"], record["amount_minor"] = balances[0][0], _money(balances[0][1])
        elif balances:
            record["amount_minor"] = None
            codes.append("OCR_AMBIGUOUS_FIELDS")
    # Status strings are evidence to read, not an automatic payment decision.
    return [record], list(dict.fromkeys(codes))


def recognize_image(image_path: Path, bank: str, view_type: str):
    executable = shutil.which("tesseract")
    if executable is None:
        return _fallback(view_type, "OCR_UNAVAILABLE", "unavailable")
    if not _OCR_SLOT.acquire(blocking=False):
        return _fallback(view_type, "OCR_BUSY", "busy")
    try:
        languages = _run_bounded([executable, "--list-langs"], timeout=3, limit=16_384).decode("utf-8").splitlines()
        if "swe" in languages:
            language, codes = ("swe+eng" if "eng" in languages else "swe"), []
        elif "eng" in languages:
            language, codes = "eng", ["OCR_SWEDISH_UNAVAILABLE"]
        else:
            return _fallback(view_type, "OCR_LANGUAGES_UNAVAILABLE", "unavailable")
        raw = _run_bounded(
            [executable, str(image_path), "stdout", "-l", language, "--psm", "6", "tsv"],
            timeout=20, limit=MAX_OCR_BYTES,
        )
        text, low_confidence = _tsv_text(raw)
        if not text:
            return _fallback(view_type, "OCR_NO_TEXT", "empty")
        suggestions, field_codes = suggest_fields(text, bank, view_type)
        if low_confidence:
            codes.append("OCR_LOW_CONFIDENCE")
        return {"status": "ready", "text": text, "warnings": codes + field_codes,
                "suggestions": suggestions}
    except ImageError as error:
        return _fallback(view_type, error.code)
    except (OSError, UnicodeError, ValueError):
        return _fallback(view_type, "OCR_FAILED")
    finally:
        _OCR_SLOT.release()


def _private_directory(path):
    try:
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
    except OSError:
        raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None


def _read_private(path, limit):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as opened:
            info = os.fstat(opened.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > limit):
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            raw = opened.read(limit + 1)
            if len(raw) > limit:
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            return raw
    except OSError:
        raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None


def _write_private(path, raw):
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as opened:
            opened.write(raw)
    except OSError:
        raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None


class ImageStore:
    """One installation's private, owner-bound thirty-minute image drafts."""

    def __init__(self, settings, *, clock=None, recognizer=None):
        self.clock = clock or _now
        self.recognizer = recognizer or recognize_image
        self._lock = threading.RLock()
        try:
            settings.prepare_runtime()
            candidate = settings.data_dir / "image-jobs"
            self.directory = _private_path(candidate, settings.code_roots)
            if self.directory != candidate:
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            self.directory.mkdir(mode=0o700, exist_ok=True)
            _private_directory(self.directory)
            self.purge_expired()
        except (ConfigurationError, OSError):
            raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None

    def _time(self):
        value = self.clock()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ImageError("IMAGE_CLOCK_INVALID")
        return value.astimezone(UTC)

    def _path(self, job_id):
        if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
            raise ImageError("IMAGE_JOB_NOT_FOUND")
        _private_directory(self.directory)
        path = self.directory / job_id
        if not path.exists() and not path.is_symlink():
            raise ImageError("IMAGE_JOB_NOT_FOUND")
        _private_directory(path)
        return path

    def _load(self, job_id):
        path = self._path(job_id)
        try:
            job = json.loads(_read_private(path / "job.json", MAX_JOB_BYTES))
            if not isinstance(job, dict) or job.get("id") != job_id:
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            _instant(job["expires_at"])
            if not isinstance(job.get("actor"), str):
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            return job
        except (UnicodeError, ValueError, KeyError, TypeError):
            raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None

    def _save(self, job):
        path = self._path(job["id"])
        try:
            raw = json.dumps(job, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(raw) > MAX_JOB_BYTES:
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE")
            temporary = path / (".job-" + uuid4().hex)
            _write_private(temporary, raw)
            os.replace(temporary, path / "job.json")
        except (OSError, ValueError, TypeError):
            raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None

    def _remove(self, job_id):
        try:
            shutil.rmtree(self._path(job_id))
        except OSError:
            raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None

    def purge_expired(self):
        with self._lock:
            _private_directory(self.directory)
            now, removed = self._time(), 0
            try:
                for path in self.directory.iterdir():
                    if not _JOB_ID.fullmatch(path.name) or path.is_symlink() or not path.is_dir():
                        continue
                    try:
                        job = self._load(path.name)
                        expired = _instant(job["expires_at"]) <= now
                    except ImageError:
                        # A crashed upload can leave a directory before its JSON.
                        expired = datetime.fromtimestamp(path.stat().st_mtime, UTC) + JOB_TTL <= now
                    if expired:
                        self._remove(path.name)
                        removed += 1
            except OSError:
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None
            return removed

    def create(self, raw: bytes, actor: str, metadata: dict):
        allowed = {"bank", "account_id", "source_user_alias", "source_account_alias", "view_type"}
        if (not isinstance(metadata, dict) or set(metadata) - allowed
                or not isinstance(metadata.get("bank"), str) or metadata["bank"] not in _BANK_LABELS
                or not isinstance(metadata.get("view_type"), str) or metadata["view_type"] not in _VIEWS
                or not isinstance(actor, str) or not actor.strip() or len(actor) > 100 or "\x00" in actor):
            raise ImageError("IMAGE_CONTEXT_INVALID")
        for field in ("account_id", "source_user_alias", "source_account_alias"):
            value = metadata.get(field)
            if value is None and field == "source_account_alias":
                continue
            if not isinstance(value, str) or not value.strip() or len(value) > 160 or "\x00" in value:
                raise ImageError("IMAGE_CONTEXT_INVALID")
        with self._lock:
            self.purge_expired()
            paths = [p for p in self.directory.iterdir() if _JOB_ID.fullmatch(p.name)]
            if len(paths) >= MAX_ACTIVE_JOBS:
                raise ImageError("IMAGE_JOB_LIMIT")
            own = 0
            for path in paths:
                try:
                    own += self._load(path.name)["actor"] == actor
                except ImageError:
                    continue
            if own >= MAX_ACTOR_JOBS:
                raise ImageError("IMAGE_JOB_LIMIT")
            # A single installation decodes one image at a time. Several
            # concurrent uploads must not multiply the raster memory bound.
            image = _canonical_png(raw)
            now, job_id = self._time(), uuid4().hex
            job = {**deepcopy(metadata), "id": job_id, "actor": actor,
                   "source_account_alias": metadata.get("source_account_alias"),
                   "created_at": now.isoformat(), "captured_at": now.isoformat(),
                   "expires_at": (now + JOB_TTL).isoformat(),
                   "image_digest": hashlib.sha256(raw).hexdigest(), "preview_id": None}
            path = self.directory / job_id
            try:
                path.mkdir(mode=0o700)
                _write_private(path / "image.png", image)
                job["ocr"] = _fallback(metadata["view_type"], "OCR_PENDING", "pending")
                self._save(job)
            except (ImageError, OSError):
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                raise ImageError("IMAGE_STORAGE_UNAVAILABLE") from None
        try:
            ocr = self.recognizer(path / "image.png", metadata["bank"], metadata["view_type"])
            if (not isinstance(ocr, dict) or not isinstance(ocr.get("text"), str)
                    or len(ocr["text"]) > MAX_OCR_TEXT or "\x00" in ocr["text"]
                    or ocr.get("status") not in {"ready", "empty", "unavailable", "failed", "busy"}
                    or len(json.dumps(ocr, ensure_ascii=False, allow_nan=False).encode()) > MAX_JOB_BYTES // 2):
                raise ValueError("Invalid recognizer result")
        except Exception:
            ocr = _fallback(metadata["view_type"], "OCR_FAILED")
        with self._lock:
            current = self.get(job_id, actor)
            current["ocr"] = ocr
            self._save(current)
            return deepcopy(current)

    def get(self, job_id: str, actor: str):
        with self._lock:
            job = self._load(job_id)
            if job["actor"] != actor:
                raise ImageError("IMAGE_JOB_NOT_FOUND")
            if _instant(job["expires_at"]) <= self._time():
                self._remove(job_id)
                raise ImageError("IMAGE_JOB_EXPIRED")
            return job

    def image(self, job_id: str, actor: str):
        with self._lock:
            self.get(job_id, actor)
            return _read_private(self._path(job_id) / "image.png", MAX_CANONICAL_BYTES)

    def set_preview(self, job_id: str, actor: str, preview_id: str | None):
        if preview_id is not None and (not isinstance(preview_id, str) or not preview_id.strip()
                                       or len(preview_id) > 100 or "\x00" in preview_id):
            raise ImageError("IMAGE_CONTEXT_INVALID")
        with self._lock:
            job = self.get(job_id, actor)
            job["preview_id"] = preview_id
            self._save(job)
            return deepcopy(job)

    def delete(self, job_id: str, actor: str):
        with self._lock:
            try:
                job = self._load(job_id)
            except ImageError as error:
                if error.code == "IMAGE_JOB_NOT_FOUND":
                    return
                raise
            if job["actor"] != actor:
                raise ImageError("IMAGE_JOB_NOT_FOUND")
            self._remove(job_id)
