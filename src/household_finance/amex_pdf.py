"""Bounded parser for the Swedish two-column Amex statement layout.

No OCR, external requests or raw file storage. Reject unsupported layouts,
missing rows and inconsistent totals rather than treating a partial parse
as complete. The raw card number, member names and addresses are discarded.
"""
from collections import Counter
from datetime import date
from hashlib import sha256
import multiprocessing
import resource
import re
import signal
import unicodedata

from pypdf import PdfReader
from pypdf._text_extraction import mult

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_ROWS = 1000
PARSE_TIMEOUT_SECONDS = 8
PARSE_MEMORY_BYTES = 512 * 1024 * 1024
DATE = r"[0-9]{2}\.[0-9]{2}\.[0-9]{2}"
AMOUNT = r"-?(?:[0-9]{1,14}|[0-9]{1,3}(?:\.[0-9]{3}){1,4}),[0-9]{2}"
ROW = re.compile(r"^\s*("+DATE+r")\s+("+DATE+r")\s+(.+?)\s+("+AMOUNT+r")\s*(?:CR)?\s*$")


def _day(value):
    day,month,year=map(int,value.split("."))
    try:
        return date(2000+year,month,day)
    except ValueError:
        raise ValueError("AMEX_PDF_DATE_INVALID") from None


def _minor(value):
    if not re.fullmatch(AMOUNT,value):
        raise ValueError("AMEX_PDF_AMOUNT_INVALID")
    return int(value.replace(".","").replace(",",""))


def _amount(minor):
    return ("-" if minor<0 else "")+str(abs(minor)//100)+"."+str(abs(minor)%100).zfill(2)


def _one(pattern,text):
    matches=set(re.findall(pattern,text,re.M))
    if len(matches)!=1:
        raise ValueError("AMEX_PDF_SUMMARY_INVALID")
    return matches.pop()


def _clean(value):
    return " ".join(unicodedata.normalize("NFKC",value).split())


def parse_text(summary, columns):
    issue=_day(_one(r"Fakturadatum:\s*("+DATE+r")",summary))
    main=_one(r"Kortnummer som slutar på:\s*([0-9]{5})\b",summary)
    first,last=_one(r"Fakturans period:\s*("+DATE+r")\s+till\s+("+DATE+r")",summary)
    start,end=_day(first),_day(last)
    due=_day(_one(r"Förfallodag\s+("+DATE+r")",summary))
    balance=_minor(_one(r"Fakturans saldo\s+("+AMOUNT+r")\s+SEK\b",summary))
    previous=_minor(_one(r"Föregående faktura\s+("+AMOUNT+r")",summary))
    payments=_minor(_one(r"Nya inbetalningar\s+("+AMOUNT+r")",summary))
    purchases=_minor(_one(r"Nya köp\s+("+AMOUNT+r")",summary))
    reference=_one(r"\bOCR:\s*([0-9]{5,40})\b",summary)
    if not start<=end<=issue<=due or not 1<=(end-start).days<=62:
        raise ValueError("AMEX_PDF_DATE_INVALID")
    if previous+payments+purchases!=balance:
        raise ValueError("AMEX_PDF_TOTAL_MISMATCH")
    statement_id=sha256(f"{main}:{issue}:{reference}".encode()).hexdigest()
    rows=[]
    counts=Counter()
    subtotals=Counter()
    # Read each physical column top-to-bottom, and reset at each column.
    # This layout repeats the section heading for continuation columns.
    for text in columns:
        section=None
        card=None
        for line in text.splitlines():
            line=line.strip()
            if line=="Inbetalningar":
                section="payments";card=main
                continue
            if line.startswith("Nya köp för "):
                section="purchases"
                extra=re.search(r"Extrakort som slutar på\s+([0-9]{5})\b",line)
                if "Extrakort" in line and not extra:
                    raise ValueError("AMEX_PDF_CARD_INVALID")
                card=extra[1] if extra else main
                continue
            if line.startswith(("Summa nya inbetalningar","Summa nya köp för","Summan av alla nya köp")):
                section=None;card=None
                continue
            match=ROW.fullmatch(line)
            if not match:
                # Any transaction-looking line with no valid amount is
                # evidence of an unsupported extraction, not a row to skip.
                if re.match(r"^"+DATE+r"\s+"+DATE+r"\b",line):
                    raise ValueError("AMEX_PDF_ROW_INVALID")
                continue
            if section is None or card is None or len(rows)>=MAX_ROWS:
                raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
            trans,processed=_day(match[1]),_day(match[2])
            merchant=_clean(match[3])
            billed=_minor(match[4])
            if not merchant or len(merchant)>200 or not billed or not start<=processed<=end or trans>processed or (processed-trans).days>62:
                raise ValueError("AMEX_PDF_ROW_INVALID")
            subtotals[section]+=billed
            if section=="payments":
                kind="card_payment" if billed<0 and re.match(r"^(?:betalning mottagen|payment received)",merchant,re.I) else "unknown"
            elif billed>0:
                kind="fee" if re.search(r"\b(?:årsavgift|månadsavgift|avgift)\b",merchant,re.I) else "interest" if re.search(r"\bränta\b",merchant,re.I) else "purchase"
            else:
                kind="refund" if re.match(r"^(?:retur|återbetalning|refund)\b",merchant,re.I) else "unknown"
            key=(card,trans.isoformat(),processed.isoformat(),merchant.casefold(),billed)
            counts[key]+=1
            source_id=sha256(repr((statement_id,key,counts[key])).encode()).hexdigest()
            rows.append({"card":card,"source_id":source_id,"merchant":merchant,
                "booked_on":trans.isoformat(),"processed_on":processed.isoformat(),
                "amount":_amount(-billed),"currency":"SEK","type":kind})
    if not rows or subtotals["payments"]!=payments or subtotals["purchases"]!=purchases:
        raise ValueError("AMEX_PDF_TOTAL_MISMATCH")
    return {"statement_id":statement_id,"main_card":main,"issue_date":issue.isoformat(),
            "start":start.isoformat(),"end":end.isoformat(),"due":due.isoformat(),"balance_minor":balance,
            "previous_minor":previous,"payments_minor":payments,"purchases_minor":purchases,
            "reference":reference,"rows":rows}


def _parse_pdf_untrusted(raw):
    if not isinstance(raw,bytes) or not raw.startswith(b"%PDF-") or len(raw)>MAX_PDF_BYTES:
        raise ValueError("AMEX_PDF_INVALID")
    try:
        import io
        doc=PdfReader(io.BytesIO(raw),strict=False)
        if doc.is_encrypted or not 2<=len(doc.pages)<=MAX_PAGES:
            raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
        # Object parsing and stream decompression both happen inside the
        # resource-limited worker. Do not pre-decode streams in the parent.
        summary=doc.pages[0].extract_text() or ""
        if len(summary)>200_000:
            raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
        columns=[]
        for page in doc.pages[1:]:
            # pypdf emits text operators in content-stream order. Preserve
            # the established Amex semantics by classifying each glyph to a
            # fixed physical column and sorting within that column by y,x.
            width=float(page.mediabox.width); height=float(page.mediabox.height)
            rotation=int(page.get("/Rotate",0) or 0)%360
            if rotation or not 0.68<width/height<0.74:
                raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
            cut=width*273/595.2
            top=height*100/841.68
            lines=[[],[]]
            glyphs=0
            try:
                def visitor(text, cm, tm, font_dict, font_size):
                    nonlocal glyphs
                    glyphs+=len(text)
                    if glyphs>100_000:
                        raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
                    txt=mult(tm, cm)
                    x=float(txt[4]); y=float(txt[5])
                    if not text.strip() or y<top:
                        return
                    col=0 if x<cut else 1
                    lines[col].append((round(y,1),round(x,1),text))
                page.extract_text(visitor_text=visitor) or ""
            except Exception:
                raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED") from None
            for items in lines:
                items.sort(key=lambda item:(-item[0],item[1]))
                grouped=[]
                for y,x,text in items:
                    if not grouped or abs(grouped[-1][0]-y)>2.0:
                        grouped.append([y,[(x,text)]])
                    else:
                        grouped[-1][1].append((x,text))
                columns.append("\n".join(" ".join(t for _,t in sorted(parts)) for _,parts in grouped))
        return parse_text(summary,columns)
    except ValueError:
        raise
    except Exception:
        raise ValueError("AMEX_PDF_INVALID") from None


def _pdf_worker(raw, output):
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
        resource.setrlimit(resource.RLIMIT_AS, (PARSE_MEMORY_BYTES, PARSE_MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        signal.signal(signal.SIGXCPU, signal.SIG_DFL)
        output.send((True, _parse_pdf_untrusted(raw)))
    except ValueError as exc:
        output.send((False, str(exc)))
    except BaseException:
        # Never serialize parser internals, tracebacks, or document content.
        try:
            output.send((False, "AMEX_PDF_INVALID"))
        except Exception:
            pass
    finally:
        output.close()


def parse_pdf(raw):
    if not isinstance(raw, bytes) or not raw.startswith(b"%PDF-") or len(raw) > MAX_PDF_BYTES:
        raise ValueError("AMEX_PDF_INVALID")
    # Fork avoids copying the bounded upload into an intermediate file. The
    # worker has no file output and is terminated if it exceeds wall time.
    ctx = multiprocessing.get_context("fork")
    receiver, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_pdf_worker, args=(raw, sender), daemon=True)
    process.start()
    sender.close()
    try:
        if not receiver.poll(PARSE_TIMEOUT_SECONDS):
            process.terminate()
            process.join()
            raise ValueError("AMEX_PDF_TIMEOUT")
        ok, result = receiver.recv()
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join()
        if ok:
            return result
        raise ValueError(result if result in {"AMEX_PDF_INVALID", "AMEX_PDF_LAYOUT_UNSUPPORTED", "AMEX_PDF_TIMEOUT", "AMEX_PDF_DATE_INVALID", "AMEX_PDF_AMOUNT_INVALID", "AMEX_PDF_SUMMARY_INVALID", "AMEX_PDF_TOTAL_MISMATCH", "AMEX_PDF_CARD_INVALID", "AMEX_PDF_ROW_INVALID"} else "AMEX_PDF_INVALID")
    except (EOFError, OSError):
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
            process.join()
        raise ValueError("AMEX_PDF_INVALID") from None
    finally:
        receiver.close()


def invoice_batch(statement):
    # A document has a date, not a time. Normalize this date to midnight
    # UTC consistently so replay of the same invoice remains idempotent.
    stamp=statement["issue_date"]+"T00:00:00+00:00"
    invoice={"record_type":"invoice","source_record_id":statement["statement_id"],
        "observed_at":stamp,"evidence_kind":"issuer_document","counterparty":"American Express",
        "reference":statement["reference"],"amount_minor":statement["balance_minor"],"currency":"SEK",
        "invoice_due_date":statement["due"],"invoice_state":"open","payment_state":"unknown"}
    records=[invoice] if statement["balance_minor"]>0 else []
    return {"schema_version":"1","batch_id":"amex-pdf-"+statement["statement_id"],
        "source":"amex-pdf","source_user_alias":"amex-issuer","captured_at":stamp,
        "parser_version":"amex-statement-v1","data_classification":"private",
        "collections":[{"view_type":"invoices","observed_at":stamp,"scope":{},
            "coverage":{"state":"partial","rows_observed":len(records),"pagination_state":"unknown",
                        "reason":"One statement, not the complete invoice inbox."},
            "records":records}]}
