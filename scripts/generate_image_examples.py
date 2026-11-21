"""Render wholly synthetic OCR examples from the canonical demo JSON.

These generic field cards do not reproduce either bank's actual interface.
Run from any directory; no runtime database or private data is consulted.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "src" / "household_finance" / "demo"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path,
                        default=Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
    arguments = parser.parse_args()
    if not arguments.font.is_file():
        parser.error("Supply --font with a local TrueType font supporting Swedish letters")
    demo = json.loads((DEMO / "household-demo.json").read_text(encoding="utf-8"))
    assert demo["source"] == "synthetic_demo" and demo["data_classification"] == "synthetic"
    records = {record["source_record_id"]: record
               for collection in demo["collections"] for record in collection["records"]}
    examples = [
        ("seb-invoice.png", "SEB · syntetisk faktura", records["demo-invoice-1"],
         [("Förfallodatum", "invoice_due_date"), ("Täckning senast", "funds_required_by")],
         records["demo-invoice-1"]["status_original"]),
        ("nordea-payment.png", "Nordea · syntetisk betalning", records["demo-payment-signed"],
         [("Betalningsdatum", "bank_payment_date"), ("Täckning senast", "funds_required_by")],
         records[records["demo-payment-signed"]["linked_invoice"]["source_record_id"]]["status_original"]),
    ]
    font = ImageFont.truetype(str(arguments.font), 36)
    heading = ImageFont.truetype(str(arguments.font), 46)
    small = ImageFont.truetype(str(arguments.font), 25)
    for filename, title, record, dates, status in examples:
        image = Image.new("RGB", (1300, 1000), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 1300, 125), fill="#123849")
        draw.text((48, 36), "PÅHITTADE TESTUPPGIFTER", font=heading, fill="white")
        draw.text((48, 165), title, font=heading, fill="#123849")
        amount = record["amount_minor"]
        money = f"{amount // 100:,}".replace(",", " ") + f",{amount % 100:02d} SEK"
        lines = [
            f"Mottagare: {record['counterparty']}", f"Belopp: {money}",
            f"OCR: {record['reference']}",
            *(f"{label}: {record[field]}" for label, field in dates),
            f"Status: {status}",
        ]
        for index, line in enumerate(lines):
            draw.text((48, 275 + index * 75), line, font=font, fill="#17262d")
        draw.line((48, 825, 1252, 825), fill="#b5c4cd", width=2)
        draw.text((48, 860), "Ingen banks verkliga layout eller verkliga bankdata.",
                  font=small, fill="#334c59")
        draw.text((48, 910), "Kontrollera varje fält och bekräfta själv observationstiden.",
                  font=small, fill="#334c59")
        image.save(DEMO / filename, format="PNG")


if __name__ == "__main__":
    main()
