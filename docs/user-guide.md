# User Guide

## The feed

The main feed has several tabs (Newest, Relevant, Impact, Read Later,
plus any custom tabs you define) and can be filtered by category, by
source, to unread-only, or to uncategorized-only. Each card shows:

- A pill per source (one per outlet, for a clustered story — see
  {doc}`clustering`) and a category pill
- The LLM-generated title/summary, with an info icon showing which
  provider and model produced it (see {doc}`llm-providers`)
- 👍/👎 to mark relevant/disliked (feeds {doc}`learning-and-scoring`),
  plus bookmark (read later) and share actions

Clicking a card's title opens the original article on the source site —
Shoebill only ever shows a summary and a link out (see
{doc}`introduction`).

**Custom tabs** let you save a specific combination of filters (a
category, a source, a sort order) as a named, one-click tab — useful for
"just my work-relevant categories" or "just this one source" views you
switch to often.

## Podcast

**Podcasts** (top-level nav, next to Feed) is where generated episodes
appear, each with an inline audio player, a status badge
(queued/generating/ready/failed), and an expandable transcript. A ready or
failed episode also has a **regenerate** button (circular arrow icon) that
re-runs generation for that same episode — useful if you weren't happy
with how it turned out, or if it failed and you want to retry. This
replaces its script and audio; the episode's link stays the same, so
anything that already pointed at it (e.g. a podcast app that cached the
episode URL) keeps working once the new version is ready.

Configure shows under **Settings → Podcast**: a name, an optional show
concept/description, up to three hosts (each with a name, a free-text
character prompt describing their personality, and a voice), which
categories and feeds to draw stories from (empty = all), a time window, a
target length (up to 15 minutes), a language, a speech speed, a cover
image, and a daily generation time plus timezone. "Generate now" triggers
an episode immediately instead of waiting for the schedule.

The show concept shapes *what* the episode covers and its overall
angle (e.g. "focus on market impact, skeptical tone, skip celebrity
gossip"), on top of each host's own character prompt, which shapes how
*that host's* lines are written — tone, vocabulary, personality. Neither
changes how the voice *sounds*. Voices are rendered by a pluggable
text-to-speech engine — [Piper](https://github.com/OHF-Voice/piper1-gpl)
(self-hosted, offline) by default, or Kokoro/Chatterbox if the server
operator has set up a network TTS backend — so two hosts sharing the only
voice available for a language will sound identical even with very
different character prompts. Click the play icon next to a host's voice
picker to hear a short sample before committing to it.

Speech speed (0.75x–1.5x) adjusts how fast a voice talks, but not every
engine supports it — Chatterbox has no speed control at all, and the form
tells you when the configured engine can't honor it rather than leaving
the slider silently doing nothing. If the engine is Chatterbox, hosts also
get an **emotion intensity** control (delivery/expressiveness, not
available on Piper or Kokoro). If the server has a second TTS engine
configured alongside the default, each host can also be pinned to a
specific **voice engine** independently — e.g. one host on the default
local voice, another on a more expressive network one — via a selector
that only appears once a second engine is actually available to choose
from.

Each ready episode shows **show notes**: one entry per story actually
covered, with a clickable timestamp that jumps the player to where that
story starts and a link to the original source article. The same
timestamps are published as podcast chapter markers (the
[Podcasting 2.0 namespace](https://podcastindex.org/namespace/1.0)'s
`<podcast:chapters>`) in the RSS feed, so podcast apps that support
chapters show the same jump-to-story markers there too.

If a single line of dialogue fails to synthesize (a transient error, e.g.
a momentary blip talking to a network TTS backend), Shoebill retries it a
few times before giving up on just that one line rather than failing the
whole episode.

### Listening in a podcast app

Each show has an RSS feed icon next to it in **Settings → Podcast**. Click
it, then "Enable link" to generate a private feed URL — add that URL
directly in Apple Podcasts, Overcast, Pocket Casts, or any other podcast
app, no login required. This requires the server to have `PUBLIC_BASE_URL`
configured (see {doc}`configuration`); if it isn't, enabling shows an
error explaining that.

The link only works while the feed is enabled and only exposes that one
show's ready episodes — nothing else in your account. "Regenerate" issues
a new link and immediately invalidates the old one, useful if you shared
it somewhere you didn't mean to; apps using the old link will simply stop
getting new episodes until you update it there too. Disabling (rather than
regenerating) pauses the feed without discarding the link, so re-enabling
later restores the same URL.

## Categories

**Settings → Categories** is where you define the topics Shoebill sorts
articles into. Each category has a name, a color, optional keywords, and
an optional custom prompt fragment giving the LLM extra context on what
belongs in it. A built-in IPTC-based taxonomy of common categories is
available as a starting point, and a "Default Categories" browser lets
you pull in ones you want without hand-writing them all.

## Sources

**Settings → Sources** — add, edit, deactivate, and manually trigger a
fetch for any source. See {doc}`sources` for every source type's exact
configuration. Sources can be exported/imported as JSON, and you can copy
another user's shared source configuration directly rather than
re-entering it.

**Moving in from another reader** — the **Import OPML** button accepts the
subscription export of any other feed reader (Feedly, Inoreader,
NetNewsWire, miniflux, …). Folders in the file are walked through but not
retained, since Shoebill's categories are assigned per article by the LLM
rather than per source; a feed listed in two folders is imported once.
Feeds you're already subscribed to are skipped on the feed URL, not the
label, so re-running an import after adding a few feeds elsewhere only
adds what's new. **Export OPML** goes the other way, and covers RSS and
Atom sources only — OPML outlines carry a feed URL and a name, with
nowhere to put a subreddit's credentials, an IMAP mailbox, scraper
selectors or an arXiv query. Use the JSON export to move those between
Shoebill instances.

An active source that hasn't fetched any new articles in the past 7
days gets a **"No recent articles"** badge — a signal its feed may be
broken, empty, or misconfigured (a brand-new source, or one with a
few days of genuine quiet, won't be flagged). Hover the badge for
details, and use the fetch-now button on that source to test it
directly.

## Learning

**Settings → Learning** shows every category's learned weight, manual
override, and effective weight, plus how many items you've starred in
each — see {doc}`learning-and-scoring` for exactly how these numbers are
computed. This is also where you mute (0×) or boost (2×) a category
manually.

## Preferences

Theme (light/dark), UI language, output language (if you want summaries
translated regardless of source language), and the numeric tuning
parameters behind scoring/decay/diversity (see
{doc}`learning-and-scoring`) for anyone who wants to adjust the defaults.

**API Tokens**, also under Preferences, is where you generate a token for
external tools — notably the {doc}`mcp-server`, which lets Claude or
other MCP clients read and interact with your feed.

Each token can be limited to a subset of capabilities — reading, acting on
articles, curating sources and categories, adjusting learned weights,
podcasts, and statistics — by ticking the relevant boxes when you create
it. Leave them all ticked for an unrestricted token. This lets you hand a
read-only token to one client and a fully-privileged one to another, and
revoking either is just deleting that token. A token's permissions are
shown as badges in the list, and no token can manage tokens regardless of
its permissions. See {doc}`mcp-server` for what each one covers.

## Notifications

Push notifications (Web Push — see {doc}`configuration` for the VAPID
setup this requires) can be scoped to a relevance threshold, specific
categories, and/or a specific custom tab, so you're only notified about
the subset of your feed you actually want interrupted for.

## Analytics

**Analytics** (top-level nav, next to Podcasts) is a per-user activity
view split into tabs. Every card is collapsible — click its title bar
to expand or collapse it:

- **Activity** — items fetched/read/liked/disliked over time, an
  impact-score trend (daily average impact score plus a count of
  "high impact" stories, using the same threshold as your push
  notifications) that can be filtered down to specific sources, and a
  read-later backlog snapshot (how many saved-for-later articles are
  still unread, bucketed by age — read-later is the one thing this
  app never auto-deletes, so the 30+ day bucket shows what would
  already be gone if you hadn't saved it).
- **Categories & Sources** — volume by category and by source, source
  signal quality (what share of each source's articles you actually
  mark relevant vs. dislike, so a source that sends a lot but rarely
  earns a relevant mark stands out as worth pruning — when a story is
  covered by several sources and you mark it relevant, that one
  decision is split evenly across the sources that reported it, so
  counts here can be fractional, e.g. 0.5, rather than always whole
  numbers), which pairs of sources most often cover the same story,
  and a category coverage trend (one line per category, day by day,
  up to a year, shown as each category's share of that day's total
  articles rather than a raw count, so a category that only grows
  because your whole feed grew doesn't look the same as one actually
  gaining ground — hover a point to see the underlying raw counts)
  that can be filtered down to specific sources.
- **Trends** — **Rising keywords** and **Falling keywords** panels at
  the top surface keywords whose usage is accelerating or declining,
  so you don't have to already know what to look for: "This week"
  catches sudden spikes or drop-offs, "This month" catches a slow,
  sustained move (e.g. a topic gaining or losing one mention every
  few weeks) that a weekly view is too short to show. A **NEW** badge
  marks a rising keyword with no history before this period; a
  **QUIET** badge marks a falling keyword that's gone completely
  silent after being active. Both panels can be filtered by category
  or source too, independently of each other and of the topic chart
  below. Click the `+` next to any keyword to start tracking it as a
  proper topic below. Below that: how coverage of a keyword,
  or a loose group of OR-matched keywords ("topic"), has evolved day
  by day. Add up to six
  topics to compare on one chart, each built from your own keywords or
  imported from an existing keyword cluster (see
  {doc}`learning-and-scoring`), and optionally filter by category or
  source. A topic built from a keyword cluster shows that cluster's
  real historical coverage, not just a snapshot going forward. The
  time range goes from 7 days up to a year, or "All" for your entire
  history. "Export CSV" downloads the chart's underlying counts (one
  column per topic, one row per date). Your topics and filters are
  remembered in the browser, so they're still there next time you
  open this tab.
- **Learning** — category weight history, a relevance-score calibration
  chart (for each score the AI assigns, what share of those articles
  you actually marked relevant — a sanity check on whether the score
  is worth trusting), and the keyword cluster map (see
  {doc}`learning-and-scoring`).
- **Podcast** — categories, keywords, and sources covered in each
  generated episode of a selected show, plus a pacing chart showing
  actual episode length against the show's configured target and the
  story count per episode.

Recording can be paused at any time from the toggle at the top of the
page; pausing stops new history from being recorded without deleting
what's already there.

## Admin: Users

Admin accounts can create additional user accounts, reset passwords, and
view aggregate usage stats across all users, under **Settings → Users**.
