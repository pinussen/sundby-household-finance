"""Invented image pixels only; no captured bank views or actual identifiers."""

from datetime import UTC, datetime, timedelta
import hashlib
import io
import logging
import os
from pathlib import Path
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
import pytest

from household_finance.config import Settings
from household_finance import image_ingest as ingest
from household_finance.image_ingest import ImageError, ImageStore, recognize_image, suggest_fields


class Clock:
    value = datetime(2030, 11, 21, 8, 0, tzinfo=UTC)

    def __call__(self):
        return self.value


def context(**changes):
    return {"bank": "seb", "account_id": "synthetic-local-plan", "source_user_alias": "member-a",
            "source_account_alias": None, "view_type": "invoices", **changes}


def synthetic_image(*, image_format="PNG", size=(900, 400), metadata=False):
    canvas = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(canvas)
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 32) if font_path.exists() else ImageFont.load_default(size=32)
    for index, text in enumerate([
        "SYNTHETIC EXAMPLE", "Mottagare: Exempel Vatten", "Belopp: 3 000,50 SEK",
        "OCR: 000123451", "Förfallodatum: 2030-11-25", "Status: Ny",
    ]):
        draw.text((30, 20 + index * 53), text, fill="black", font=font)
    output, options = io.BytesIO(), {}
    if metadata:
        exif = Image.Exif()
        exif[0x010E] = "SYNTHETIC_PRIVATE_IMAGE_DESCRIPTION"
        exif[0x0112] = 6
        options["exif"] = exif
        if image_format == "PNG":
            info = PngImagePlugin.PngInfo()
            info.add_text("Comment", "SYNTHETIC_PRIVATE_PNG_COMMENT")
            options["pnginfo"] = info
    canvas.save(output, format=image_format, **options)
    return output.getvalue()


def fake_ocr(_path, bank, view_type):
    text = "Mottagare: Exempel Vatten\nBelopp: 3 000,50 SEK\nOCR: 000123451\nStatus: Ny"
    suggestions, codes = suggest_fields(text, bank, view_type)
    return {"status": "ready", "text": text, "warnings": codes, "suggestions": suggestions}


@pytest.fixture
def store(tmp_path):
    settings = Settings.from_env({"HOUSEHOLD_FINANCE_DATA_DIR": str(tmp_path / "private")})
    return ImageStore(settings, clock=Clock(), recognizer=fake_ocr), settings


def test_private_job_is_owner_bound_reencoded_and_expires(store):
    images, _ = store
    raw = synthetic_image(metadata=True)
    job = images.create(raw, "member-a", context())
    assert job["image_digest"] == hashlib.sha256(raw).hexdigest()
    assert job["captured_at"] == "2030-11-21T08:00:00+00:00"
    assert job["expires_at"] == "2030-11-21T08:30:00+00:00"
    assert job["ocr"]["suggestions"][0]["reference"] == "000123451"
    assert images.directory.stat().st_mode & 0o777 == 0o700
    folder = images.directory / job["id"]
    assert folder.stat().st_mode & 0o777 == 0o700
    assert {path.name for path in folder.iterdir()} == {"image.png", "job.json"}
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in folder.iterdir())
    encoded = images.image(job["id"], "member-a")
    assert encoded.startswith(b"\x89PNG")
    assert b"SYNTHETIC_PRIVATE" not in encoded
    with Image.open(io.BytesIO(encoded)) as image:
        assert image.size == (400, 900)  # EXIF orientation is applied before stripping.
        assert image.info == {} and not image.getexif()
    for action in (images.get, images.image, images.delete):
        with pytest.raises(ImageError, match="^IMAGE_JOB_NOT_FOUND$"):
            action(job["id"], "member-b")
    with pytest.raises(ImageError, match="^IMAGE_JOB_NOT_FOUND$"):
        images.set_preview(job["id"], "member-b", "synthetic-preview")
    changed = images.set_preview(job["id"], "member-a", "synthetic-preview")
    assert changed["preview_id"] == "synthetic-preview"
    assert changed["expires_at"] == job["expires_at"]
    images.set_preview(job["id"], "member-a", None)
    assert images.get(job["id"], "member-a")["preview_id"] is None
    images.clock.value += timedelta(minutes=30)
    with pytest.raises(ImageError, match="^IMAGE_JOB_EXPIRED$"):
        images.image(job["id"], "member-a")
    assert not folder.exists()
    images.delete(job["id"], "member-a")


def test_startup_purges_expired_jobs_and_cancel_purges_ocr(store):
    images, settings = store
    first = images.create(synthetic_image(), "member-a", context())
    images.delete(first["id"], "member-a")
    assert not (images.directory / first["id"]).exists()
    second = images.create(synthetic_image(), "member-a", context())
    images.clock.value += timedelta(minutes=31)
    restarted = ImageStore(settings, clock=images.clock, recognizer=fake_ocr)
    assert not (restarted.directory / second["id"]).exists()
    assert restarted.purge_expired() == 0


@pytest.mark.parametrize("change", [
    {"bank": "other"}, {"bank": []}, {"view_type": "direct_debit_mandates"},
    {"source_user_alias": ""}, {"actor": "injected"}, {"id": "injected"},
    {"source_account_alias": "bad\x00alias"},
])
def test_context_cannot_override_owner_identity_or_allow_unsupported_views(store, change):
    images, _ = store
    with pytest.raises(ImageError, match="^IMAGE_CONTEXT_INVALID$"):
        images.create(synthetic_image(), "member-a", context(**change))
    assert list(images.directory.iterdir()) == []


@pytest.mark.parametrize("raw", [b"", b"%PDF-1.4 invented", b"<svg onload='invented'>", b"GIF89a invented"])
def test_only_decodable_png_and_jpeg_are_accepted(store, raw):
    images, _ = store
    with pytest.raises(ImageError, match="^IMAGE_INVALID$"):
        images.create(raw, "member-a", context())
    assert list(images.directory.iterdir()) == []


def test_image_byte_pixel_dimension_and_animation_limits(store, monkeypatch):
    images, _ = store
    with pytest.raises(ImageError, match="^IMAGE_TOO_LARGE$"):
        images.create(b"x" * (ingest.MAX_IMAGE_BYTES + 1), "member-a", context())
    monkeypatch.setattr(ingest, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(ImageError, match="^IMAGE_DIMENSIONS_EXCEEDED$"):
        images.create(synthetic_image(), "member-a", context())
    monkeypatch.setattr(ingest, "MAX_IMAGE_PIXELS", 16_000_000)
    monkeypatch.setattr(ingest, "MAX_IMAGE_EDGE", 100)
    with pytest.raises(ImageError, match="^IMAGE_DIMENSIONS_EXCEEDED$"):
        images.create(synthetic_image(), "member-a", context())
    monkeypatch.setattr(ingest, "MAX_IMAGE_EDGE", 8192)
    first, second = Image.new("RGB", (40, 40), "white"), Image.new("RGB", (40, 40), "black")
    output = io.BytesIO()
    first.save(output, "PNG", save_all=True, append_images=[second], duration=100, loop=0)
    with pytest.raises(ImageError, match="^IMAGE_ANIMATION_NOT_ALLOWED$"):
        images.create(output.getvalue(), "member-a", context())


def test_quotas_are_bounded_and_expiry_restores_capacity(store, monkeypatch):
    images, _ = store
    monkeypatch.setattr(ingest, "MAX_ACTOR_JOBS", 1)
    monkeypatch.setattr(ingest, "MAX_ACTIVE_JOBS", 2)
    raw = synthetic_image()
    images.create(raw, "member-a", context())
    with pytest.raises(ImageError, match="^IMAGE_JOB_LIMIT$"):
        images.create(raw, "member-a", context())
    images.create(raw, "member-b", context())
    with pytest.raises(ImageError, match="^IMAGE_JOB_LIMIT$"):
        images.create(raw, "member-c", context())
    images.clock.value += timedelta(minutes=31)
    assert images.create(raw, "member-a", context())["actor"] == "member-a"
    assert len(list(images.directory.iterdir())) == 1


def test_job_paths_files_and_root_cannot_follow_symlinks(store, tmp_path):
    images, settings = store
    raw = synthetic_image()
    job = images.create(raw, "member-a", context())
    outside = tmp_path / "outside-private"
    outside.write_bytes(b"SYNTHETIC_PRIVATE_TARGET")
    outside.chmod(0o600)
    image = images.directory / job["id"] / "image.png"
    image.unlink()
    image.symlink_to(outside)
    with pytest.raises(ImageError, match="^IMAGE_STORAGE_UNAVAILABLE$"):
        images.image(job["id"], "member-a")
    for job_id in ("../outside-private", "/tmp/anything", "a" * 31):
        with pytest.raises(ImageError, match="^IMAGE_JOB_NOT_FOUND$"):
            images.get(job_id, "member-a")
    images.delete(job["id"], "member-a")
    assert outside.read_bytes() == b"SYNTHETIC_PRIVATE_TARGET"
    images.directory.rmdir()
    images.directory.symlink_to(tmp_path)
    with pytest.raises(ImageError, match="^IMAGE_STORAGE_UNAVAILABLE$"):
        ImageStore(settings, recognizer=fake_ocr)


def test_shared_file_permissions_and_hardlinks_are_rejected(store, tmp_path):
    images, _ = store
    job = images.create(synthetic_image(), "member-a", context())
    image = images.directory / job["id"] / "image.png"
    image.chmod(0o644)
    with pytest.raises(ImageError, match="^IMAGE_STORAGE_UNAVAILABLE$"):
        images.image(job["id"], "member-a")
    image.chmod(0o600)
    os.link(image, tmp_path / "unexpected-link")
    with pytest.raises(ImageError, match="^IMAGE_STORAGE_UNAVAILABLE$"):
        images.image(job["id"], "member-a")


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_caption_suggestions_preserve_unknowns_zeros_and_explicit_dates(bank):
    records, codes = suggest_fields(
        "Mottagare\nExempel Vatten\nBelopp: 3 000,50 SEK\nOCR: 000123451\n"
        "Förfallodatum: 2030-11-25\nBetalningsdag: 2030-11-24\nStatus: Behandlad",
        bank, "invoices",
    )
    record = records[0]
    assert record["counterparty"] == "Exempel Vatten"
    assert record["reference"] == "000123451"
    assert record["amount_minor"] == 300_050
    assert record["invoice_due_date"] == "2030-11-25"
    assert record["bank_payment_date"] == "2030-11-24"
    assert record["status_original"] == "Behandlad"
    assert record["payment_state"] == record["invoice_state"] == "unknown"
    assert "OCR_REVIEW_REQUIRED" in codes
    assert not {"source_record_id", "observed_at", "evidence_kind"} & record.keys()
    record = suggest_fields("Belopp: 0,00 kr", bank, "direct_debits")[0][0]
    assert record["amount_minor"] == 0 and record["payment_state"] == "unknown"


def test_ambiguous_values_missing_year_and_two_balances_stay_unknown():
    records, codes = suggest_fields(
        "Belopp: 100,00 SEK\nBelopp: 200,00 SEK\nOCR: 0001\nOCR: 0002\n"
        "Förfallodatum: 25 november\nStatus: Signerad", "seb", "payments",
    )
    assert records[0]["amount_minor"] is None and records[0]["reference"] is None
    assert records[0]["payment_state"] == "unknown"
    assert "OCR_AMBIGUOUS_FIELDS" in codes
    records, codes = suggest_fields("Bokfört saldo: 100,00 kr\nTillgängligt belopp: 50,00 kr", "nordea", "balances")
    assert records[0]["amount_minor"] is None and records[0]["balance_type"] == "unknown"
    assert "OCR_AMBIGUOUS_FIELDS" in codes
    record = suggest_fields("Bokfört saldo: -1 000,50 SEK", "seb", "balances")[0][0]
    assert record["amount_minor"] == -100_050 and record["balance_type"] == "booked"


def test_ocr_unavailable_busy_failed_and_timeout_keep_manual_review(store, monkeypatch):
    images, _ = store
    monkeypatch.setattr(ingest.shutil, "which", lambda _: None)
    images.recognizer = recognize_image
    job = images.create(synthetic_image(), "member-a", context())
    assert job["ocr"]["status"] == "unavailable"
    assert images.image(job["id"], "member-a").startswith(b"\x89PNG")
    monkeypatch.setattr(ingest.shutil, "which", lambda _: "/invented/tesseract")
    ingest._OCR_SLOT.acquire()
    try:
        assert recognize_image(Path("/not-used"), "seb", "invoices")["status"] == "busy"
    finally:
        ingest._OCR_SLOT.release()
    def timed_out(*_args, **_kwargs):
        raise ImageError("OCR_TIMEOUT")
    monkeypatch.setattr(ingest, "_run_bounded", timed_out)
    assert recognize_image(Path("/not-used"), "seb", "invoices")["warnings"][0] == "OCR_TIMEOUT"
    def failed(*_args):
        raise RuntimeError("SYNTHETIC_PRIVATE_EXCEPTION")
    images.recognizer = failed
    failed_job = images.create(synthetic_image(), "member-a", context())
    assert failed_job["ocr"]["status"] == "failed"
    assert "SYNTHETIC_PRIVATE_EXCEPTION" not in str(failed_job)


def test_bounded_process_discards_stderr_and_enforces_time_and_output(capsys):
    result = ingest._run_bounded(
        [sys.executable, "-c", "import sys; print('SYNTHETIC_PRIVATE_STDERR', file=sys.stderr); print('ok')"],
        timeout=2, limit=100,
    )
    assert result == b"ok\n"
    assert "SYNTHETIC_PRIVATE_STDERR" not in str(capsys.readouterr())
    with pytest.raises(ImageError, match="^OCR_OUTPUT_LIMIT$"):
        ingest._run_bounded([sys.executable, "-c", "print('x'*10000)"], timeout=2, limit=100)
    with pytest.raises(ImageError, match="^OCR_TIMEOUT$"):
        ingest._run_bounded([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.1, limit=100)


def test_private_image_metadata_and_ocr_do_not_enter_debug_logs(store, caplog):
    images, _ = store
    raw = synthetic_image(image_format="JPEG", metadata=True)
    caplog.set_level(logging.DEBUG)
    logging.getLogger("synthetic.application").debug("SYNTHETIC_LOG_POSITIVE_CONTROL")
    job = images.create(raw, "member-a", context())
    images.image(job["id"], "member-a")
    assert "SYNTHETIC_LOG_POSITIVE_CONTROL" in caplog.text
    assert "SYNTHETIC_PRIVATE" not in caplog.text
    assert "Exempel Vatten" not in caplog.text and "000123451" not in caplog.text


def test_emitting_pillow_logger_is_filtered_even_with_a_direct_handler(store):
    images, _ = store
    raw = synthetic_image(image_format="JPEG", metadata=True)
    logger, output = logging.getLogger("PIL.TiffImagePlugin"), io.StringIO()
    old_level = logger.level
    handler = logging.StreamHandler(output)
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        images.create(raw, "member-a", context())
        assert "SYNTHETIC_PRIVATE_IMAGE_DESCRIPTION" not in output.getvalue()
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Local Tesseract is not installed")
def test_real_tesseract_reads_an_independently_invented_image(store):
    images, _ = store
    images.recognizer = recognize_image
    result = images.create(synthetic_image(), "member-a", context(bank="nordea"))["ocr"]
    assert result["status"] == "ready", result["warnings"]
    assert "000123451" in result["text"]
    assert result["suggestions"][0]["reference"] == "000123451"
    assert result["suggestions"][0]["amount_minor"] == 300_050
    assert result["suggestions"][0]["payment_state"] == "unknown"
    assert "OCR_REVIEW_REQUIRED" in result["warnings"]
