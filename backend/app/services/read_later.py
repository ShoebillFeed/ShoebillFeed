"""Read-later backlog age buckets, shared by the chart and the bulk clear.

`_BACKLOG_AGE_BUCKETS` used to live in `api/stats.py` as a private
constant. It moved here once `POST /news/read-later/clear` needed the same
definition: "the 30d+ bucket" has to mean exactly the same set of rows
whether it is being counted for the chart or emptied by the button on it,
and two copies of the boundaries would eventually disagree.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

# (key, lower bound in days inclusive, upper bound in days exclusive).
# Tops out at 30 days to line up with cleanup_old_items' retention sweep
# (tasks/fetch_tasks.py): read_later is the one flag that exempts an item
# from it, so "30d+" answers "how much of this would already be gone if I
# hadn't saved it".
BACKLOG_AGE_BUCKETS: list[tuple[str, int, int | None]] = [
    ("under_1d", 0, 1),
    ("1_3d", 1, 3),
    ("3_7d", 3, 7),
    ("7_14d", 7, 14),
    ("14_30d", 14, 30),
    ("over_30d", 30, None),
]

BACKLOG_BUCKET_KEYS = tuple(key for key, _, _ in BACKLOG_AGE_BUCKETS)


def bucket_for_age(age_days: float) -> str | None:
    """The bucket an age in days falls into, or None if it predates all of
    them (a clock skew / future timestamp)."""
    for key, lo, hi in BACKLOG_AGE_BUCKETS:
        if age_days >= lo and (hi is None or age_days < hi):
            return key
    return None


def bucket_bounds(key: str) -> tuple[int, int | None]:
    """The (lower, upper) day bounds of one bucket. Raises KeyError for an
    unknown key so the caller can turn that into a 422."""
    for bucket_key, lo, hi in BACKLOG_AGE_BUCKETS:
        if bucket_key == key:
            return lo, hi
    raise KeyError(key)


def bucket_cutoffs(key: str, now: datetime | None = None) -> tuple[datetime | None, datetime]:
    """Translate a bucket into the timestamp range that selects it.

    Returns `(not_before, before)` for use as
    `not_before <= timestamp < before`. Note the inversion: an *older*
    item has an *earlier* timestamp, so the bucket's lower age bound
    becomes the upper timestamp bound. `not_before` is None for the
    open-ended oldest bucket.

    Doing this as a timestamp comparison rather than computing each row's
    age in Python is what lets the bulk clear run as one UPDATE instead of
    loading every saved item to filter it.
    """
    now = now or datetime.now(timezone.utc)
    lo, hi = bucket_bounds(key)
    before = now - timedelta(days=lo)
    not_before = None if hi is None else now - timedelta(days=hi)
    return not_before, before
