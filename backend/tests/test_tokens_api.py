"""GET /tokens, with the revocation hints.

An API token nothing is using is one more credential that can leak, and the
list gave no way to spot one: last_used_at was shown, but a token minted
this morning read exactly like one minted six months ago and never touched.
`is_unused`/`is_dormant` are computed server-side for the same reason
SourceOut.is_stale is -- the thresholds belong next to the data rather than
duplicated in the UI.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.api.tokens import (
    _DORMANT_AFTER_DAYS,
    _UNUSED_GRACE_DAYS,
    _is_dormant,
    _is_unused,
)
from app.models.api_token import ApiToken


def _token(db_session, user_id, *, name="tok", created_days_ago=0, used_days_ago=None):
    now = datetime.now(timezone.utc)
    token = ApiToken(
        id=uuid.uuid4(), user_id=user_id, name=name,
        token_hash=uuid.uuid4().hex,
        last_used_at=None if used_days_ago is None else now - timedelta(days=used_days_ago),
    )
    db_session.add(token)
    db_session.flush()
    # created_at has a server default, so it has to be overridden after the
    # row exists rather than passed in.
    token.created_at = now - timedelta(days=created_days_ago)
    db_session.flush()
    return token


class _Stub:
    def __init__(self, created_at, last_used_at):
        self.created_at = created_at
        self.last_used_at = last_used_at


NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _stub(*, created_days_ago, used_days_ago=None):
    return _Stub(
        NOW - timedelta(days=created_days_ago),
        None if used_days_ago is None else NOW - timedelta(days=used_days_ago),
    )


class TestIsUnused:
    def test_a_fresh_unused_token_is_not_flagged(self):
        # Obviously not used yet; flagging it would make the badge useless.
        assert _is_unused(_stub(created_days_ago=1), NOW) is False

    def test_an_old_never_used_token_is_flagged(self):
        assert _is_unused(_stub(created_days_ago=_UNUSED_GRACE_DAYS + 1), NOW) is True

    def test_the_grace_boundary_is_inclusive(self):
        assert _is_unused(_stub(created_days_ago=_UNUSED_GRACE_DAYS), NOW) is True
        assert _is_unused(_stub(created_days_ago=_UNUSED_GRACE_DAYS - 1), NOW) is False

    def test_a_token_that_has_been_used_is_never_unused(self):
        assert _is_unused(_stub(created_days_ago=500, used_days_ago=400), NOW) is False


class TestIsDormant:
    def test_a_recently_used_token_is_not_flagged(self):
        assert _is_dormant(_stub(created_days_ago=400, used_days_ago=3), NOW) is False

    def test_a_long_unused_token_is_flagged(self):
        assert _is_dormant(_stub(created_days_ago=400, used_days_ago=_DORMANT_AFTER_DAYS + 1), NOW) is True

    def test_the_dormancy_boundary_is_inclusive(self):
        assert _is_dormant(_stub(created_days_ago=400, used_days_ago=_DORMANT_AFTER_DAYS), NOW) is True
        assert _is_dormant(_stub(created_days_ago=400, used_days_ago=_DORMANT_AFTER_DAYS - 1), NOW) is False

    def test_a_never_used_token_is_not_dormant(self):
        # It belongs to is_unused instead -- the two are mutually exclusive
        # by construction, so a token can never carry both badges.
        assert _is_dormant(_stub(created_days_ago=500), NOW) is False

    def test_the_two_flags_are_mutually_exclusive(self):
        for stub in (
            _stub(created_days_ago=500),
            _stub(created_days_ago=500, used_days_ago=400),
            _stub(created_days_ago=1),
            _stub(created_days_ago=400, used_days_ago=1),
        ):
            assert not (_is_unused(stub, NOW) and _is_dormant(stub, NOW))

    def test_the_dormancy_window_is_longer_than_the_unused_grace(self):
        # An integration that runs monthly isn't abandoned; a false
        # "revoke me" prompt is worse than no prompt.
        assert _DORMANT_AFTER_DAYS > _UNUSED_GRACE_DAYS


class TestListTokensEndpoint:
    def test_requires_auth(self, client):
        assert client.get("/api/tokens").status_code == 401

    def test_flags_an_old_never_used_token(self, auth_client, db_session):
        _token(db_session, auth_client.current_user.id, name="forgotten",
               created_days_ago=_UNUSED_GRACE_DAYS + 5)
        db_session.commit()

        row = auth_client.get("/api/tokens").json()[0]
        assert row["name"] == "forgotten"
        assert row["is_unused"] is True
        assert row["is_dormant"] is False

    def test_does_not_flag_a_new_token(self, auth_client, db_session):
        _token(db_session, auth_client.current_user.id, name="brand new", created_days_ago=0)
        db_session.commit()

        row = auth_client.get("/api/tokens").json()[0]
        assert row["is_unused"] is False
        assert row["is_dormant"] is False

    def test_flags_a_dormant_token(self, auth_client, db_session):
        _token(db_session, auth_client.current_user.id, name="retired",
               created_days_ago=400, used_days_ago=_DORMANT_AFTER_DAYS + 10)
        db_session.commit()

        row = auth_client.get("/api/tokens").json()[0]
        assert row["is_unused"] is False
        assert row["is_dormant"] is True

    def test_does_not_flag_an_active_token(self, auth_client, db_session):
        _token(db_session, auth_client.current_user.id, name="in use",
               created_days_ago=400, used_days_ago=1)
        db_session.commit()

        row = auth_client.get("/api/tokens").json()[0]
        assert row["is_unused"] is False
        assert row["is_dormant"] is False

    def test_a_newly_created_token_reports_both_flags_false(self, auth_client):
        # Via the real create path, so the response model's defaults are
        # exercised rather than a hand-built row.
        body = auth_client.post("/api/tokens", json={"name": "fresh"}).json()
        assert body["is_unused"] is False
        assert body["is_dormant"] is False

    def test_does_not_list_another_users_tokens(self, auth_client, db_session, make_user):
        other = make_user(username="bob")
        _token(db_session, other.id, name="theirs", created_days_ago=400)
        db_session.commit()

        assert auth_client.get("/api/tokens").json() == []
