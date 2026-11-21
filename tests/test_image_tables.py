"""Wholly invented payment lists and pixels; no bank captures or runtime data."""

from pathlib import Path
import shutil

from PIL import Image, ImageDraw, ImageFont
import pytest

from household_finance.image_ingest import recognize_image, suggest_fields


TABLE_WARNINGS = {
    "OCR_REVIEW_REQUIRED",
    "OCR_TABLE_REVIEW_REQUIRED",
    "OCR_DATE_MEANING_UNCONFIRMED",
}


def row(payee, day, amount, *, prefix="", edit="Ändra"):
    return f"{prefix}{payee} {day} {amount} Visa {edit} Ta bort"


def assert_review_only(record, view_type):
    assert record["record_type"] == {"invoices": "invoice", "payments": "payment"}[view_type]
    assert record["payment_state"] == "unknown"
    if view_type == "invoices":
        assert record["invoice_state"] == "unknown"
    assert record["status_original"] is None
    assert record["reference"] is None
    for field in ("bank_payment_date", "invoice_due_date", "expected_debit_date", "funds_required_by"):
        assert record.get(field) is None
    assert not {"source_record_id", "payment_id", "invoice_id", "observed_at", "evidence_kind"} & record.keys()


@pytest.mark.parametrize("view_type", ["payments", "invoices"])
def test_seb_unlabelled_rows_keep_order_money_and_unclassified_dates(view_type):
    text = "\n".join([
        "SYNTETISK PROVVY",
        "Hem / Planering / Betalningar",
        row("Månkvarn Glasverk", "2035-04-17", "2 418,60", prefix="CO "),
        row("Lila Fyrboja AB", "2035-04-19", "867,40", prefix="O "),
        row("Kometposten XQ", "2035-04-22", "11\u00a0250,90", prefix="□ "),
        row("Glittermyrens Maskiner", "2035-04-23", "18\u202f007,05"),
        "Avsluta provvyn",
    ])
    records, warnings = suggest_fields(text, "seb", view_type)
    assert [(r["counterparty"], r["unclassified_date"], r["amount_minor"]) for r in records] == [
        ("Månkvarn Glasverk", "2035-04-17", 241_860),
        ("Lila Fyrboja AB", "2035-04-19", 86_740),
        ("Kometposten XQ", "2035-04-22", 1_125_090),
        ("Glittermyrens Maskiner", "2035-04-23", 1_800_705),
    ]
    assert TABLE_WARNINGS <= set(warnings)
    assert "OCR_CURRENCY_UNCONFIRMED" in warnings
    for record in records:
        assert_review_only(record, view_type)
        assert record["currency"] == "SEK"


@pytest.mark.parametrize("amount, expected_minor", [
    ("7.246,35", 724_635),
    ("2.143.765,90", 214_376_590),
    ("72.46,35", None),
    ("1,234.50", None),
])
def test_dotted_grouping_is_strict_and_limited_to_table_amounts(amount, expected_minor):
    records, warnings = suggest_fields(
        row("Ametistankare Provverk", "2043-03-21", amount), "seb", "payments",
    )
    assert len(records) == 1
    record = records[0]
    assert record["counterparty"] == "Ametistankare Provverk"
    assert record["unclassified_date"] == "2043-03-21"
    assert record["amount_minor"] == expected_minor
    assert_review_only(record, "payments")
    assert TABLE_WARNINGS <= set(warnings)
    assert ("OCR_AMBIGUOUS_FIELDS" in warnings) == (expected_minor is None)

    detail, detail_warnings = suggest_fields(f"Belopp: {amount} SEK", "seb", "payments")
    assert detail[0]["amount_minor"] is None
    assert "OCR_AMBIGUOUS_FIELDS" in detail_warnings
    assert "OCR_TABLE_REVIEW_REQUIRED" not in detail_warnings


def test_each_table_row_keeps_its_explicit_currency():
    text = "\n".join([
        row("Vindruta Kometservice", "2044-10-12", "1 457,60 SEK"),
        row("Marmormåne Provteknik", "2044-10-15", "932,15 EUR"),
    ])
    records, warnings = suggest_fields(text, "seb", "payments")
    assert [(record["counterparty"], record["amount_minor"], record["currency"]) for record in records] == [
        ("Vindruta Kometservice", 145_760, "SEK"),
        ("Marmormåne Provteknik", 93_215, "EUR"),
    ]
    assert TABLE_WARNINGS <= set(warnings)
    for record in records:
        assert_review_only(record, "payments")


@pytest.mark.parametrize("remaining_controls", [" Visa", ""])
def test_clipped_final_row_keeps_its_readable_values_after_a_clear_table_row(remaining_controls):
    text = "\n".join([
        row("Ljuskompass Testverk", "2045-11-18", "328,75"),
        f"Vinterkotte Provbyrå 2045-11-20 6 241,90{remaining_controls}",
    ])
    records, warnings = suggest_fields(text, "seb", "payments")
    assert [(record["counterparty"], record["unclassified_date"], record["amount_minor"]) for record in records] == [
        ("Ljuskompass Testverk", "2045-11-18", 32_875),
        ("Vinterkotte Provbyrå", "2045-11-20", 624_190),
    ]
    assert TABLE_WARNINGS <= set(warnings)
    for record in records:
        assert_review_only(record, "payments")


@pytest.mark.parametrize("prefix", ["", "CO ", "O ", "□ ", "☐ ", "☑ "])
def test_checkbox_artifacts_are_not_names_or_payment_authorization(prefix):
    records, warnings = suggest_fields(
        row("Tistelglans Verkstad", "2036-06-08", "419,80", prefix=prefix), "seb", "payments",
    )
    assert len(records) == 1
    assert records[0]["counterparty"] == "Tistelglans Verkstad"
    assert records[0]["amount_minor"] == 41_980
    assert records[0]["unclassified_date"] == "2036-06-08"
    assert_review_only(records[0], "payments")
    assert TABLE_WARNINGS <= set(warnings)


def test_ocr_without_swedish_diacritics_still_recognizes_row_controls():
    records, warnings = suggest_fields(
        row("Kometknapp Verkstad", "2036-07-09", "120,75", edit="Andra"), "seb", "payments",
    )
    assert len(records) == 1
    assert records[0]["counterparty"] == "Kometknapp Verkstad"
    assert records[0]["amount_minor"] == 12_075
    assert records[0]["unclassified_date"] == "2036-07-09"
    assert TABLE_WARNINGS <= set(warnings)


@pytest.mark.parametrize("view_type", ["payments", "invoices"])
def test_equal_payee_and_identical_rows_remain_separate_suggestions(view_type):
    first = row("Stjärnmynt Provlager", "2037-08-11", "312,65", prefix="O ")
    text = "\n".join([first, first, row("Stjärnmynt Provlager", "2037-08-12", "478,30")])
    records, warnings = suggest_fields(text, "seb", view_type)
    assert len(records) == 3
    assert [r["counterparty"] for r in records] == ["Stjärnmynt Provlager"] * 3
    assert [r["amount_minor"] for r in records] == [31_265, 31_265, 47_830]
    assert [r["unclassified_date"] for r in records] == ["2037-08-11", "2037-08-11", "2037-08-12"]
    assert records[0] is not records[1]
    assert TABLE_WARNINGS <= set(warnings)


@pytest.mark.parametrize("day, amount, expected_date, expected_amount", [
    ("2035-02-30", "245,60", None, 24_560),
    ("2035-13-19", "245,60", None, 24_560),
    ("2035-O4-19", "245,60", None, 24_560),
    ("92035-04-19", "245,60", None, 24_560),
    ("2035-04-190", "245,60", None, 24_560),
    ("", "245,60", None, 24_560),
    ("2035-04-19", "2 4B8,60", "2035-04-19", None),
    ("2035-04-19", "", "2035-04-19", None),
    ("2035-04-19", "1,234.50", "2035-04-19", None),
])
def test_damaged_rows_keep_a_manual_placeholder_without_inventing_valid_fields(
    day, amount, expected_date, expected_amount,
):
    text = "\n".join([
        row("Föregryning Testbolag", "2035-04-17", "100,10"),
        row("Skymningskuben Testbolag", day, amount, prefix="CO "),
        row("Efterglans Testbolag", "2035-04-21", "200,20"),
    ])
    records, warnings = suggest_fields(text, "seb", "payments")
    assert len(records) == 3
    assert records[0]["counterparty"] == "Föregryning Testbolag"
    assert records[2]["counterparty"] == "Efterglans Testbolag"
    damaged = records[1]
    assert_review_only(damaged, "payments")
    # A completely manual placeholder is also safe if the damaged split is unclear.
    assert damaged.get("unclassified_date") in {None, expected_date}
    assert damaged["amount_minor"] in {None, expected_amount}
    assert damaged.get("unclassified_date") is None or damaged["amount_minor"] is None
    assert TABLE_WARNINGS | {"OCR_AMBIGUOUS_FIELDS"} <= set(warnings)


@pytest.mark.parametrize("view_type", ["payments", "invoices"])
def test_reference_dates_totals_and_navigation_do_not_become_payment_rows(view_type):
    text = "\n".join([
        "SYNTETISK PROVVY",
        "Hem / Konton / Planering",
        "Referens: 2038-09-13",
        "OCR: 2038-09-14",
        "Totalt 2038-09-15 8 765,40",
        "Summa 8 765,40",
        "Markera alla",
        "Visa Ändra Ta bort",
        row("Rymdglänta Provtjänst", "2038-09-16", "765,40"),
        "Nästa sida 2038-09-17",
        "Visa sparade mottagare",
    ])
    records, warnings = suggest_fields(text, "seb", view_type)
    assert len(records) == 1
    assert records[0]["counterparty"] == "Rymdglänta Provtjänst"
    assert records[0]["amount_minor"] == 76_540
    assert records[0]["unclassified_date"] == "2038-09-16"
    assert_review_only(records[0], view_type)
    assert TABLE_WARNINGS <= set(warnings)


@pytest.mark.parametrize("view_type", ["payments", "invoices"])
def test_unobserved_nordea_table_layout_stays_a_generic_manual_draft(view_type):
    text = "\n".join([
        row("Hjortronklocka Provlager", "2039-03-10", "534,20"),
        row("Norrskensknapp Testverk", "2039-03-12", "783,60"),
    ])
    records, warnings = suggest_fields(text, "nordea", view_type)
    assert len(records) == 1
    assert records[0]["counterparty"] is None
    assert records[0]["amount_minor"] is None
    assert records[0].get("unclassified_date") is None
    assert_review_only(records[0], view_type)
    assert "OCR_REVIEW_REQUIRED" in warnings
    assert "OCR_TABLE_REVIEW_REQUIRED" not in warnings


@pytest.mark.parametrize("bank", ["seb", "nordea"])
def test_explicit_labelled_detail_keeps_date_meanings_and_leading_zero_reference(bank):
    records, warnings = suggest_fields(
        "Mottagare: Polarskruv Provlager\n"
        "Belopp: 1 608,35 SEK\n"
        "OCR: 0007766201\n"
        "Förfallodatum: 2040-02-29\n"
        "Betalningsdag: 2040-02-27\n"
        "Status: Behandlad\n"
        "Visa Ändra Ta bort",
        bank, "invoices",
    )
    assert len(records) == 1
    record = records[0]
    assert record["counterparty"] == "Polarskruv Provlager"
    assert record["amount_minor"] == 160_835
    assert record["currency"] == "SEK"
    assert record["reference"] == "0007766201"
    assert record["invoice_due_date"] == "2040-02-29"
    assert record["bank_payment_date"] == "2040-02-27"
    assert record["status_original"] == "Behandlad"
    assert record["payment_state"] == record["invoice_state"] == "unknown"
    assert record.get("unclassified_date") is None
    assert "OCR_TABLE_REVIEW_REQUIRED" not in warnings
    assert "OCR_DATE_MEANING_UNCONFIRMED" not in warnings


def test_table_limit_warns_instead_of_silently_truncating_rows():
    text = "\n".join(row(f"Provlager QX {number:02d}", "2041-05-14", "17,40") for number in range(53))
    records, warnings = suggest_fields(text, "seb", "payments")
    assert len(records) == 50
    assert [r["counterparty"] for r in records] == [f"Provlager QX {number:02d}" for number in range(50)]
    assert "OCR_TABLE_LIMIT" in warnings
    assert TABLE_WARNINGS <= set(warnings)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Local Tesseract is not installed")
def test_local_tesseract_reads_a_wholly_invented_table_bitmap(tmp_path):
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not font_path.exists():
        pytest.skip("Deterministic synthetic-image font is not installed")
    font = ImageFont.truetype(str(font_path), 34)
    text_lines = [
        "SYNTHETIC PAYMENT LIST",
        row("Kometknapp Testverk", "2042-08-14", "1 375,80"),
        row("Glittermyr Testverk", "2042-08-17", "426,25"),
    ]
    bitmap = Image.new("RGB", (1900, 280), "white")
    draw = ImageDraw.Draw(bitmap)
    for index, line in enumerate(text_lines):
        draw.text((30, 20 + index * 80), line, font=font, fill="black")
    image_path = tmp_path / "invented-table.png"
    bitmap.save(image_path)
    result = recognize_image(image_path, "seb", "payments")
    assert result["status"] == "ready", result["warnings"]
    records = result["suggestions"]
    assert len(records) == 2
    assert [r["counterparty"] for r in records] == ["Kometknapp Testverk", "Glittermyr Testverk"]
    assert [r["amount_minor"] for r in records] == [137_580, 42_625]
    assert [r["unclassified_date"] for r in records] == ["2042-08-14", "2042-08-17"]
    assert TABLE_WARNINGS <= set(result["warnings"])
    for record in records:
        assert_review_only(record, "payments")
