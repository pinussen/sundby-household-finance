"""Observed SEK spending and candidate monthly payments, from classified bookings."""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from unicodedata import normalize

from sqlalchemy import select

from .spending import EXPENSE_TYPES, FinancialAccount, FinancialCoverage, monthly_details


def coverage_by_account(database, start, end, account_id):
    with database.session() as session:
        accounts = select(FinancialAccount.id).where(FinancialAccount.currency == "SEK")
        if account_id is not None:
            accounts = accounts.where(FinancialAccount.id == account_id)
        windows = {key: [] for key in session.scalars(accounts)}
        query = select(FinancialCoverage).where(FinancialCoverage.account_id.in_(windows),
            FinancialCoverage.skipped == 0, FinancialCoverage.end_on > start,
            FinancialCoverage.start_on <= end).order_by(FinancialCoverage.start_on)
        for row in session.scalars(query):
            # The final fetch day can still be incomplete, as in financial_history.
            windows[row.account_id].append((row.start_on, row.end_on))
        return windows


def covers_month(windows, start, last):
    cursor = start
    for left, right in windows:
        if left > cursor:
            break
        cursor = max(cursor, right)
        if cursor > last:
            return True
    return False


def spending_trends(database, end_month, periods, account_id=None):
    end_index = end_month.year * 12 + end_month.month - 1
    if periods not in (3, 6, 12) or end_index - periods + 1 < 12:
        raise ValueError("INVALID_TREND_PERIOD")
    first_year, first_month = divmod(end_index - periods + 1, 12)
    windows = coverage_by_account(database, date(first_year, first_month + 1, 1),
                                  end_month.replace(day=monthrange(end_month.year, end_month.month)[1]), account_id)
    history = []
    series = defaultdict(lambda: defaultdict(list))
    for month_index in range(end_index - periods + 1, end_index + 1):
        year, zero_month = divmod(month_index, 12)
        details = monthly_details(database, year, zero_month + 1)
        start = date(year, zero_month + 1, 1)
        month = start.isoformat()[:7]
        last = start.replace(day=monthrange(year, start.month)[1])
        covered = sum(covers_month(intervals, start, last) for intervals in windows.values())
        complete = bool(windows) and covered == len(windows)
        rows = [row for row in details["rows"] if row["currency"] == "SEK"
                and (account_id is None or row["account_id"] == account_id)]
        categories = defaultdict(int)
        for row in rows:
            if row["event_type"] in EXPENSE_TYPES:
                categories[row["category"] or "Oklassificerat"] -= row["amount_minor"]
            if row["event_type"] == "purchase":
                name = " ".join(normalize("NFKC", row["merchant"]).casefold().split())
                if name not in {"", "unknown", "unknown recipient", "okänd", "okänd mottagare"}:
                    series[row["account_id"], name][month_index].append(row)
        history.append({"month": month, "booking_count": len(rows),
                        "covered_accounts": covered, "account_count": len(windows),
                        "fully_covered": complete,
                        "unclassified_inflow_minor": sum(row["amount_minor"] for row in rows
                            if row["event_type"] == "unknown" and row["amount_minor"] > 0),
                        "unknown_count": sum(row["event_type"] == "unknown" for row in rows),
                        "net_spending_minor": sum(categories.values()) if rows or complete else None,
                        "categories": [{"category": key, "amount_minor": value}
                                       for key, value in sorted(categories.items())]})

    candidates = []
    for by_month in series.values():
        streak = []
        for idx in range(end_index, end_index - periods, -1):
            matches = by_month.get(idx, [])
            if len(matches) != 1:
                break
            row = matches[0]
            if streak:
                gap = (date.fromisoformat(streak[-1]["date"]) - date.fromisoformat(row["date"])).days
                if not 20 <= gap <= 40:
                    break
            streak.append(row)
        if len(streak) >= 3:
            latest = streak[0]
            candidates.append({"merchant": latest["merchant"], "account": latest["account"],
                               "months": len(streak), "latest_minor": -latest["amount_minor"],
                               "first_minor": -streak[-1]["amount_minor"],
                               "transaction_ids": [r["id"] for r in reversed(streak)]})
    candidates.sort(key=lambda c: (-c["latest_minor"], c["merchant"], c["account"]))
    # Only average complete, classified periods. Round half an öre away from zero.
    mean = None
    if all(m["fully_covered"] and not m["unknown_count"] for m in history):
        total = sum(m["net_spending_minor"] for m in history)
        mean = (1 if total >= 0 else -1) * ((2 * abs(total) + periods) // (2 * periods))
    return {"months": history, "monthly_candidates": candidates, "average_minor": mean}
