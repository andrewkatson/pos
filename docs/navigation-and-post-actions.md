# Navigation and post actions

Every client (website, iOS, Android) shows the same four-item bottom bar:
**Profile**, **Feed**, **Post**, and **Settings**.

The Profile tab is the signed-in user's own profile — their Posts / Followers /
Following counts above their post grid — so it is always one tap away. It also
hosts the user-search bar; while a search is active the results list replaces
the profile body. Follow and Block are hidden on your own profile, since
neither applies to yourself.

Post grids (profiles, Saved Posts and tag pages) page in batches of ten. On the
website one batch leaves a partial last row of the three-column grid and, at
common window sizes, empty screen below it, so the grid keeps fetching batches
on its own until it ends on a full row and runs past the bottom of the window —
re-checking when the window grows or is zoomed out — or a batch comes back
empty (issue #538). Past that, **Load more** fetches the next batch, and the
same filling then tops the grid up to a full row — so one press can bring in
up to three batches (e.g. 30 → 40 → 50 → 60 posts).

**You, not your username** (issue #682). On every client, text about the
viewer or their own content speaks to them — "You haven't posted anything
yet.", "Replying to your comment", and the screen-reader label "Options for
your post" — and uses the username only for someone else ("bob hasn't posted
anything yet."). Bylines and profile titles are names, not sentences, so they
show the username for everyone, you included.

**Finishing a feed or profile** (issue #528). Once a list has run out — a
page comes back empty — a **"You finished!"** banner closes it, on every
client, after the last post of each Feed segment (For You, Keep Up With, Top)
and of any profile grid, your own or someone else's. Its line says what was
finished: "You've seen every post in your feed. Check back soon for more good
vibes!", "You've seen every post from the people you follow.", "That's the
whole Top board for this week." (today / this week / this month / this year),
"That's every post you've shared." or "You've seen all of bob's posts." A page
that fails to load stops paging but is not a finish, so it never shows the
banner, and neither does an empty list, which keeps its own empty state.

The first time the banner scrolls on screen, confetti falls across the whole
screen for about four seconds. It only plays when the viewer had to scroll to
reach the banner — a profile with a handful of posts that fits on one screen
shows the banner without confetti, so opening it doesn't celebrate every time
— and never under the platform's reduced-motion setting (prefers-reduced-motion
on the web, Reduce Motion on iOS, Remove animations on Android). It plays once
per finish: scrolling away and back doesn't replay it, but a refresh, a new
feed segment, group or period, or reopening the profile starts the list over,
and finishing it again celebrates again. The confetti is decorative only — it
takes no taps and is hidden from screen readers; the web banner is a
`role="status"` region so its text is announced when it appears.

**User search** (`GET /users/search/<fragment>/?batch=N`) matches usernames by
case-insensitive prefix and returns them in deterministic batches of ten,
ordered by username; `batch` defaults to 0, and a batch shorter than ten means
there are no more. The search bar fires for queries of three or more characters
(debounced) and shows the first batch inline. On the website and Android, if
that batch is full the client also fetches batch 1 to decide whether to offer a **View all
results** button; that button opens a dialog listing everything fetched so far
with a **Load more** control that pages one further batch per press — never a
loop over every batch, since the endpoint is rate-limited to 30 requests per
minute per user. Retyping discards any in-flight page for the old query. The
dialog is a proper modal: focus moves into it on open, Tab cycles within it,
Escape closes it, and focus returns to the button that opened it. On Android
the first batch appears as soon as it arrives (the batch-1 check never holds it
back), and an edit that only adds or removes surrounding whitespace keeps the
in-flight search. iOS currently shows the first batch only. Results run through
`searchable_users` and the block filters described under [Blocking](audience-and-relationships.md#blocking).

Your **Followers** and **Following** counts are tappable on your own profile
only: each opens a list of those users, and tapping a name opens that user's
profile. These lists are private — you can only see your own. The endpoints
(`GET /users/followers/`, `GET /users/following/`) take no username and always
return the signed-in user's own lists, so another user's followers/following
can't be requested. On anyone else's profile the counts are shown but are not
tappable.

Tapping another user's name anywhere (a post author, a search result, a comment
author) opens that same profile view for them, with Follow and Block shown.
Tapping **your own** name goes to the Profile tab instead of pushing a separate
copy of the profile screen, so you always land on the same profile, with the
bottom bar and search still in place.

Each user may set a **profile photo**, shown next to their name everywhere it
appears — post authors in the feed and on post details, comment authors, search
results, the follower/following and blocked-user lists, and as a large avatar in
the profile header. A user sets or replaces their own photo from their Profile
tab (see [Profile photos](profiles.md#profile-photos)); a user with no photo falls back to a neutral
placeholder.

Posts can be acted on directly from any list — the Profile grid, another user's
profile grid, and the Feed — without opening the post first:

- **Like / unlike**, with the current like count. Hidden on your own posts,
  which the backend refuses to let you like. The count stays either way, but
  without the heart to explain it the bare number is ambiguous, so on your own
  posts it reads "n likes" — the label the post detail already uses (issue
  #476).
- **Save / unsave** (issue #193), a personal bookmark. Unlike a like it is
  offered on every post, including your own, since the saved list is a private
  collection rather than a public signal. Saved posts are collected on the
  **Saved Posts** screen, reachable from the Settings tab.
- **Report**, with a reason. A flag marks posts you have an active report on.
  Reporting opens a moderation review of the content; it never hides anything by
  itself, however many people report the same post (see
  [Reporting and user moderation](reporting.md)).
- **Retract report**, which shows the reason you originally gave.
- **Delete**, offered only on your own posts. On comments, Delete is offered on
  your own comments and on anyone's comment on your own post (see
  [Deleting comments on your post](#deleting-comments-on-your-post-issue-603)).
- **Edit caption**, offered only on your own posts (see
  [Editing captions and comments](#editing-captions-and-comments-issue-462)).
- **Replace with uncompressed photo**, on the post-detail screen only, for your own
  live post with a compressed photo (see
  [Replacing a compressed photo with the original](images.md#replacing-a-compressed-photo-with-the-original)).
- **Change audience**, offered only on your own posts and comments (see
  [Changing the audience later](audience-and-relationships.md#changing-the-audience-later-issue-650)).
- **Share**, offered on every post (see [Sharing](sharing.md)).

Save, Report, Retract report, Edit, Change audience, Delete and Share live behind a **three-dots (⋯)
options menu** on the post's action row, and the post-detail screen offers the
same menu for the post and for each comment. The menu opens **anchored to the
three dots that were tapped** — a popover next to the button, not a dialog in
the middle or at the top of the screen (issue #477) — so on a long list it is
obvious which item the options belong to. On mobile a long-press on the post
image or a comment opens that same menu, still positioned at that item's three
dots. Confirmations the menu leads to (report reason, retract, delete) remain
modal dialogs.

Each feed row additionally shows the author, the caption under the photo, how
long ago the post was made, and a comment count that opens the post when tapped.
The square profile tiles omit these — there is no room for them. A text-only
post already renders its caption as the tile in place of a photo, so the caption
is not repeated beneath it.

The post listing endpoints (`get_posts_in_feed`, `get_posts_for_followed_users`,
`get_top_posts`, `get_posts_for_user`) therefore return `post_likes`, `is_liked`, `is_saved`,
`is_reported`, `report_reason`, `comment_count`, `creation_time` and `audience`
per post,
matching what the post-details endpoint returns. The state is gathered in grouped queries per
batch rather than per post, so a larger batch does not add queries. The comment
count respects the same visibility rule as the thread listing, so a row never
advertises comments the viewer would not be shown.

Deleting a post from a list removes just that row; the list is not reloaded,
which would otherwise reshuffle the weighted feed ordering under the user.

## Who liked this (issue #478)

Tapping the **like count** on one of your **own** posts or comments opens a
scrollable dialog listing everyone who liked it, newest like first, each row a
tap-through to that user's profile. On anyone else's post or comment the count is
shown but is not tappable: who liked a piece of content is its author's
information, and a third party only ever sees the number.

The endpoints are `GET /posts/<post_identifier>/likes/<batch>/` and
`GET /posts/<post_identifier>/threads/<thread_identifier>/comments/<comment_identifier>/likes/<batch>/`.
Both scope the lookup to the caller's own posts/comments, so asking about
somebody else's is answered exactly like asking about one that does not exist —
there is no oracle for whose content an identifier names. Owning the post is not
owning the comment: only a comment's own author may list its likers.

Likers arrive a batch at a time (`LIKE_BATCH_SIZE`) rather than all at once, so a
post with thousands of likes costs one screenful of rows to open; the clients
append the next batch on demand. Ordering is by the like row's auto-increment id
descending — `PostLike`/`CommentLike` carry no timestamp, but the id is monotonic
with insertion order and unique per (user, target), so batches can't drop or
repeat a row.

The list runs through `searchable_users` and the block filters for the same
reasons the follower/following lists do: a cross-age-band account must not be
revealed at all, a shadow-banned one stays hidden from everyone but itself, and a
blocked account (either direction) stays out of the blocker's listings. So the
list can be shorter than the like count shown on the post — the count is the raw
total, and a hidden liker's like still counts toward it, exactly as their content
still exists while being invisible.

## Saved posts

The **Saved Posts** screen (`get_saved_posts`) lists the posts you have saved,
most recently saved first. It runs through the same visibility filter as every
other listing, so a post that is hidden or whose author is shadow-banned after
you saved it silently drops off rather than rendering as an empty tile.
Unsaving a post from that screen removes its tile.

## Disabling / locking comments (issue #492)

A post's author can turn off commenting on it — either from the moment the
post is created, or afterward once it already has comments. Either way it is
the same field, `Post.comments_disabled` (default `False`, so every
pre-existing post keeps accepting comments), and either way it only blocks
**new** top-level comments and replies; comments already on the post stay
exactly as visible as they were.

- **At creation**: `POST /posts/create/` accepts an optional `comments_disabled`
  boolean; omitting it (or sending `false`) preserves the old behavior.
- **Afterward**: `POST /posts/<post_identifier>/comments/lock/` and
  `POST /posts/<post_identifier>/comments/unlock/` toggle it on an existing
  post. Both are owner-only — the same "look it up via `request.user.post_set`"
  pattern `delete_post` uses, so locking someone else's post answers exactly
  like the post does not exist.

`comment_on_post` and `reply_to_comment_thread` both check the flag (on the
post directly, or via the parent post of the thread being replied to) right
after resolving and visibility-checking the target, and reject with a 403
before the request ever reaches the AI classifier if commenting is off. The
field rides along in every post payload (feed, followed feed, profile grid,
post details, and the public share view) as `comments_disabled`, so a client
can hide its comment composer and "Reply" controls and show a plain "Comments
are turned off for this post" notice instead. Every client also offers a
"Turn on/off commenting" action in the post's own three-dots menu, right next
to Delete, alongside a toggle in the post-creation form.

## Deleting comments on your post (issue #603)

A post's author can delete other people's comments and replies on their post,
so they can moderate their own comment section. The comment's own author can
still delete it too. On the post-detail screen, someone else's comment on your
post shows both **Report** (or **Retract Report**) and **Delete** in its menu,
going through the same "can't be undone" confirmation as deleting your own.
Owning the post does not make the comment yours to edit: Edit stays
author-only.

It is the same endpoint,
`POST /posts/<post_identifier>/threads/<thread_identifier>/comments/<comment_identifier>/delete/`,
which now admits the post's author as well as the comment's. The post author
may delete only a comment they are actually shown on the post, using the same
`visible_comments` rule as the thread listing. A hidden comment (which may be
under appeal), a comment from a shadow-banned account, or one whose audience
excludes the post author is refused with the same `400 Not authorized to delete
comment` a stranger gets, so the endpoint reveals nothing the listing hides.
Deleting a comment removes just that comment. Its replies stay, as when an
author deletes their own comment. Locking comments
([issue #492](#disabling--locking-comments-issue-492)) does not stop the post's
author from deleting them.

## Editing captions and comments (issue #462)

The author of a post can edit its caption, and the author of a comment or reply
can edit it, from **Edit** in that item's three-dots menu — the post's menu in
any list and on the post-detail screen, and each comment's menu on the
post-detail screen. Edit opens the same composer dialog used to write a comment,
prefilled with the current text:

- a **comment** edit keeps the bold / italic / size toolbar, opening with the
  comment's existing formatting, and hides the audience picker — an edit never
  changes who the comment was shared with (**Change audience** does that);
- a **caption** edit hides both, since a caption is styled as a whole (its font
  and background are not editable here), and is held to the caption length
  limit rather than the comment one.

The endpoints are `POST /posts/<post_identifier>/edit/` (`caption`) and
`POST /posts/<post_identifier>/threads/<thread_identifier>/comments/<comment_identifier>/edit/`
(`comment_text`, optional `body_formatting` — omitted means plain, since spans
index into the text and are always resent with it). Both are author-only: a
post is looked up through the caller's own posts, and someone else's comment is
answered exactly like a missing one.

**An edit is judged before it replaces anything.** New text is new content, so
it goes through the same checks as posting it would — a caption through the
local pre-filter and then the text cascade, a comment through the text cascade
(see [Post classification](post-classification.md)). Both run inline: a caption
edit is text-only and the image is unchanged, so its worst case is a comment's,
not the async image review a new post needs. Any rejection — final or
appealable — refuses the edit with a `400` and **leaves the approved original
in place**; nothing is created hidden, so there is nothing to appeal, and the
author can simply try other wording. A provider failure is a `503` with the
original likewise untouched. The post or comment therefore never drops out of
view while an edit is judged, and clients change nothing on screen until the
save succeeds. A change to a comment's formatting alone skips the classifier
(formatting is presentation over the same characters), and saving unchanged
text is a no-op rather than an edit. An accepted comment edit starts the
comment's [model chain](post-classification.md) afresh, since the text is all
there is to it; a caption edit folds its judge into the post's existing chain,
which also covers the unchanged image. A caption edit also re-harvests the
post's [hashtags](hashtags.md) and re-runs its
[interest categorization](interest-tags.md), dropping the old caption's buckets
first so a caption that no longer matches anything doesn't keep them (if the
re-run fails, the uncategorized post is picked up by the `categorize_posts`
backfill).

Only live content can be edited (`409` otherwise): not a post that is pending,
rejected or hidden, not a hidden comment, and not a post or comment whose
[report review](reporting.md) is still open (pending or escalated) — the
reviewer has to judge what was reported, not whatever replaced it. Once a
moderator has **decided** a review (hidden or dismissed), the text can no longer
be changed either: a decision is final for the text it was made about — a
dismissal makes the content immune to further reports — and new wording must not
inherit that. A comment's formatting-only change keeps the reviewed text and is
still allowed, and the review row is left untouched for the audit trail. These
checks, and whether a commenter can still see the post, are repeated under a row
lock after classification, so content hidden, reported or decided while its edit
was being judged is not overwritten. That lock is the content row, and every
review transition — opening on a first report, escalating, de-escalating on a
retraction, and the automated re-review's verdict — takes the same content row
lock before touching the review row, so an edit's final check-and-write and a
review change serialize rather than interleave. A report is saved in that same
locked transaction as the review it opens or advances, so no edit can land
between a report and its review. Likewise a caption's interest
categorization only writes its buckets if the caption it read is still the
post's caption, so a run overtaken by an edit discards its stale result. A comment on
a post whose author has [turned commenting off](#disabling--locking-comments-issue-492)
is frozen as it stands (`403`), and clients hide Edit there; a comment on a post
its author can no longer see is answered like a missing one.

Edited content is marked: posts and comments carry `edited_time` (null until the
first accepted edit) in the post-details, public share, post-listing and
comment-listing payloads, and clients show **"edited"** next to the post's time on the detail
screen and next to an edited comment's time, so a caption changed after people
liked or commented on it never passes for the original. `edited_time` is
distinct from `updated_time`, which every save bumps.

A list or post-detail screen that shows a caption or comment saved from its own
menu keeps showing it until reloaded content carries an `edited_time` at least
as new — so a refresh after an edit made on another device shows that edit, not
the stale local one, while a refresh fetched before the save that lands after it
does not undo the edit.
