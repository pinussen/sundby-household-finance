"""Swedish Amex activity CSV. Keep only the normalized card transactions."""
import csv
from datetime import date
import hashlib
import hmac
import io
import json
import re
import time
import unicodedata

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
HEADER = ("Datum","Beskrivning","Kortmedlem","Konto #","Belopp","Utökade specifikationer",
          "Visas på ditt kontoutdrag som","Adress","Ort","Postnummer","Land","Referens","Kategori")


def _normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _minor(value):
    match = re.fullmatch(r"(-?)([0-9]{1,14}|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3}){1,4}),([0-9]{2})", value.strip())
    if not match:
        raise ValueError("AMEX_AMOUNT_INVALID")
    sign, whole, cents = match.groups()
    minor = int(re.sub(r"\s","",whole))*100+int(cents)
    if not 0 < minor <= 9_000_000_000_000_000:
        raise ValueError("AMEX_AMOUNT_INVALID")
    return -minor if sign else minor


def _kind(description, category, minor):
    label = _normal(description).casefold()
    if re.fullmatch(r"(?:betalning mottagen(?:, tack)?|payment received|tack för din betalning|thank you for your payment|inbetalning|payment|betalning)(?:[.!])?", label):
        return "card_payment" if minor > 0 else "unknown"
    if re.search(r"\b(?:betalning|payment|inbetalning|överföring|transfer|kredit|credit|återbetalning|refund|retur|ränta|interest|avgift|fee)\b", label):
        if minor > 0 and re.match(r"^(?:återbetalning|refund|retur)\b",label):
            return "refund"
        if minor < 0 and re.match(r"^(?:avgift|fee)\b",label):
            return "fee"
        if minor < 0 and re.match(r"^(?:ränta|interest)\b",label):
            return "interest"
        return "unknown"
    return "purchase" if minor < 0 and category else "unknown"


def parse_activity(text, *, date_order, positive_charges):
    if not isinstance(text,str) or len(text.encode("utf-8")) > MAX_BYTES or "\x00" in text:
        raise ValueError("AMEX_FILE_INVALID")
    if date_order not in {"dmy","mdy"} or type(positive_charges) is not bool:
        raise ValueError("AMEX_FORMAT_INVALID")
    try:
        reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"),newline=""),strict=True)
        if tuple(next(reader,[])) != HEADER:
            raise ValueError("AMEX_HEADER_INVALID")
        seen, rows, card = {}, [], None
        skipped = 0
        for line in reader:
            if not line or all(not field.strip() for field in line):
                continue
            if len(line)!=len(HEADER) or len(rows)+skipped>=MAX_ROWS or any(len(field)>10000 for field in line):
                raise ValueError("AMEX_ROW_INVALID")
            raw = dict(zip(HEADER,line))
            member = _normal(raw["Kortmedlem"])
            mask = raw["Konto #"].strip()
            if not member or len(member)>200 or not re.fullmatch(r"-[0-9]{5}",mask):
                raise ValueError("AMEX_CARD_INVALID")
            key = (member.casefold(),mask)
            if card is None:
                card = key
            if key != card:
                raise ValueError("AMEX_MULTIPLE_CARDS")
            value = re.fullmatch(r"([0-9]{2})/([0-9]{2})/([0-9]{4})",raw["Datum"].strip())
            if not value:
                raise ValueError("AMEX_DATE_INVALID")
            first,second,year = map(int,value.groups())
            day,month = (first,second) if date_order=="dmy" else (second,first)
            try:
                booked = date(year,month,day)
            except ValueError:
                raise ValueError("AMEX_DATE_INVALID") from None
            minor = _minor(raw["Belopp"])
            if positive_charges:
                minor = -minor
            desc = _normal(raw["Beskrivning"])
            if not desc or len(desc)>200 or any(ord(x)<32 for x in desc):
                raise ValueError("AMEX_ROW_INVALID")
            reference = raw["Referens"].strip()
            if reference.startswith("'") and reference.endswith("'"):
                reference=reference[1:-1]
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,159}",reference):
                raise ValueError("AMEX_REFERENCE_INVALID")
            source_id = hashlib.sha256(("amex-csv:"+reference).encode()).hexdigest()
            category = _normal(raw["Kategori"])
            kind = _kind(desc,category,minor)
            amount = ("-" if minor<0 else "")+str(abs(minor)//100)+"."+str(abs(minor)%100).zfill(2)
            row = {"source_id":source_id,"merchant":desc,"booked_on":booked.isoformat(),
                   "amount":amount,"currency":"SEK","type":kind}
            if source_id in seen:
                if seen[source_id]!=row:
                    raise ValueError("AMEX_REFERENCE_CONFLICT")
                skipped+=1
                continue
            seen[source_id]=row
            rows.append(row)
    except (csv.Error,UnicodeError):
        raise ValueError("AMEX_FILE_INVALID") from None
    if not rows or card is None:
        raise ValueError("AMEX_EMPTY_FILE")
    suffix = hashlib.sha256(json.dumps(card,ensure_ascii=False).encode()).hexdigest()[:16]
    alias = "Amex "+card[1]+" ("+suffix+")"
    return {"version":1,"transport":"amex-csv","account":{"alias":alias,"kind":"card","currency":"SEK"},
            "transactions":rows}, skipped


def preview(text, *, date_order, positive_charges):
    payload, skipped = parse_activity(text,date_order=date_order,positive_charges=positive_charges)
    rows = [{"date":r["booked_on"],"merchant":r["merchant"],"amount_minor":int(r["amount"].replace(".","")),
             "currency":"SEK","type":r["type"]} for r in payload["transactions"]]
    return {"account":payload["account"]["alias"],"rows":rows,"duplicates_in_file":skipped,
            "unknown":sum(r["type"]=="unknown" for r in rows)}


def token(secret, actor, text, date_order, positive_charges, *, now=None):
    expires = int(time.time() if now is None else now)+1800
    return _signature(secret, actor, text, date_order, positive_charges, expires)


def _signature(secret, actor, text, date_order, positive_charges, expires):
    digest=hashlib.sha256(text.encode("utf-8")).hexdigest()
    message=json.dumps([actor,digest,date_order,positive_charges,expires],separators=(",",":")).encode()
    return str(expires)+"."+hmac.new(secret,message,"sha256").hexdigest()


def verify_token(secret, actor, text, date_order, positive_charges, value, *, now=None):
    now = int(time.time() if now is None else now)
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{64}",value):
        raise ValueError("AMEX_PREVIEW_INVALID")
    expires=int(value.split(".",1)[0])
    if not now<=expires<=now+1800:
        raise ValueError("AMEX_PREVIEW_EXPIRED")
    if not hmac.compare_digest(value,_signature(secret,actor,text,date_order,positive_charges,expires)):
        raise ValueError("AMEX_PREVIEW_INVALID")
