# Changelog

## 1.4.0

A release about closing loops. Several features were implemented everywhere
except the one place a user could reach them, and several failures the
pipeline already handled were handled silently. Both got fixed, along with
the two performance problems that showed up once the app had enough
languages and enough articles to expose them.

### Feeds and sources

- **Test a source before saving it.** Adding a source was write-and-wait:
  you entered a URL, a subreddit or an IMAP mailbox, saved, and found out
  whether any of it was right between five minutes and an hour later — or,
  for a quiet feed, only when the stale-source badge appeared a week on. A
  typo'd host, an expired app password and a wrong CSS selector all look
  identical from outside: no articles. The source form now has a **Test**
  button that runs the real fetcher once against whatever is in the form and
  reports the item count plus a five-item preview, saving nothing. Three
  outcomes, not two — a reachable feed that currently has no articles is
  correctly configured, so it gets its own amber state rather than being
  reported as a success or a failure. Editing any field clears the verdict,
  so one is never shown against a config that changed under it.
- **OPML import and export.** How people arrive from another reader and how
  they leave for one, and previously the biggest "can I actually switch to
  this?" friction: sources could only be exported as Shoebill's own JSON,
  which no other reader reads or writes. **Export/Import OPML** now sit in
  Settings → Sources. Deliberately narrower than the JSON pair, which stays
  the lossless Shoebill-to-Shoebill path: an OPML outline carries a feed URL
  and a label, so only `rss`/`atom` can round-trip — Reddit, email, scraper
  and arXiv sources are skipped rather than written out as outlines nothing
  could act on. Folders are dropped in both directions (readers use them as
  user-assigned categories; Shoebill's categories are LLM-assigned per
  article and unrelated to the source), though nested outlines are still
  walked on import to any depth. Import dedupes on the feed URL rather than
  the label, so re-running one adds only what is new.

### Seeing what the pipeline is doing

- **The LLM processing backlog is now reported.** Processing is newest-first
  so the latest stories reach the feed first, and the documented cost is
  that a backlog growing faster than throughput never drains its tail.
  Nothing in the app reported the backlog at all, so the one symptom of that
  tradeoff was invisible. Settings → LLM Service Health now carries a row
  with the per-user unprocessed count and the age of the oldest waiting
  entry. Shown as a count rather than a pass/fail verdict: a busy feed can
  legitimately sit at a few hundred waiting, so there is no threshold the
  app could honestly call unhealthy — the *age* is the part worth reading,
  and it only appears when something is actually waiting.
- **Embedding failures are now visible.** Embeddings drive the semantic
  half of clustering, and a wrong `OLLAMA_EMBEDDING_MODEL` that *is* pulled
  and answering normally succeeds on every call, returns the wrong vector
  width, gets discarded, and leaves clustering permanently keyword-only —
  with no symptom anywhere a user would look. The only trace was a log line.
  Service Health now runs a real embedding call and reports the model, the
  width it returned and the width expected, so it can name the model to
  switch back to rather than just saying "unhealthy". An unpulled model is
  told apart from an unreachable one and names `ollama pull`. Three states,
  not two: a deployment with no `OLLAMA_BASE_URL` has no embeddings and
  nothing is wrong, so that reads grey, not red.

### Acting on what you see

- **Re-run the LLM on one article.** The endpoint and its frontend wrapper
  both already existed; nothing ever called the wrapper, so "re-summarise
  this badly-summarised article" was implemented everywhere except the one
  place a user could trigger it. Now a button on each article card, which
  drops the card straight back to its processing state instead of leaving
  the stale abstract on screen, and disables itself while the item is in
  the queue so it cannot be queued twice.
- **Give up on a read-later age bucket.** The read-later backlog chart
  exists to show what the 30-day retention sweep would already have taken
  if those articles hadn't been saved — but it was read-only, so the 30d+
  bucket was a number you could look at and nothing else. Each non-empty
  bucket now has a button underneath the chart. It un-saves *and* marks
  read: un-saving alone would drop them back into the unread feed as if
  they were new, marking read alone would leave them on the saved list
  forever. Deliberately not a delete — it hands those rows back to normal
  retention, which is exactly what the chart was illustrating.
- **Forget a keyword from the rising/falling panels.** Those panels could
  already promote a keyword into Trends but not do the opposite — and the
  falling/dormant panel is exactly where you notice a keyword that was
  learned by accident and is still steering the Relevant ranking. The
  catch was that most momentum keywords carry no learned weight at all, and
  the browser cannot tell which do, since weights are keyed on a lemmatized
  form with no JS equivalent. The server now resolves that, so rows that
  carry a weight show it and get a forget button, and rows that don't show
  neither — the action is never inert.
- **Downvoting a multi-source story now sticks.** Clusters had no dislike
  column, so the icon filled in on click and silently reverted on the next
  refetch — on exactly the stories most worth acting on. The same gap meant
  Analyse → Source signal quality had nowhere to attribute a clustered
  story's dislike and dropped it. Cluster dislikes now split 1/N across the
  cluster's distinct member sources, the same credit split that relevant and
  read already used, so one dislike on a five-source cluster sums to exactly
  1.0 instead of counting five times.
- **Podcast episodes record the length they were aiming at.** The episode
  length chart compared every historical episode against the show's
  *current* target, so editing a target silently rewrote the past:
  episodes that hit the old one exactly started looking like misses. Each
  episode now stores the target that applied when it was generated. Episodes
  predating this are not backfilled — inventing a target for them would
  recreate the same false history.

### Performance

- **Ollama stops reloading its model between articles.** Context size was
  computed per request, so it came out unique for essentially every article
  (`4773`, `4782`, `4785`…). Ollama keeps one loaded copy of a model per
  context size, so the serialized processing queue evicted and reloaded the
  model on nearly every item — seconds of pure overhead apiece, with the
  model never staying warm. Sizes are now rounded up to 2048-token buckets,
  so a whole feed uses two or three. Rounding *up* is what keeps this safe:
  the window never ends up below what the estimate asked for.
- **Keyword matching in Trends is indexed.** It matched case-insensitively
  by exploding the keyword array per row, which is correct but unindexable,
  so every call scanned every article. Now an indexed expression with GIN
  indexes on both articles and clusters (migration 0060).
- **The frontend bundle is half the size.** All 21 languages were compiled
  into the main chunk; each is now its own lazily-fetched chunk. **2,312 kB
  → 1,311 kB raw, 716 kB → 381 kB gzipped.** A non-English reader fetches
  one ~17 kB chunk for their language, an English one fetches nothing extra,
  and all of them are still precached, so the set of languages available
  offline is unchanged.

### Languages

- **Dates and times now follow the UI language.** They were English in all
  21 languages — article age, last fetch, token last-used, the processing
  backlog's age and every chart axis — because date-fns was never given a
  locale and quietly defaults to en-US. Chart axis dates additionally moved
  to the browser's own formatter, since loading a locale does not fix a
  hand-written pattern: `"MMM d"` fixes the field *order*, so German came
  out "Dez. 5" and Japanese "12月 5".
- **German wording fixes**, and four new count strings that hedged as
  "article(s)" now have real singular and plural forms in every language —
  German had been rendering "1 Einträge".

### MCP

- **`mark_all_read` takes a category.** The endpoint always accepted one;
  the tool took no arguments and never sent it, so "mark everything in
  Technology read" was unreachable and clearing the entire feed was the only
  option. It now also reports how many items it actually touched instead of
  asserting that all of them were marked.

### Upgrading

- Migrations 0058, 0059 and 0060 apply automatically on backend start.
- **0060 builds two indexes with `CREATE INDEX CONCURRENTLY`.** They do not
  lock the tables, but on a large article history the migration can take a
  while to return. Nothing is blocked while it runs.
- No configuration changes. `i18next-browser-languagedetector` was dropped
  from the frontend's dependencies; language detection is unchanged in
  behaviour and now also walks your full browser preference list rather than
  only the first entry.

## 1.3.1

A base image update, no application changes.

- **The frontend container moves to nginx's stable branch.** Pinning a
  minor line (`nginx:1.27-alpine`) had left the only network-facing
  container in the stack on Alpine 3.21, while the rest of the images had
  moved on — the backend to Debian 13, the Node build stage to Alpine 3.23.
  `nginx:stable-alpine` is on Alpine 3.24 and tracks the current Alpine
  from here on, so this shouldn't need revisiting every few months.

Nothing else was out of date: no tag in the repo is digest-pinned, so every
build already picks up OS patches within its line, and only this line had
drifted. Python 3.12 and Node 22 both remain supported.

### Upgrading

Nothing to do beyond pulling the new images. No migrations, no config
changes.

## 1.3.0

Largely an MCP release: the server that exposes your feed to Claude went
from 14 tools to 33, gained per-token permissions, and picked up its first
test suite. Alongside that, several Ollama failure modes that reported
success are now caught, and article processing switched to newest-first.

### MCP server

- **19 new tools** (14 → 33), covering the learning profile, source and
  category curation, podcasts, and keyword trends. An assistant can now
  answer "why is this at the top of my feed?", correct a preference that
  was learned by accident, add a feed and a category for it, generate a
  podcast episode, or report what's rising this month.
- **Actions work on multi-source stories.** Clustered stories were
  rendered identically to single articles, so liking or bookmarking one
  aimed at the wrong API route and silently did nothing — on exactly the
  stories most worth acting on. Cluster IDs are now shown as
  `cluster:<uuid>`; pass them back verbatim. Their summaries and member
  outlets display too, neither of which appeared before.
- **Per-token permissions.** A token can be limited to any subset of
  `read`, `act`, `curate`, `learning`, `podcasts` and `stats`, chosen with
  checkboxes in Settings → Preferences → API Tokens. Hand a read-only
  token to one client and a full one to another; revoking either is just
  deleting that token.
- **Requires `mcp>=2`** — see Upgrading.
- First test suite (38 tests) and CI workflow; previously neither existed.

### Reliability

- **Ollama health checks no longer pass when the model is missing.** A
  reachable daemon that never pulled `OLLAMA_MODEL` reported healthy while
  every real call returned 404. Piper likewise only checked that its voice
  directory was writable, which says nothing about whether it can
  synthesize.
- **Fixed silent empty responses from some Ollama models.** Certain
  thinking models (confirmed with `qwen3:4b`) return the answer in the
  response's `thinking` field and leave `response` empty. Nothing errored,
  so every article was handed an empty string to parse.
- **`ollama-init` pulls the model you configured**, not a hardcoded one, so
  changing `OLLAMA_MODEL` no longer brings the stack up with the model
  absent. It also pulls the embedding model, which nothing pulled before.
- **The embedding model stays resident between batches** instead of
  expiring after five minutes and reloading on the next run.
- Celery services have healthchecks, so a hung worker restarts itself.

### Feed and processing

- **Newest articles are processed first.** The 15-minute sweep previously
  selected with no ordering at all, so under a backlog which articles got
  processed was effectively arbitrary. Note the tradeoff: if articles
  arrive faster than they can be processed for long enough, the oldest stop
  being picked up. A persistently growing unprocessed count is the signal.
- **arXiv papers keep their own subject categories.** arXiv's curated tags
  (`cs.LG`, `quant-ph`) are translated to readable labels and merged with
  the LLM's keywords — steadier clustering signal than inferred wording
  alone.

### Interface

- Settings → LLM shows **how many requests each model handled** in the last
  hour and day, lists the podcast TTS engine as a configured provider, and
  opens with its panels expanded and the health check already run.
- The keyword cluster map no longer shifts the page as you hover between
  clusters.

### Upgrading

- **Two migrations** (`0056`, `0057`) apply automatically when the backend
  starts. No manual step.
- **If you run the MCP server, reinstall its dependencies.** It now needs
  `mcp>=2`, which replaced the API the server was built on. Use
  `uv run --with 'mcp>=2' --with httpx server.py`, or
  `pip install -r mcp_server/requirements.txt`.
- **Existing API tokens keep working unchanged**, with no restrictions.
  Permissions are opt-in per token, and only apply to tokens — your own
  browser session is never limited.
- Processing order changed, as described above.
