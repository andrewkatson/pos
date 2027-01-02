# Push notifications

Native push notifications tell a user about three things:

- **Post moderation** (issues #342 / #343). Because async classification
  decides a rejection *after* `make_post` has already returned `201`, the author
  is told out-of-band. Alongside the rejection email, the worker fires a
  **best-effort native push notification** so the pop-up reaches the user even
  with the app closed.
- **Social activity** (issue #444): a new post from someone you follow, a
  comment on your post or a reply to your comment, someone tagging you with
  `@username` (issue #635), and a like on your post or comment. See
  [Activity notifications](#activity-notifications-issue-444).
- **Follow activity** (issue #604): a request to follow your private account,
  a new follower of your public one, and the approval of a follow request you
  sent. See
  [Follow notifications](#follow-notifications-issue-604).

Push is a **nudge, never the source of truth.** Permissions get denied and
tokens go stale, so a user who never receives the push must still see the
correct outcome via in-app reconciliation (the authoritative `GET
posts/<id>/status/` path in [Post classification](post-classification.md)). Push and email never carry state; they only
bring the user back to look.

- **Device tokens.** Each client, after the OS grants notification permission,
  uploads its provider token to authenticated `POST /devices/register/`
  (`{platform, token}`, `platform ∈ {ios, android, web}`, `token` at most
  `MAX_DEVICE_TOKEN_LENGTH` = 1024 chars — bounded so it stays within the
  `(platform, token)` unique index) and re-uploads on rotation. A `DeviceToken`
  row is keyed by `(platform, token)`, so re-registering an existing token
  repoints it at the current user rather than duplicating (a device can change
  accounts).
- **Preferences (Settings toggles).** Every push type is listed in
  `PUSH_TYPE_TREE` as `(type, label, parent)`, a tree in display order with
  each parent before its children (issue #444):

  - `all` — "Push notifications", the master switch.
    - `post_rejected` — "Post moderation".
    - `new_post` — "New posts", with one child per relationship source:
      `new_post_following`, `new_post_friend`, `new_post_family`.
    - `new_comment` — "Comments and replies", with `new_comment_following`,
      `_friend`, `_family` and `_other`.
    - `new_mention` — "Mentions", with `new_mention_following`, `_friend`,
      `_family` and `_other`.
    - `new_like` — "Likes", with `new_like_following`, `_friend`, `_family` and
      `_other`.
    - `new_follower` — "New followers", with `new_follower_following`,
      `_friend`, `_family` and `_other`.
    - `follow_request` — "Follow requests", with `follow_request_following`,
      `_friend`, `_family` and `_other`.
    - `follow_accepted` — "Accepted follow requests", with
      `follow_accepted_following`, `_friend` and `_family`.

  The source is the [relationship category](audience-and-relationships.md)
  the *recipient* gave the person who acted, on the recipient's own follow
  edge — "From people I follow", "From friends", "From family" — or "From
  everyone else" (`other`) when the recipient does not follow them. New posts
  only ever reach followers, so they have no `other` source, and neither does
  an accepted follow request, which always leaves the recipient following the
  owner (by the category they asked for). For follow requests and new
  followers, `other` is someone the recipient does not follow back. Every type
  name must fit the 32-character preference column.

  A user turns a type off in the app's Settings → **Notifications**: `GET/POST
  /notifications/preferences/` reads/writes them, returning one `{type, label,
  parent, enabled}` row per type, and `send_push` skips a push unless its type
  **and every ancestor** are on — so the master switch silences everything and
  a kind's switch silences its sources. Each row's `enabled` is the user's own
  setting for that row, so turning a parent back on restores the children as
  they were. Preferences default to enabled (a `NotificationPreference` row
  exists only once toggled). The clients render a toggle per returned row
  generically, indenting it under its `parent` and hiding it while any ancestor
  is off (a row whose parent is missing shows at the top level) — so a **new
  push type shows up in every client's Settings with no client change**, just a
  new `PUSH_TYPE_TREE` entry and a `send_push` call that passes its type. (This
  is separate from the OS-level notification switch, which the user can also
  flip.)

  The toggles are on their own screen, opened from a **Notifications** row in
  Settings the way Blocked Users and Appeals are, so the list doesn't crowd
  Settings (issue #593): `/notifications` on the website,
  `NotificationSettingsView` on iOS and `NotificationSettingsScreen` on Android.
  They load when that screen opens, and a failed load shows an error there.
- **Send path.** `user_system.push.send_push(user, payload, notification_type)`
  fans out to all of
  a user's tokens, called by `classify_post` on a resolved rejection and by the
  activity jobs in `user_system.notifications` — off the request path, on the
  same durable queue, best-effort. The payload's `data` map carries a `type`
  (`post_rejected`, `new_post`, `new_comment`, `new_mention`, `new_like`, `follow_request`,
  `new_follower` or `follow_accepted` — the kind, not the per-source preference type) and a
  `deep_link`. The post kinds carry the `post_identifier` and deep-link to
  `<FRONTEND_BASE_URL>/post/<id>`; a rejection also says whether it is
  `appealable`. Each opens its post on tap: the rejected post and its appeal
  UI, the new post, or the post a comment, mention or like landed on. The follow kinds
  carry the actor's `username` instead: a follow request opens the owner's
  follow-request list (`<FRONTEND_BASE_URL>/follow-requests`); a new follower,
  or an accepted request, opens the other person's profile
  (`<FRONTEND_BASE_URL>/profile/<username>`).
  Native clients route off `type` plus `post_identifier` / `username`, and only
  for the types they know, so a future kind is ignored rather than misrouted;
  the web opens the `deep_link`. **All `data` values are strings**
  — FCM's data map only carries strings, so the shape is identical across
  providers (both APNs and FCM deliver it under a `data` key) and clients parse
  `appealable` as `"true"`/`"false"` rather than a boolean.
- **Providers.** iOS delivers through **APNs** directly (token-based `.p8`
  auth); Android and web both go through **FCM** (web uses FCM-for-web, so it
  registers with `platform: web` and needs no separate Web Push/VAPID path).
  APNs refuses a body over 4096 bytes, so the APNs body is compact UTF-8 JSON
  (no `\uXXXX` escapes): even a 150-character username of 4-byte characters
  keeps a follow payload, which carries the name three times, under the limit.
- **Dead-token pruning.** When a provider reports a token as gone (`410` /
  `Unregistered` on APNs, `404` / `NOT_FOUND` / `UNREGISTERED` on FCM), the send
  path deletes that `DeviceToken` row so we neither leak rows nor keep paying to
  send to it.
- **Signing out.** A token belongs to the login it was registered under. Logging
  out, or [signing the device out](authentication.md#signed-in-devices-issue-699)
  from another one, deletes it; the client registers again at the next sign-in,
  and a device that was signed out can't register until then. Tokens from before
  logins were identified could belong to any device, so the first sign-out
  removes those as well. The clients register each time they are opened, which
  brings back the ones still in use.

## Activity notifications (issue #444)

Who is told about what:

- **New post** — when a post is approved (the one-time pending → visible
  transition in `classify_post`, so once per post and never for a post that is
  rejected), each follower of the author who can see it, by the type for the
  category on their follow edge. Audience applies as it does in the feed: a
  friends-only post reaches only followers the author labeled friend or family.
- **Comment** — a top-level comment notifies the post's author ("commented on
  your post"). A reply notifies the thread's first commenter ("replied to your
  comment") and, when that is someone else, the post's author too ("replied to
  a comment on your post"). A comment hidden pending appeal notifies nobody.
- **Mention** (issue #635) — `@username` in a caption or a comment tells that
  person ("sam mentioned you in a post" / "… in a comment"); tapping opens the
  post. A caption's mentions are sent when the post is approved, a comment's
  when it is posted. Editing either tells only the people the edit newly tags,
  and nobody is told twice about the same post or comment within 24 hours.
  Names match exactly, including case, and a recently changed username still
  reaches its owner while it is held for them. Email addresses and `/@name`
  URLs are not mentions, unknown names are ignored, and only the first
  `MAX_MENTIONS_PER_TEXT` (10) distinct names in a text count. Someone who would
  also get a new-post, comment or reply push for the same content gets only the
  mention — or only the other push, if they turned mentions off. A mention in a
  comment is also dropped across a block with the post's author. As with new
  posts and comments, content restored later on appeal announces nothing.
- **Like** — a like on a post notifies its author, a like on a comment the
  comment's author. Only the first like by a given person on a given post or
  comment within 24 hours notifies, so like/unlike/like does not repeat it.

Nobody is told about their own activity, and every push requires the recipient
to be able to see the content right now — the same rules as feeds and comment
lists (hidden content, the author's privacy and audience, the comment's own
audience, age bands) — and nobody is told about a shadow-banned actor, or across
a block in either direction. The views and the worker only *enqueue* a job
(`notifications.notify_*`, inline when there is no Redis queue, otherwise after
the commit); the job re-reads the content when it runs, so a like withdrawn or
a comment hidden in the meantime sends nothing. These jobs carry no retry
budget: a missed push is harmless.

The jobs run on their own `notifications` queue (`PUSH_QUEUE_NAME`), drained by
the same `classification_worker`, which always takes from the classification
queue first, so notification work never queues ahead of moderation. A new post
is announced in batches of 50 followers, one job per batch. A full batch
enqueues the next one before it sends, so a batch that dies (say, a timeout
behind a slow provider) loses only its own followers. A batch loads blocks,
the post's audience, preferences and device tokens for all of its followers in
one query each, so its database cost does not grow with the batch, and
followers with no registered device are skipped without a send.

The title names who acted (for example "sam liked your comment") and the body
quotes up to 100 characters of the caption or comment. On Android, activity
(follow activity included) arrives on its own "Activity" notification channel,
separate from "Post moderation", so it can be muted in the system settings
without silencing rejections. The FCM payload names the channel
(`android.notification.channel_id`), because a message that arrives while the
app is in the background is shown by the system without reaching the app's
code. The app registers both channels at launch so they exist before the first
such message.

## Follow notifications (issue #604)

- **Follow request** — following a private account files a request, and its
  owner is told ("sam asked to follow you"); tapping opens their follow-request
  list, where they approve or deny it. A denial is never announced to the
  requester.
- **Follow request accepted** — approving a request tells the requester ("sam
  accepted your follow request"); tapping opens the owner's profile, whose
  posts they can now see. The owner, who did it themselves, is told nothing.
- **New follower** — following a public account outright tells its owner ("sam
  started following you"); tapping opens the follower's profile. A follow
  created by approving a request (beyond the acceptance push above), or by the
  backlog of pending requests that converts when an account goes public, sends
  nothing: the owner just chose that, and a going-public backlog would
  otherwise arrive as a burst.

The same rules as activity notifications apply: nobody is told about a
shadow-banned actor, across a block in either direction, or across age bands.
The follow and approve endpoints only enqueue the job
(`notifications.notify_follow_request` / `notify_new_follower` /
`notify_follow_accepted`), passing the id of the exact request or follow edge
it created. The job re-reads that row, so one cancelled, denied, approved,
converted or unfollowed in the meantime sends nothing — and a later request or
follow between the same two people is a different row that never revives it.
A follow-request push is also skipped once the owner has gone public, even if
the request is still waiting in the converting backlog. Only the first follow
(or request) by a given person within 24 hours notifies, so follow/unfollow/follow or request/cancel/request does not repeat
it.

**Secrets** (all optional — an unconfigured provider is a logged no-op, so
local dev, tests, and a not-yet-provisioned deploy send nothing and still import
cleanly; set them like the `EMAIL_*` / `CLOUDFRONT_*` credentials):

- **APNs (iOS):** `APNS_AUTH_KEY` (the `.p8` PEM inline) or `APNS_AUTH_KEY_PATH`
  (a mounted file), plus `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_TOPIC` (the app
  bundle id), and `APNS_USE_SANDBOX=true` for development app builds.
- **FCM (Android + web):** `FCM_CREDENTIALS` (the service-account JSON inline)
  or `FCM_CREDENTIALS_PATH` (a mounted file).
