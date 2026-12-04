"""GET /settings/processing-backlog.

Processing is LIFO (newest first), which is what keeps this morning's news
ahead of yesterday's leftovers. The documented tradeoff is that a backlog
growing faster than throughput never drains its tail -- and nothing in the
app reported the backlog at all, so that symptom was invisible. See
tasks/process_tasks.py::unprocessed_item_ids.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import NewsCluster, NewsItem, Source


@pytest.fixture
def source(db_session, auth_client):
    src = Source(id=uuid.uuid4(), user_id=auth_client.current_user.id, name="Feed A",
                 source_type="rss", config={"url": "https://a.example/feed"}, is_active=True)
    db_session.add(src)
    db_session.flush()
    return src


def _item(db_session, source, user_id, *, processed=False, fetched_at=None, cluster_id=None):
    item = NewsItem(
        id=uuid.uuid4(), user_id=user_id, source_id=source.id, cluster_id=cluster_id,
        title="A story", url=f"https://a.example/{uuid.uuid4().hex}", url_hash=uuid.uuid4().hex,
        llm_processed=processed, fetched_at=fetched_at or datetime.now(timezone.utc),
    )
    db_session.add(item)
    db_session.flush()
    return item


def _cluster(db_session, user_id, *, processed=False, created_at=None):
    cluster = NewsCluster(id=uuid.uuid4(), user_id=user_id, llm_processed=processed)
    if created_at is not None:
        cluster.created_at = created_at
    db_session.add(cluster)
    db_session.flush()
    return cluster


def _get(client):
    return client.get("/api/settings/processing-backlog")


def test_requires_auth(client):
    assert _get(client).status_code == 401


def test_reports_zero_when_everything_is_processed(auth_client, db_session, source):
    _item(db_session, source, auth_client.current_user.id, processed=True)
    db_session.commit()

    body = _get(auth_client).json()
    assert body == {"items": 0, "clusters": 0, "total": 0, "oldest_unprocessed_at": None}


def test_counts_unprocessed_items_and_clusters_separately(auth_client, db_session, source):
    user = auth_client.current_user
    _item(db_session, source, user.id)
    _item(db_session, source, user.id)
    _item(db_session, source, user.id, processed=True)
    _cluster(db_session, user.id)
    _cluster(db_session, user.id, processed=True)
    db_session.commit()

    body = _get(auth_client).json()
    assert body["items"] == 2
    assert body["clusters"] == 1
    assert body["total"] == 3


def test_excludes_clustered_member_items(auth_client, db_session, source):
    # A clustered item is processed via its cluster (process_cluster), never
    # on its own, so counting it as well would double-count the same story.
    user = auth_client.current_user
    cluster = _cluster(db_session, user.id)
    _item(db_session, source, user.id, cluster_id=cluster.id)
    _item(db_session, source, user.id, cluster_id=cluster.id)
    db_session.commit()

    body = _get(auth_client).json()
    assert body["items"] == 0
    assert body["clusters"] == 1
    assert body["total"] == 1


def test_oldest_timestamp_is_the_tail_of_the_backlog(auth_client, db_session, source):
    user = auth_client.current_user
    now = datetime.now(timezone.utc)
    _item(db_session, source, user.id, fetched_at=now - timedelta(hours=1))
    _item(db_session, source, user.id, fetched_at=now - timedelta(days=3))
    _item(db_session, source, user.id, fetched_at=now)
    db_session.commit()

    oldest = datetime.fromisoformat(_get(auth_client).json()["oldest_unprocessed_at"])
    assert abs((oldest - (now - timedelta(days=3))).total_seconds()) < 2


def test_oldest_timestamp_ignores_already_processed_rows(auth_client, db_session, source):
    user = auth_client.current_user
    now = datetime.now(timezone.utc)
    _item(db_session, source, user.id, fetched_at=now - timedelta(days=10), processed=True)
    _item(db_session, source, user.id, fetched_at=now - timedelta(hours=2))
    db_session.commit()

    oldest = datetime.fromisoformat(_get(auth_client).json()["oldest_unprocessed_at"])
    assert abs((oldest - (now - timedelta(hours=2))).total_seconds()) < 2


def test_oldest_timestamp_spans_items_and_clusters(auth_client, db_session, source):
    # NewsCluster has no fetched_at, so created_at stands in -- the same
    # substitution unprocessed_cluster_ids makes. The older of the two wins
    # regardless of which table it came from.
    user = auth_client.current_user
    now = datetime.now(timezone.utc)
    _item(db_session, source, user.id, fetched_at=now - timedelta(hours=1))
    _cluster(db_session, user.id, created_at=now - timedelta(days=5))
    db_session.commit()

    oldest = datetime.fromisoformat(_get(auth_client).json()["oldest_unprocessed_at"])
    assert abs((oldest - (now - timedelta(days=5))).total_seconds()) < 2


def test_is_scoped_to_the_current_user(auth_client, db_session, make_user, source):
    # Shared sources are fanned out per user, so a global count would not
    # mean anything to any one reader.
    other = make_user(username="bob")
    other_src = Source(id=uuid.uuid4(), user_id=other.id, name="Theirs", source_type="rss",
                       config={"url": "https://b.example/feed"}, is_active=True)
    db_session.add(other_src)
    db_session.flush()
    _item(db_session, other_src, other.id)
    _cluster(db_session, other.id)
    _item(db_session, source, auth_client.current_user.id)
    db_session.commit()

    body = _get(auth_client).json()
    assert body["items"] == 1
    assert body["clusters"] == 0
    assert body["total"] == 1
