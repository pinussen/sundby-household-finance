"""Bounded parser for the Swedish two-column Amex statement layout.

No OCR, external requests or raw file storage. Reject unsupported layouts,
missing rows and inconsistent totals rather than treating a partial parse
as complete. The raw card number, member names and addresses are discarded.
"""
from collections import Counter
from datetime import date
from hashlib import sha256
import re
import unicodedata

import pymupdf

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_ROWS = 1000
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


def parse_pdf(raw):
    if not isinstance(raw,bytes) or not raw.startswith(b"%PDF-") or len(raw)>MAX_PDF_BYTES:
        raise ValueError("AMEX_PDF_INVALID")
    try:
        with pymupdf.open(stream=raw,filetype="pdf") as doc:
            if doc.needs_pass or not 2<=len(doc)<=MAX_PAGES:
                raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
            summary=doc[0].get_text(sort=True)
            columns=[]
            for page in list(doc)[1:]:
                # Known A4 two-column statement: left starts ~14pt,
                # right starts ~281pt. Scale cut with page width.
                width,height=page.rect.width,page.rect.height
                if page.rotation or not 0.68<width/height<0.74:
                    raise ValueError("AMEX_PDF_LAYOUT_UNSUPPORTED")
                cut=width*273/595.2
                top=height*100/841.68
                for left,right in [(0,cut),(cut,width)]:
                    columns.append(page.get_text(clip=pymupdf.Rect(left,top,right,height),sort=True))
            return parse_text(summary,columns)
    except ValueError:
        raise
    except Exception:
        raise ValueError("AMEX_PDF_INVALID") from None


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
