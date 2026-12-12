import pytest
from household_finance.amex_pdf import parse_text, invoice_batch
from pypdf import PdfWriter
from io import BytesIO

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


def _pdf(pages):
    writer=PdfWriter()
    for text in pages:
        page=writer.add_blank_page(width=595.2,height=841.68)
        from pypdf.generic import DecodedStreamObject, NameObject
        commands=["BT", "/F1 8 Tf", "14 700 Td"]
        for line in text.splitlines():
            safe=line.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
            commands.extend([f"({safe}) Tj", "0 -12 Td"])
        commands.append("ET")
        stream=DecodedStreamObject();stream.set_data("\n".join(commands).encode("latin-1"))
        page[NameObject("/Contents")]=writer._add_object(stream)
        from pypdf.generic import DictionaryObject
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
    out=BytesIO();writer.write(out);return out.getvalue()


def test_malformed_pdf_is_rejected_without_internal_details():
    with pytest.raises(ValueError,match="AMEX_PDF_INVALID"):
        from household_finance.amex_pdf import parse_pdf
        parse_pdf(b"%PDF-1.7\ntruncated")


def test_pdf_page_and_byte_limits():
    from household_finance.amex_pdf import parse_pdf, MAX_PDF_BYTES
    with pytest.raises(ValueError,match="AMEX_PDF_INVALID"):
        parse_pdf(b"%PDF-"+b"x"*(MAX_PDF_BYTES-5))
    with pytest.raises(ValueError,match="AMEX_PDF_LAYOUT_UNSUPPORTED"):
        parse_pdf(_pdf(["x"]*21))


def test_decoded_stream_budget_is_checked_before_text_extraction():
    from household_finance.amex_pdf import parse_pdf
    from household_finance.amex_pdf import MAX_PDF_BYTES
    # A compact Flate stream can expand well beyond the total decoded-stream
    # budget; PDF input remains synthetic and well under the byte-size limit.
    import zlib
    from pypdf.generic import NameObject, DictionaryObject, StreamObject
    writer=PdfWriter()
    for index in range(3):
        page=writer.add_blank_page(width=595.2,height=841.68)
        if index == 0:
            commands=["BT", "/F1 8 Tf", "14 800 Td"]
            commands.extend(f"({line}) Tj 0 -12 Td" for line in SUMMARY.splitlines())
            commands.append(f"({('x'*20000)}) Tj")
            commands.extend(["q", "1 0 0 1 14 700 cm", "BT", "/F1 8 Tf"])
            commands.extend(f"({('x'*20000)}) Tj" for _ in range(50))
            commands.append("ET Q")
            commands.append("ET")
            content="\n".join(commands).encode()
            page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")}))})})
        else:
            content=("%"+"x"*(4*1024*1024)).encode()
        # Build a normal stream through pypdf's encoded data API.
        encoded=StreamObject();encoded.set_data(zlib.compress(content))
        encoded[NameObject("/Filter")]=NameObject("/FlateDecode")
        page[NameObject("/Contents")]=writer._add_object(encoded)
    output=BytesIO();writer.write(output)
    assert len(output.getvalue()) < MAX_PDF_BYTES
    with pytest.raises(ValueError,match="AMEX_PDF_LAYOUT_UNSUPPORTED"):
        parse_pdf(output.getvalue())


def test_parser_worker_timeout_is_bounded(monkeypatch):
    import household_finance.amex_pdf as module
    monkeypatch.setattr(module, "PARSE_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(module, "_parse_pdf_untrusted", lambda raw: __import__("time").sleep(5))
    with pytest.raises(ValueError, match="AMEX_PDF_TIMEOUT"):
        module.parse_pdf(b"%PDF-1.7 synthetic")


def test_permissive_pdf_reads_summary_and_two_columns():
    from household_finance.amex_pdf import parse_pdf
    from pypdf.generic import DecodedStreamObject, NameObject
    writer=PdfWriter()
    for text,y in ((SUMMARY,800),(COLS[0]+"\n"+COLS[1],700)):
        page=writer.add_blank_page(width=595.2,height=841.68)
        commands=["BT", "/F1 8 Tf", f"14 {y} Td"]
        for line in text.splitlines():
            safe=line.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
            commands.extend([f"({safe}) Tj", "0 -12 Td"])
        commands.append("ET")
        stream=DecodedStreamObject();stream.set_data("\n".join(commands).encode("latin-1"))
        page[NameObject("/Contents")]=writer._add_object(stream)
        from pypdf.generic import DictionaryObject, NumberObject
        font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
        resources=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):writer._add_object(font)})})
        page[NameObject("/Resources")]=resources
    output=BytesIO();writer.write(output)
    parsed=parse_pdf(output.getvalue())
    assert parsed["balance_minor"]==12550
    assert [row["card"] for row in parsed["rows"]]==["12345","12345","23456"]
