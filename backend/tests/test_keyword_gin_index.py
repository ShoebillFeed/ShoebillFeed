"""Migration 0060's lower_text_array() + GIN indexes.

/stats/keyword-trend matched extracted_keywords with an EXISTS over unnest()
and a per-element lower(), which is unindexable -- a plain GIN index only
accelerates `&&`, and `&&` needs both sides in the same case while
extracted_keywords holds whatever case the LLM produced. Pushing the
lowercasing into an IMMUTABLE function made the expression indexable.

The point of these tests is that the two halves can't drift apart: the
predicate in api/stats.py has to stay spelled exactly like the expression the
index was built on, or Postgres quietly reverts to a sequential scan with no
behavioural symptom at all.
"""

import pytest
from sqlalchemy import text


class TestLowerTextArrayFunction:
    def test_lowercases_every_element(self, db_session):
        got = db_session.execute(
            text("SELECT lower_text_array(ARRAY['Interest Rates', 'ECB', 'cPi'])")
        ).scalar()
        assert got == ["interest rates", "ecb", "cpi"]

    def test_preserves_order(self, db_session):
        got = db_session.execute(
            text("SELECT lower_text_array(ARRAY['Zebra', 'Apple', 'Mango'])")
        ).scalar()
        assert got == ["zebra", "apple", "mango"]

    def test_an_empty_array_stays_an_empty_array(self, db_session):
        # array_agg over zero rows returns NULL; COALESCE keeps the function
        # total so callers never have to reason about a NULL result.
        got = db_session.execute(text("SELECT lower_text_array(ARRAY[]::text[])")).scalar()
        assert got == []

    def test_null_in_null_out(self, db_session):
        got = db_session.execute(text("SELECT lower_text_array(NULL::text[])")).scalar()
        assert got is None

    def test_is_immutable_so_it_can_be_indexed(self, db_session):
        # Not a style assertion: Postgres refuses to build an index on a
        # non-IMMUTABLE expression, so losing this breaks the migration.
        volatility = db_session.execute(
            text("SELECT provolatile FROM pg_proc WHERE proname = 'lower_text_array'")
        ).scalar()
        assert volatility == "i"

    def test_handles_non_ascii(self, db_session):
        got = db_session.execute(
            text("SELECT lower_text_array(ARRAY['ÜBERWACHUNG', 'Привет'])")
        ).scalar()
        assert got == ["überwachung", "привет"]


class TestIndexesExist:
    @pytest.mark.parametrize(
        "index_name,table",
        [
            ("idx_news_items_keywords_lower", "news_items"),
            ("idx_news_clusters_keywords_lower", "news_clusters"),
        ],
    )
    def test_the_gin_index_was_created(self, db_session, index_name, table):
        row = db_session.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = :n"),
            {"n": index_name},
        ).scalar()
        assert row is not None, f"{index_name} missing"
        assert table in row
        assert "gin" in row.lower()
        assert "lower_text_array" in row

    def test_source_keywords_is_deliberately_not_indexed(self, db_session):
        # It is never matched with this predicate -- merge_keywords() reads it
        # at processing time. An index on it would be dead weight.
        found = db_session.execute(
            text(
                "SELECT count(*) FROM pg_indexes "
                "WHERE indexdef LIKE '%lower_text_array(source_keywords)%'"
            )
        ).scalar()
        assert found == 0


class TestThePredicateCanUseTheIndex:
    """The regression this file exists for. The predicate is only indexable
    while it is spelled identically to the indexed expression -- wrapping the
    function call in a cast, or reverting to unnest(), makes Postgres fall
    back to a sequential scan while still returning correct results, so no
    other test in the suite would notice."""

    def _plan(self, db_session, sql, params=None):
        # Row counts here are tiny, so the planner would pick a seq scan
        # regardless of what indexes exist. Disabling it asks the narrower
        # question this test actually cares about: *can* the index serve this
        # query at all?
        db_session.execute(text("SET LOCAL enable_seqscan = off"))
        rows = db_session.execute(text("EXPLAIN " + sql), params or {}).all()
        return "\n".join(r[0] for r in rows)

    def test_the_items_index_is_used_by_the_overlap_predicate(self, db_session):
        plan = self._plan(
            db_session,
            "SELECT id FROM news_items "
            "WHERE lower_text_array(extracted_keywords) && ARRAY['inflation']::text[]",
        )
        assert "idx_news_items_keywords_lower" in plan, plan

    def test_the_clusters_index_is_used_by_the_overlap_predicate(self, db_session):
        plan = self._plan(
            db_session,
            "SELECT id FROM news_clusters "
            "WHERE lower_text_array(extracted_keywords) && ARRAY['inflation']::text[]",
        )
        assert "idx_news_clusters_keywords_lower" in plan, plan

    def test_the_orm_predicate_compiles_to_the_indexed_expression(self, db_session):
        # Compiles the actual helper api/stats.py uses, rather than hand-written
        # SQL, so a change to it that breaks index matching fails here.
        from sqlalchemy.dialects import postgresql

        from app.api.stats import _keyword_overlap
        from app.models import NewsItem

        compiled = str(
            _keyword_overlap(NewsItem.extracted_keywords, ["inflation"]).compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert "lower_text_array(news_items.extracted_keywords) &&" in compiled
        # No cast or wrapper on the left-hand side: that is what would stop
        # the index from matching.
        assert "CAST(lower_text_array" not in compiled

    def test_the_orm_predicate_actually_hits_the_index(self, db_session):
        from sqlalchemy.dialects import postgresql

        from app.api.stats import _keyword_overlap
        from app.models import NewsItem

        sql = str(
            _keyword_overlap(NewsItem.extracted_keywords, ["inflation"]).compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        plan = self._plan(db_session, f"SELECT id FROM news_items WHERE {sql}")
        assert "idx_news_items_keywords_lower" in plan, plan
