import pytest
from household_finance.amex_pdf import parse_text, invoice_batch

SUMMARY="""Faktura Fakturadatum: 02.12.30
Kortnummer som slutar på: 12345
Fakturans period: 03.11.30 till 02.12.30
Fakturans saldo 125,50 SEK Föregående faktura 100,00
Lägsta belopp att betala 10,00 SEK Nya inbetalningar -100,00
Nya köp 125,50
Förfallodag 27.12.30
OCR: 123456789012345
"""
COLS=["""Inbetalningar
25.11.30 25.11.30 Betalning Mottagen, Tack -100,00
Summa nya inbetalningar -100,00
Nya köp för Invented Member
26.11.30 27.11.30 Invented Shop 100,50
""","""Nya köp för Invented Member Extrakort som slutar på 23456
28.11.30 29.11.30 Invented Other 25,00
Summa nya köp för Invented Member 25,00
Summan av alla nya köp 125,50
"""]

def test_statement_and_extra_card_totals():
    statement=parse_text(SUMMARY,COLS)
    assert statement["balance_minor"]==12550
    assert [r["card"] for r in statement["rows"]]==["12345","12345","23456"]
    assert [r["amount"] for r in statement["rows"]]==["100.00","-100.50","-25.00"]
    assert statement["rows"][0]["type"]=="card_payment"
    assert "Invented Member" not in repr(statement)
    batch=invoice_batch(statement)
    assert batch["collections"][0]["records"][0]["amount_minor"]==12550
    assert batch["collections"][0]["records"][0]["payment_state"]=="unknown"
    assert batch==invoice_batch(parse_text(SUMMARY,COLS))

def test_statement_missing_row_and_invalid_total_rejected():
    with pytest.raises(ValueError,match="AMEX_PDF_TOTAL_MISMATCH"):
        parse_text(SUMMARY,COLS[:1])
    with pytest.raises(ValueError,match="AMEX_PDF_TOTAL_MISMATCH"):
        parse_text(SUMMARY.replace("125,50 SEK","125,51 SEK"),COLS)
