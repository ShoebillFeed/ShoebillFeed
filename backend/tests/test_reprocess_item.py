"""POST /news/{id}/reprocess.

The endpoint and frontend's newsApi.reprocess() both existed for a long
time with nothing in the UI calling them, so this path was never covered.
NewsCard now has a re-run button wired to it, and that button's visible
behaviour depends on the response clearing llm_processed: the card falls
back to its "processing…" state until the queued task writes new results.
"""

import uuid
from unittest.mock import patch

import pytest

from app.models import NewsItem, Source


@pytest.fixture
def processed_item(db_session, auth_client):
    user = auth_client.current_user
    src = Source(id=uuid.uuid4(), user_id=user.id, name="Feed A", source_type="rss",
                 config={"url": "https://a.example/feed"}, is_active=True)
    db_session.add(src)
    item = NewsItem(
        id=uuid.uuid4(), user_id=user.id, source_id=src.id,
        title="A story", url="https://a.example/1", url_hash=uuid.uuid4().hex,
        abstract="A stale summary", llm_processed=True,
    )
    db_session.add(item)
    db_session.flush()
    return item


def _reprocess(client, item_id):
    with patch("app.tasks.process_tasks.process_news_item.apply_async") as apply_async:
        resp = client.post(f"/api/news/{item_id}/reprocess")
    return resp, apply_async


def test_queues_the_item_on_the_process_queue(auth_client, processed_item):
    resp, apply_async = _reprocess(auth_client, processed_item.id)

    assert resp.status_code == 200
    assert resp.json() == {"queued": True}
    apply_async.assert_called_once()
    # concurrency-1 queue, so this must not land on fetch/default
    assert apply_async.call_args.kwargs["queue"] == "process"
    assert apply_async.call_args.kwargs["args"] == [str(processed_item.id)]


def test_clears_llm_processed_so_the_card_shows_processing(auth_client, db_session, processed_item):
    _reprocess(auth_client, processed_item.id)

    db_session.refresh(processed_item)
    assert processed_item.llm_processed is False
    # The old abstract is deliberately left in place -- the task overwrites
    # it, and blanking it first would flash an empty card for the whole
    # round trip.
    assert processed_item.abstract == "A stale summary"


def test_404s_for_another_users_item(auth_client, db_session, make_user, processed_item):
    other = make_user(username="bob")
    foreign = NewsItem(
        id=uuid.uuid4(), user_id=other.id, source_id=processed_item.source_id,
        title="Theirs", url="https://a.example/2", url_hash=uuid.uuid4().hex,
        llm_processed=True,
    )
    db_session.add(foreign)
    db_session.flush()

    resp, apply_async = _reprocess(auth_client, foreign.id)
    assert resp.status_code == 404
    apply_async.assert_not_called()


def test_404s_for_an_unknown_id(auth_client):
    resp, apply_async = _reprocess(auth_client, uuid.uuid4())
    assert resp.status_code == 404
    apply_async.assert_not_called()


def test_requires_auth(auth_client, processed_item):
    # auth_client IS client with a cookie set, so asking for both fixtures
    # would hand back the same already-authenticated client.
    auth_client.cookies.clear()
    resp, apply_async = _reprocess(auth_client, processed_item.id)
    assert resp.status_code == 401
    apply_async.assert_not_called()
