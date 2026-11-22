"""Narrow invoice relationships between a private mailbox and a bank."""

from sqlalchemy import select

from .import_models import CurrentRecord
from .sync_models import SyncMatch


def mailbox_pair(left, right):
    return left != right and "kivra" in {left, right} and bool({left, right} & {"seb", "nordea"})


def mailbox_alias_ids(session, account_id):
    """An explicitly reused mailbox identity survives key expiration."""
    return set(session.scalars(select(SyncMatch.record_id).join(
        CurrentRecord, SyncMatch.record_id == CurrentRecord.record_id,
    ).where(SyncMatch.observation_source == "kivra", CurrentRecord.account_id == account_id,
            CurrentRecord.record_type == "invoice")))


def mailbox_counterpart(row, *, account_id, source, source_user_alias, record_type, alias_ids=()):
    """Other bank identities need a previously confirmed mailbox association."""
    return bool(
        row is not None and row.account_id == account_id and row.record_type == record_type
        and (mailbox_pair(source, row.data.get("source"))
             or record_type == "invoice" and row.record_id in alias_ids
             and source in {"seb", "nordea"} and row.data.get("source") in {"seb", "nordea"}
             and source != row.data.get("source"))
        and row.data.get("source_user_alias") == source_user_alias
        and row.data.get("data_classification") == "private"
        and row.data.get("source_record_id")
        and (record_type != "payment" or row.data.get("direction") == "out")
    )
