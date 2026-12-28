# Audience, relationships and blocking

## Relationship categories & post audience

Following is not all-or-nothing (issue #392). Every follow relationship carries
a **category** that the follower assigns to the person they follow, and the same
label does double duty: it filters your own feed *and* gates who may see your
posts. The categories, from broadest to closest, are:

- **Following** — the default "people I like" bucket every plain follow starts
  in.
- **Friend**
- **Family**

The category lives on the follow edge (`UserFollow.category`), so you can only
categorize someone you already follow, and unfollowing drops the label with it.
A follow request may set the category up front (`follow_user` accepts an
optional `category`), and an existing relationship is re-categorized with
`POST /users/<username>/category/`. A profile response carries the viewer's
`follow_category` for that user (null when not following).

Each post has an **audience** chosen at creation (`make_post` accepts an
optional `audience`, defaulting to `public` so older clients and pre-existing
posts are unaffected). The audiences are **nested circles**, each a subset of
the one before it:

- **Public** — anyone, even people who do not follow the author.
- **People I follow** (`following`) — everyone the author follows.
- **Friends** (`friends`) — people the author labeled friend *or* family.
- **Family** (`family`) — family only.

So a friends-only post also reaches family, and a family-only post reaches
family alone. The rule is enforced centrally in `visibility.py`
(`visible_posts` / `can_view_post`): a non-public post is shown to a viewer only
when the author has a follow edge to that viewer whose category is close enough
for the post's tier. The author always sees their own posts regardless of
audience, and the audience filter composes with the existing moderation
(hidden / shadow-ban / tombstone) rules and applies everywhere posts are listed
— feeds, profile grids, and post details alike.

Feeds can be **filtered by group**: the followed feed
(`GET /feed/followed/<batch>/`) takes an optional `?category=following|friend|family`
that narrows it to people you labeled with exactly that category (no argument
returns the whole following feed, as before). Feed filtering is an exact-category
match — "show me my family" means just family — while post audience nests, since
sharing with a wider circle should naturally include the closer ones.

In the apps the followed feed is the Feed tab's **Keep Up With** segment. It is
deliberately not called "Following", because *Following* is one of the groups
you can filter it by (issue #652). It opens on **Everyone**.

**Comments** carry the same mechanics (issue #445). A comment or reply is
created with an optional `audience` (`comment_on_post` / `reply_to_comment_thread`
accept it, defaulting to `public` so older clients are unaffected), scoped by the
identical nested-circle rule enforced in `visibility.py`
(`visible_comments` / `audience_admits`): a non-public comment reaches a viewer
only when its author labeled that viewer closely enough, the author always sees
their own, and a comment the audience excludes is treated as absent for likes and
reports too (not just hidden from the list). The comment listings
(`GET /posts/<id>/comments/<batch>/` and
`GET /threads/<id>/comments/<batch>/`) take the same optional
`?category=following|friend|family` toggle the followed feed offers, narrowing the
shown comments to authors you labeled with exactly that category (the thread
listing keeps only threads with a matching visible comment). Like the feed filter
it is an exact-category match and naturally drops your own comments, since you do
not follow yourself.

### Changing the audience later (issue #650)

The author of a post, comment or reply can change its audience after sharing it,
from **Change audience** in that item's three-dots menu — the post's menu in any
list and on the post-detail screen, and each comment's menu there. It opens a
picker set to the current audience. The endpoints are
`POST /posts/<post_identifier>/audience/` and
`POST /posts/<post_identifier>/threads/<thread_identifier>/comments/<comment_identifier>/audience/`,
each taking a required `audience` and returning the saved one. Unlike creation
there is no default: a missing or unknown value is refused (`400`), so a
malformed call can never widen something to public.

- **Author-only.** Someone else's post or comment is answered exactly like a
  missing one — including, for a comment, to the author of the post it is on,
  who may delete it but not decide who sees it.
- **It takes effect at once, both ways.** Every read applies the audience as it
  is now, so narrowing removes the item from feeds, grids, saved lists and the
  Top board for anyone no longer admitted, and stops the public link of a post
  that is no longer public; widening does the reverse. As with a switch to
  private, a post image URL already handed out, or a link preview cached for its
  five minutes, stays usable until it expires.
- **It is not an edit.** The content is unchanged, so nothing is re-classified,
  the item is not marked "edited", and nobody is notified again. It is therefore
  allowed whatever state the item is in: hidden content stays hidden whatever
  its audience, and a comment's audience can change even when commenting on the
  post is [turned off](navigation-and-post-actions.md#disabling--locking-comments-issue-492).
- Changing a post's audience leaves its comments' own audiences alone, and
  likes, saves and reports already made are kept.

Clients change the badge only once the save succeeds, so it never claims a
narrower audience than the item really has. A load sent before the save finished
can still land after it with the old audience, so clients keep the saved one over
such a load; one sent afterwards wins, as it may carry a later change made on
another device.

Within one running client (an app, or one browser tab), saves of the same item
are sent one at a time, from whichever screen, and in the order they were made. A
finished save updates every open screen showing the item, as the one that sent it
may have closed since. A save still waiting when the session ends is dropped.
Limits:

- Devices and browser tabs don't share the queue: across them, the save the
  server handles last wins, and the others show it on their next load.
- A failed save leaves the badge at the last confirmed audience, with an error.
- A save that times out may still have been applied, or be applied late, even
  after the next one. The badge is right again after a reload.

## Private accounts (issue #96)

Any account can be made **private** from Settings (`POST /profile/private/` with
`{"is_private": true|false}`; `GET /me/` reports the current setting). A private
account's **posts** are visible only to the account itself and its approved
followers — the people with a follow edge *to* it. Everyone else, signed in or
out, gets an empty grid, and a private post's own link reads as missing.

Following a private account takes a **follow request**:

- `follow_user` on a private account files a request instead of following, and
  answers `follow_request_pending: true` (with `follow_category: null`). A
  `category` sent with the call is kept on the request and applied when it is
  approved. Asking twice is refused ("Follow already requested"), and when either
  side has blocked the other the request gets "User does not exist", the same as
  a missing account. Filing, approving and blocking take row locks on the two
  accounts, so a block can't race a request into existence or into a follow.
- A new request sends the owner a push notification that opens their request
  list, and approving it tells the requester (following a public account tells
  its owner they have a new follower) — see [Follow notifications](push-notifications.md#follow-notifications-issue-604).
- The owner lists incoming requests, newest first, with
  `GET /users/follow-requests/` — 30 per page; each row carries its
  `request_id`, and `?after=<request_id>` fetches the next, older page, a cursor
  rather than an offset so answering rows while paging can't skip one. The
  website fetches the next page with a "Load more" button; iOS and Android
  fetch it when a "Load more" row at the end of the list scrolls into view, and
  that row's button retries a failed fetch. The control stays until a page
  comes back empty, even if every loaded row has been answered, and only then
  does the list say nobody is waiting. It lists their own requests only — there
  is no username parameter — and leaves out shadow-banned and cross-age-band
  requesters, as the follower list does. The owner answers each with
  `POST /users/<username>/follow-request/approve/` or `.../deny/`. Approving
  creates the follow edge; denying just drops the request, and the requester is
  not told — they may ask again.
- The requester can withdraw their own request with
  `POST /users/<username>/follow-request/cancel/`.
- Pending requests live in their own table (`FollowRequest`), never as a
  `UserFollow` row, so no audience or feed query can mistake one for a follow.

Switching **private on** keeps every existing follower; it only changes how new
followers arrive. It also takes effect at the API, not on image bytes already
handed out: a post image URL issued while the account was public stays usable
until its CloudFront signature expires (`CLOUDFRONT_SIGNED_URL_EXPIRY_SECONDS`,
24h by default — see [Images](images.md)), and indefinitely on a deploy without
signing configured. That grace window is the same one every other visibility
change (a block, a shadow ban, a hidden post) already has; nothing new is
*served* after the switch. `follow_user` and `set_account_privacy` take a row lock
on the account, so a follow racing a privacy change is decided against the
setting it is actually written under. Switching **private off** approves every pending request, since
a public account has nothing left to approve. Once the setting commits, the
first chunk of up to 500 requests converts before the response, so a typical
account's requests (and its counts) are settled by the time the client reloads.
A larger backlog continues in background jobs (`tasks.convert_follow_requests_job`,
run inline under the same cap when there is no Redis queue), each a bounded number of chunks that
enqueues a continuation while work remains, and every chunk is its own short
transaction. If an enqueue fails or a job dies, the 15-minute
`sweep_classifications` timer re-enqueues any public account that still has
pending requests. If the owner goes private again part-way, the rest simply stay
pending; until conversion finishes, requests left on a public account are
harmless, since following directly works — and a direct follow deletes the
caller's leftover request, so unfollowing later can't be undone by the
conversion catching up. Only requesters still in the owner's
age band are approved, checked with their rows locked so a concurrent identity
verification can't slip past; anyone who has since verified into the other band
has their request dropped instead, and as the account is now public they can
simply follow. A requester whose row is mid-update at that moment is skipped
rather than decided: their request stays pending for a later chunk, and if a
whole chunk is busy the job stops and the sweep picks it up. Blocking drops any pending request
in either direction, alongside the follow edges.

The privacy rule lives in `visibility.py` (`privacy_admits`, and `_privacy_q` in
`visible_posts` / `can_view_post`), so it applies everywhere posts are served —
discovery, following and tag feeds, profile grids, saved posts, post details and
the public share pages. Liking, reporting, commenting, and liking or reporting a
comment on a private account's post are refused to non-followers the same way —
and so are the undo actions (unlike, retract a report), so someone who interacted
while the account was public can't keep mutating or probing it by id afterward. Each of
these writes (and saving a post) re-checks the author's privacy under the
author's row lock in the same transaction as the write — the lock
`set_account_privacy` takes — so a switch to private that commits mid-request
is never followed by a non-follower's like, report or save.
Note the
direction: privacy reads the **viewer → author** edge (do you follow them?) while
[post audience](#relationship-categories--post-audience) reads the **author →
viewer** edge (did they label you?). A non-public post from a private account must
pass both.

Privacy gates **posts only**. A private account's comments — including on
someone else's public post — follow each comment's own audience exactly like
anyone else's, so the commenter decides who sees them per comment. (Comments *on*
a private account's posts stay out of reach for non-followers anyway, because the
post itself is.)

On a private profile someone doesn't follow, the **counts are hidden** too: the
backend zeroes `post_count`, `follower_count` and `following_count`, and the
clients hide the stats row rather than show zeros. After an unfollow or a block
the clients also hide the stats until a fresh profile read arrives (and keep
them hidden if it fails), since the account may have gone private since the page
loaded and the cached counts can no longer be vouched for. The header — name, photo,
bio, join number — is still shown, and a 🔒 *This account is private* note stands
in for the grid. The profile payload carries `is_private` for everyone,
`follow_request_pending` for the viewer, and (owner only) `follow_request_count`.
The Follow button reads **Requested** while a request is pending, and tapping it
cancels the request. The owner reaches the request list from Settings → Follow
Requests or from the "Follow Requests (n)" link on their own profile.

## Audience badges (issue #518)

Your **own** posts and comments carry a small badge saying who can see them:
🌐 *Public*, 👥 *Following*, 🤝 *Friends* or 🏠 *Family* (SF Symbols / Material
icons on mobile), with an accessible label spelling the tier out — "Visible to
friends and family". It appears on feed rows and the post detail header next to
the like count, as an icon-only badge on the square profile-grid tiles (no room
for a label there), and in the header of each comment row. Every tier is badged,
public included: the point is to answer "who can see this?" at a glance, and a
post you meant to keep to family but shared publicly is exactly the case a
missing badge would hide. A post or comment from an older backend that omits
`audience` is badged public, matching how the backend treats a missing value.

The badge is shown **only to the author**. Who someone chose to share with is
their information, like who liked their content
([issue #478](navigation-and-post-actions.md#who-liked-this-issue-478)), so nobody else's
post or comment ever shows one — including the non-public scope label comment
rows used to show every reader, which this replaces. The clients decide purely
from `author_username` matching the signed-in user; the API payloads already
carry `audience` on every post and comment, so no backend change was needed.

## Blocking

Users can block each other from a profile. Blocking is a toggle
(`POST /users/<username>/block/`): blocking severs any follow relationship in
both directions, hides each user's posts from the other's feeds, and stops the
blocked user from finding the blocker in search (the blocker can still search
for the blocked user). Every client has a "Blocked Users" page under Settings,
backed by `GET /users/blocked/`, that lists everyone the signed-in user has
blocked and lets them unblock (the same toggle endpoint).
