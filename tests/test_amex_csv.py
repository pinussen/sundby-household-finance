import csv
import io
import pytest
from household_finance import amex_csv
from household_finance.spending import import_booked, monthly_details

def activity(*rows):
    f=io.StringIO()
    w=csv.writer(f)
    w.writerow(amex_csv.HEADER)
    for day,description,amount,ref in rows:
        w.writerow([day,description,"Invented Member","-12345",amount,"private note","", "private address","","","","'AT"+ref+"'","Invented category"])
    return f.getvalue()

def parse(text):
    return amex_csv.parse_activity(text,date_order="dmy",positive_charges=True)

def test_amex_format_and_sign_and_overlap(storage):
    database,_=storage
    a=("13/11/2030","Invented shop","123,45","001")
    b=("14/11/2030","Betalning mottagen","-200,00","002")
    p,skip=parse(activity(a,b,a))
    assert skip==1
    assert [r["type"] for r in p["transactions"]]==["purchase","card_payment"]
    assert [r["amount"] for r in p["transactions"]]==["-123.45","200.00"]
    assert "private address" not in repr(p) and "Invented Member" not in repr(p)
    assert import_booked(database,p,reject_changes=True)["inserted"]==2
    q,_=parse(activity(b,("15/11/2030","Invented shop","1,50","003")))
    assert import_booked(database,q,reject_changes=True)=={"inserted":1,"updated":0,"unchanged":1}
    bad,_=parse(activity(("13/11/2030","Invented shop","999,45","001")))
    with pytest.raises(ValueError,match="AMEX_REFERENCE_CONFLICT"):
        import_booked(database,bad,reject_changes=True)
    assert len(monthly_details(database,2030,11)["rows"])==3

def test_invalid_values_and_preview_binding():
    with pytest.raises(ValueError,match="AMEX_AMOUNT_INVALID"):
        parse(activity(("13/11/2030","Shop","1,234","001")))
    text=activity(("13/11/2030","Shop","1,23","001"))
    with pytest.raises(ValueError,match="AMEX_DATE_INVALID"):
        amex_csv.parse_activity(text,date_order="mdy",positive_charges=True)
    key=b"synthetic"
    v=amex_csv.token(key,"a",text,"dmy",True,now=1)
    amex_csv.verify_token(key,"a",text,"dmy",True,v,now=2)
    for actor,body,order,sign in [("b",text,"dmy",True),("a",text+" ","dmy",True),("a",text,"mdy",True),("a",text,"dmy",False)]:
        with pytest.raises(ValueError,match="AMEX_PREVIEW_INVALID"):
            amex_csv.verify_token(key,actor,body,order,sign,v,now=2)
    with pytest.raises(ValueError,match="AMEX_PREVIEW_EXPIRED"):
        amex_csv.verify_token(key,"a",text,"dmy",True,v,now=1802)
