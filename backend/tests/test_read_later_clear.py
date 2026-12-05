"""POST /news/read-later/clear.

The read-later backlog chart exists to show what retention would already
have deleted if those items hadn't been saved -- but it was read-only, so
the 30d+ bucket was a number you could look at and nothing else. This is
the action on it.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import NewsCluster, NewsItem, Source
from app.services.read_later import (
    BACKLOG_BUCKET_KEYS,
    bucket_bounds,
    bucket_cutoffs,
    bucket_for_age,
)


class TestBuckets:
    def test_every_age_lands_in_exactly_one_bucket(self):
        for age in (0, 0.5, 1, 2.9, 3, 6.9, 7, 13.9, 14, 29.9, 30, 365):
            assert bucket_for_age(age) in BACKLOG_BUCKET_KEYS

    def test_boundaries_are_lower_inclusive_upper_exclusive(self):
        assert bucket_for_age(0.99) == "under_1d"
        assert bucket_for_age(1.0) == "1_3d"
        assert bucket_for_age(2.99) == "1_3d"
        assert bucket_for_age(3.0) == "3_7d"
        assert bucket_for_age(29.99) == "14_30d"
        assert bucket_for_age(30.0) == "over_30d"

    def test_the_oldest_bucket_is_open_ended(self):
        assert bucket_for_age(10_000) == "over_30d"
        assert bucket_bounds("over_30d") == (30, None)

    def test_a_future_timestamp_belongs_to_no_bucket(self):
        # Clock skew between a feed's pubDate and this machine; counting it
        # as "brand new" would be a lie, so it is simply not bucketed.
        assert bucket_for_age(-1) is None

    def test_cutoffs_invert_age_into_timestamps(self):
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        not_before, before = bucket_cutoffs("3_7d", now)
        # An older item has an EARLIER timestamp, so the bucket's lower age
        # bound (3 days) becomes the upper timestamp bound.
        assert before == now - timedelta(days=3)
        assert not_before == now - timedelta(days=7)

    def test_the_oldest_bucket_has_no_lower_timestamp_bound(self):
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        not_before, before = bucket_cutoffs("over_30d", now)
        assert not_before is None
        assert before == now - timedelta(days=30)

    def test_unknown_bucket_raises(self):
        with pytest.raises(KeyError):
            bucket_bounds("last_tuesday")


@pytest.fixture
def source(db_session, auth_client):
    src = Source(id=uuid.uuid4(), user_id=auth_client.current_user.id, name="Feed",
                 source_type="rss", config={"url": "https://a.example/feed"}, is_active=True)
    db_session.add(src)
    db_session.flush()
    return src


def _item(db_session, source, user_id, *, age_days, saved=True, read=False):
    item = NewsItem(
        id=uuid.uuid4(), user_id=user_id, source_id=source.id,
        title=f"Story {age_days}d", url=f"https://a.example/{uuid.uuid4().hex}",
        url_hash=uuid.uuid4().hex, read_later=saved, is_read=read,
        fetched_at=datetime.now(timezone.utc) - timedelta(days=age_days),
    )
    db_session.add(item)
    db_session.flush()
    return item


def _cluster(db_session, user_id, *, age_days, saved=True, read=False):
    cluster = NewsCluster(id=uuid.uuid4(), user_id=user_id, read_later=saved, is_read=read)
    cluster.created_at = datetime.now(timezone.utc) - timedelta(days=age_days)
    db_session.add(cluster)
    db_session.flush()
    return cluster


def _clear(client, bucket="over_30d"):
    return client.post("/api/news/read-later/clear", json={"bucket": bucket})


def _backlog(client):
    return client.get("/api/stats/read-later-backlog").json()


class TestClearEndpoint:
    def test_requires_auth(self, client):
        assert _clear(client).status_code == 401

    def test_422s_for_an_unknown_bucket(self, auth_client):
        assert _clear(auth_client, bucket="last_tuesday").status_code == 422

    def test_clears_only_the_named_bucket(self, auth_client, db_session, source):
        user = auth_client.current_user
        old = _item(db_session, source, user.id, age_days=40)
        recent = _item(db_session, source, user.id, age_days=2)
        db_session.commit()

        assert _clear(auth_client).json() == {"cleared": 1}
        db_session.refresh(old)
        db_session.refresh(recent)
        assert old.read_later is False
        assert recent.read_later is True

    def test_marks_cleared_items_read_so_they_do_not_resurface(self, auth_client, db_session, source):
        # Un-saving alone would drop them back into the unread feed as if
        # they were new, which is the opposite of "I'm never reading these".
        user = auth_client.current_user
        old = _item(db_session, source, user.id, age_days=40)
        db_session.commit()

        _clear(auth_client)
        db_session.refresh(old)
        assert old.is_read is True

    def test_does_not_delete_anything(self, auth_client, db_session, source):
        # read_later=True is what exempts a row from cleanup_old_items;
        # clearing the flag hands it back to normal retention instead of
        # destroying it here.
        user = auth_client.current_user
        old = _item(db_session, source, user.id, age_days=40)
        db_session.commit()

        _clear(auth_client)
        assert db_session.get(NewsItem, old.id) is not None

    def test_clears_clusters_as_well_as_items(self, auth_client, db_session, source):
        user = auth_client.current_user
        _item(db_session, source, user.id, age_days=40)
        cluster = _cluster(db_session, user.id, age_days=40)
        db_session.commit()

        assert _clear(auth_client).json() == {"cleared": 2}
        db_session.refresh(cluster)
        assert cluster.read_later is False
        assert cluster.is_read is True

    def test_ignores_rows_that_were_never_saved(self, auth_client, db_session, source):
        user = auth_client.current_user
        _item(db_session, source, user.id, age_days=40, saved=False)
        db_session.commit()

        assert _clear(auth_client).json() == {"cleared": 0}

    def test_ignores_saved_but_already_read_rows(self, auth_client, db_session, source):
        # Same scope as the chart: a kept-for-reference item that's been
        # read isn't backlog pressure and isn't counted, so it must not be
        # swept up by the button on that chart either.
        user = auth_client.current_user
        kept = _item(db_session, source, user.id, age_days=40, read=True)
        db_session.commit()

        assert _clear(auth_client).json() == {"cleared": 0}
        db_session.refresh(kept)
        assert kept.read_later is True

    def test_does_not_touch_another_users_backlog(self, auth_client, db_session, make_user, source):
        other = make_user(username="bob")
        other_src = Source(id=uuid.uuid4(), user_id=other.id, name="Theirs", source_type="rss",
                           config={"url": "https://b.example/feed"}, is_active=True)
        db_session.add(other_src)
        db_session.flush()
        theirs = _item(db_session, other_src, other.id, age_days=40)
        db_session.commit()

        assert _clear(auth_client).json() == {"cleared": 0}
        db_session.refresh(theirs)
        assert theirs.read_later is True

    @pytest.mark.parametrize("bucket,age,other_age", [
        ("under_1d", 0.5, 2),
        ("1_3d", 2, 5),
        ("3_7d", 5, 10),
        ("7_14d", 10, 20),
        ("14_30d", 20, 40),
        ("over_30d", 40, 20),
    ])
    def test_each_bucket_selects_its_own_range(self, auth_client, db_session, source, bucket, age, other_age):
        user = auth_client.current_user
        target = _item(db_session, source, user.id, age_days=age)
        spared = _item(db_session, source, user.id, age_days=other_age)
        db_session.commit()

        assert _clear(auth_client, bucket=bucket).json() == {"cleared": 1}
        db_session.refresh(target)
        db_session.refresh(spared)
        assert target.read_later is False
        assert spared.read_later is True

    def test_the_chart_reflects_the_clear(self, auth_client, db_session, source):
        # The whole point: the number the button was rendered next to goes
        # to zero, and the rest of the chart is untouched.
        user = auth_client.current_user
        _item(db_session, source, user.id, age_days=40)
        _item(db_session, source, user.id, age_days=40)
        _item(db_session, source, user.id, age_days=2)
        db_session.commit()

        before = {b["key"]: b["count"] for b in _backlog(auth_client)["buckets"]}
        assert before["over_30d"] == 2
        assert before["1_3d"] == 1

        _clear(auth_client)

        after_body = _backlog(auth_client)
        after = {b["key"]: b["count"] for b in after_body["buckets"]}
        assert after["over_30d"] == 0
        assert after["1_3d"] == 1
        assert after_body["total"] == 1
