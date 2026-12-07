"""Compact household status, derived from existing local observations."""
from datetime import date, timedelta
from .forecast import _day


def bill_counts(views, today):
    counts={"observed":0,"scheduled":0,"paid":0,"action":0,"unassigned":0}
    seen=set()
    first=today-timedelta(days=29)
    for view in views:
        for row in view.get("status_rows",[]):
            if row.get("kind")!="invoice" or row.get("record_id") in seen:continue
            seen.add(row["record_id"])
            status=row.get("status")
            if status=="cancelled":continue
            if status=="booked":
                days=[_day(d) for d in row.get("booked_dates",[])]
                # Explicit executed order without a separate bank entry
                # may still have a date in its observed payment evidence.
                days.extend(_day(e.get("date")) for e in row.get("evidence",[])
                            if e.get("record_type") in {"payment","booked_transaction"}
                            and e.get("payment_state")=="booked")
                if any(d and first<=d<=today for d in days):counts["paid"]+=1
                continue
            counts["scheduled" if status=="scheduled" else "observed"]+=1
            if row.get("action_required"):counts["action"]+=1
            if (row.get("allocation") or {}).get("kind")=="unassigned":counts["unassigned"]+=1
    return counts


def mini_history(report):
    """Fixed scope, never sum missing accounts as zero."""
    total=report["total"]
    future=report["forecast"]
    subset=report.get("forecast_subset",{})
    count=len(report["accounts"])
    if any(p["amount_minor"] is not None for p in future):
        return {"points":total+future,"scope":"Alla importerade bankkonton","accounts":count,"total_accounts":count}
    if subset.get("account_ids"):
        return {"points":subset["points"]+subset["forecast"],
                "scope":" · ".join(subset["labels"]),"accounts":len(subset["account_ids"]),"total_accounts":count}
    return {"points":total+future,"scope":"Alla importerade bankkonton","accounts":count,"total_accounts":count}
