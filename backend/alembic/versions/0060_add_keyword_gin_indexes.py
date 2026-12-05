"""GIN indexes for case-insensitive keyword matching

/stats/keyword-trend and /stats/keyword-momentum match a topic's keywords
against extracted_keywords, a text[] column stored in whatever case the LLM
produced. That ruled out the array overlap operator `&&` (which needs both
sides in the same case) so the predicate was an EXISTS over unnest() with
lower() applied per element -- correct, but a sequential scan on every call,
since a plain GIN index only accelerates `&&`.

The fix is an expression index, which needs a function to index: an index
expression cannot contain a set-returning call like unnest() or a subquery,
so lower_text_array() wraps that and the GIN index is built on its result.
It must be IMMUTABLE to be indexable, which is sound here because lower(text)
is itself IMMUTABLE. COALESCE keeps it total -- array_agg over zero rows
returns NULL, and a function that never returns NULL is easier to reason
about at the call site than one that does.

Only extracted_keywords is indexed, on both tables -- that is what the
overlap predicate is actually called with. source_keywords is read at
processing time via merge_keywords(), never matched with this predicate, so
indexing it would be dead weight.

Indexes are built CONCURRENTLY: this migration exists for deployments whose
article volume has actually grown, which is exactly where a blocking index
build would mean minutes of locked writes at container start.

Revision ID: 0060_add_keyword_gin_indexes
Revises: 0059_add_episode_target_minutes
Create Date: 2026-12-05
"""
from alembic import op

revision = "0060_add_keyword_gin_indexes"
down_revision = "0059_add_episode_target_minutes"
branch_labels = None
depends_on = None


# Named so the query layer can reference it in one place; see
# api/stats.py::_keyword_overlap_exists.
_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION lower_text_array(text[])
RETURNS text[]
AS $$
    SELECT COALESCE(array_agg(lower(elem)), '{}'::text[])
    FROM unnest($1) AS elem
$$
LANGUAGE sql
IMMUTABLE
RETURNS NULL ON NULL INPUT
PARALLEL SAFE;
"""


def upgrade() -> None:
    op.execute(_FUNCTION_SQL)
    # CONCURRENTLY cannot run inside a transaction block.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "idx_news_items_keywords_lower ON news_items "
            "USING GIN (lower_text_array(extracted_keywords))"
        )
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "idx_news_clusters_keywords_lower ON news_clusters "
            "USING GIN (lower_text_array(extracted_keywords))"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_news_clusters_keywords_lower")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_news_items_keywords_lower")
    # Dropped after the indexes that depend on it.
    op.execute("DROP FUNCTION IF EXISTS lower_text_array(text[])")
