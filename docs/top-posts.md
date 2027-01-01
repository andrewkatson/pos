# Top posts scoreboard

The Feed tab has a third segment, **Top**, beside For You and Keep Up With
(issue #558). It is a scoreboard of the most-liked **public** posts across the
whole app over a period the viewer picks: **Today**, **This week** (the
default), **This month** or **This year**. Each row is numbered by its rank and
carries the same author line, caption and action bar as the other feeds.

A **Posts / Profiles** toggle at the top of the segment switches to a second
board, [Top profiles](#top-profiles) (issue #588). Posts is the default.

## Endpoint

`GET /feed/top/<batch>/?period=day|week|month|year` returns the ranking in the
usual `POST_BATCH_SIZE` batches with the same per-post payload as the other
listing endpoints (see [Navigation and post actions](navigation-and-post-actions.md)).
An absent or empty `period` means `week`; anything else outside the four values
is a 400.

- **Window.** Periods are rolling lookbacks from now — 1, 7, 30 and 365 days
  (`TOP_POST_PERIOD_DAYS`). `PostLike` has no timestamp, so "top this week"
  means posts *created* in the last 7 days, ranked by their total likes.
- **Ranking.** Like count descending, then newest first, then the post id, so
  the order is deterministic for a given state of the data. Likes are counted
  `distinct`, since `visible_posts` joins the author's follow edges and would
  otherwise count each like once per edge.
- **Paging is live, not a snapshot.** Batches are LIMIT/OFFSET over the current
  ranking, so a post whose likes change between two page requests can move
  across a page boundary and be repeated or skipped by the next page. Clients
  number rows by list position, so ranks are approximate past the first page
  while the board is moving. Clients drop a repeated post when appending a page,
  so the list never holds the same post twice, and keep fetching past a page
  made up only of repeats so pagination doesn't stall on it. Serving pages from a stable snapshot comes with
  pre-computation (issue #559).
- **Switching period.** All three clients discard a response that arrives for
  a period the viewer has since switched away from, always reload page 0 for
  the newly selected period even if a load was still in flight, and clear the
  old list as soon as the period changes — so a previous board is never shown
  under the new period, or left behind if the new load fails. On iOS and
  Android that also means the new page's rows are freshly created, so the last
  row's appear hook can still request the next page.
- **Switching feed.** The website shows one list for all three feeds, so it
  applies the same discard-and-clear handling when switching between For You,
  Keep Up With and Top (and the Keep Up With group). iOS and Android keep a separate
  view model per feed, so switching feed leaves each feed's own list and any
  in-flight request in place; nothing from one feed can land in another.
- **Depth.** The board stops at `TOP_POSTS_LIMIT` (100). Batches past it are
  empty: it is a "top N", not a second endless feed.

## Eligibility

- Only `audience = public` posts compete — a scoreboard is a public ranking, so
  a restricted post stays off it even for viewers its audience admits.
- Posts by private accounts (issue #96) never compete either, even for the
  approved followers who can otherwise see them, for the same reason.
- So a post can be in For You, Keep Up With and its author's profile but not
  here. All three clients say so with a note under the period picker, "Public
  posts from public accounts" (issue #696).
- Only classifier-approved posts compete, the viewer's own included: an author
  never sees their own pending or rejected post ranked.
- Everything else is the standard listing rule — `visible_posts` plus the block
  filters in both directions. Hidden content and shadow-banned authors stay off
  the board for everyone else, and because of age segregation each age band
  effectively gets its own board (see [Age and identity](age-and-identity.md)).

## Computation

The ranking is computed on the fly per request. Pre-computing each period's
board on a schedule is tracked in issue #559.

## Top profiles

The Profiles board (issue #588) ranks the public accounts with the most
followers. Each row shows the rank, avatar, username, verified badge and the
follower total, and opens that profile (your own row opens the Profile tab).

- **Endpoint.** `GET /feed/top/profiles/<batch>/` returns rows of `username`,
  `identity_is_verified`, the author avatar fields and `follower_count`, in
  batches of `TOP_PROFILES_BATCH_SIZE` (20), stopping at `TOP_PROFILES_LIMIT`
  (100) like Top posts.
- **All-time.** It ranks each account's current follower total, so there is no
  period picker. "Followers gained this week" would be a different metric;
  `UserFollow.created` would make it possible if that's wanted later.
- **Counting.** `follower_count` is counted the way the profile page counts it
  (`searchable_users` over the account's followers, issue #398): shadow-banned
  followers and followers outside the viewer's age band don't count, so a row's
  number matches the profile it opens.
- **Eligibility.** Private accounts never compete (they show non-followers no
  counts at all), nor do shadow-banned or cross-age-band accounts
  (`searchable_users`, so each age band gets its own board) or accounts blocked
  in either direction. The viewer's own account competes like any other.
  Accounts with no visible followers are left off. All three clients show the
  note "Public accounts only" above the list (issue #696).
- **Ranking and paging.** Follower count descending, then username, then the
  primary key. Paging is live LIMIT/OFFSET with the same repeat-dropping on the
  clients as Top posts. Computed on the fly per request, like Top posts.
- **Clients.** The website keeps the board in its own component, so switching
  boards drops the other board's list. iOS and Android keep a view model per
  board and remember the selected board while you visit the other feeds.
