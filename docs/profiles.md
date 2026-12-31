# Profiles

## Profile photos

A user's profile photo is stored on the user (`profile_image_url`) and served
next to their name in every list and detail payload as `author_profile_image_url`
with `author_profile_image_original_url` as the full-resolution fallback — the
same CloudFront-signed compressed-plus-original pairing post images use (see
[Serving post images](images.md#serving-post-images)), for the same reason (the compressed copy can
briefly lag; #252/#254). Only an **approved** photo is ever shown to anyone else.

An avatar is an image like any other, so it also carries a **BlurHash** (issue
#460, see [BlurHash placeholders](images.md#blurhash-placeholders-issue-387)): `profile_image_blurhash` on the user,
served as `author_profile_image_blurhash` next to the avatar URLs in every
list/detail payload and as `profile_image_blurhash` in profile details. All three
clients decode it into a blurred preview shown inside the avatar circle while the
photo loads — search results, follower/blocked lists, feed and comment bylines,
and the large profile header — instead of the flat placeholder. The worker
computes it best-effort when it **approves** a photo (a pending or rejected
upload is shown to nobody, so it needs none), it is always rewritten on approval
so a new photo can never inherit the old one's blur, and it is cleared when the
photo is removed. The hash is only serialized when the photo itself is — so a
requester the profile has blocked gets neither, and a leftover hash can never
blur in a picture that is no longer being served.

Setting a photo reuses the post upload path: the client uploads a re-encoded,
EXIF-stripped JPEG through the presigned-PUT flow (`POST /posts/upload-url/`,
which scopes the key to the uploading user), then calls `POST /profile/photo/`
with the returned URL. Because a profile photo is an image broadcast next to the
user's name across the whole network, it is **moderated exactly like a post
image** and off the request path (issue #282's async pipeline): the upload is
stored on the user as `pending_profile_image_url` with
`profile_image_status = "pending"` and classified by the same image cascade in a
worker (`classify_profile_photo`). On approval it becomes the live
`profile_image_url` and the previously approved photo is cleaned from S3; on
rejection it is dropped (its S3 object deleted) and the owner is told in-app via
`profile_image_status = "rejected"` and `profile_image_reason_code`, so they can
pick a different picture. A previously approved photo stays live and visible
while a new upload is under review, and a rejected upload never replaces it.
Profile photos are **not appealable** — unlike a post, the remedy is simply to
choose another image — so there is no appealable/final split or tombstone. The
owner's own profile-details response carries the pending/rejected state
(`profile_image_status`, `profile_image_reason_code`,
`pending_profile_image_url`); no one else ever sees it. `POST /profile/photo/remove/`
clears the photo entirely.

An approved photo can still be **reported** along with the rest of the account,
and removed if a re-review or a moderator finds it unacceptable — see
[Reporting an account](reporting.md#reporting-an-account-issue-602). A removal
sets `profile_image_status = "rejected"` with a reason code, so the owner's
client explains why their avatar went away, exactly as for a rejected upload.

Reconciliation mirrors posts: `sweep_classifications` re-enqueues a photo stuck
in `pending` past the threshold, or — once its retry budget is spent — leaves it
pending (fail closed, never shown) and alerts an operator exactly once.

## Managing your own profile

On your own profile, the ⋯ options menu that offers **Share** also holds **Add /
Edit / Delete bio** and **Add / Edit / Delete mood** (issue #673), on every
client; there are no separate bio or mood buttons in the header. Delete appears
only when there is something to delete, asks for confirmation, and saves an empty
value through the same endpoint as an edit. On iOS the menu also holds the photo
controls (Add / Change / Remove); the website and Android keep those as buttons
under the avatar.

## Bios

A user can write a short free-text **bio** shown on their profile (issue #380).
It is stored on the user (`bio`, empty string when unset) and returned in the
profile-details payload (`GET /users/<username>/profile/`) — already moderated
on write, so it is safe to show. It is redacted (returned empty) for a
requester the profile has blocked, exactly like the stats and avatar there, so
a blocked user cannot read the blocker's bio by name. `POST /profile/bio/` with
`{"bio": "..."}` sets it; an empty or whitespace-only value clears it.

Unlike a profile photo, a bio is **plain text**, so it is moderated
**synchronously by the text classifier on write** — exactly like a username or a
comment — rather than through the async image pipeline. There is no
pending/approved lifecycle: a bio that fails the positivity check is rejected
with a `400` (carrying a `reason_code`) and **never stored**, leaving any
existing bio untouched. The remedy is simply to edit it, so a rejection is **not
appealable**. Bios are capped at `MAX_BIO_LENGTH` (500) characters, counted as
unicode code points like captions and comments. A bio can also be removed after
the account is reported — see
[Reporting an account](reporting.md#reporting-an-account-issue-602).

## Moods

A user can set a **mood** shown next to their name — on their profile and
beside their name on every post and comment they write (issue #628). It is a
short line, usually an emoji and a word ("😊 Happy"). It is stored on
the user (`mood`, empty string when unset) and returned in both profile-details
payloads (signed-in and the shared/public one), redacted to empty for a
requester the profile has blocked, exactly like the bio. `POST /profile/mood/`
with `{"mood": "..."}` sets it; surrounding whitespace is trimmed and an empty
value clears it. Only the owner can change it, from their own profile page.

A mood is either:

- **A preset** — one of `MOOD_PRESETS` in `backend/user_system/constants.py`
  (twelve emoji + word pairs; each emoji is a single code point so the strings
  compare equal on every platform). A preset is text we wrote, so it is stored
  **without a classifier call**.
- **Free text** — anything else. It follows the rules for user text: at most
  `MAX_MOOD_LENGTH` (10) code points — tight on purpose, so it fits on the
  author line of a post or comment — a single line (control characters such as
  newlines are refused; emoji ZWJ sequences are fine), no semicolon, and a
  **synchronous positivity check by the text classifier**, exactly like a bio.
  A mood that fails is rejected with a `400` (carrying a `reason_code`), never
  stored, and **not appealable** — the user picks or writes another.

Post and comment payloads carry the author's mood as `author_mood` (empty
string when none), alongside `author_username` and the avatar fields — it comes
from the same `_author_identity_fields` helper, so every list that shows an
author (feeds, grids, post details, comments, user lists) has it.

Every client mirrors `MOOD_PRESETS` and `MAX_MOOD_LENGTH`. A drifted client list
is harmless: a string that is not an exact server preset is simply treated as
free text and classified. On a profile the website shows it as a pill beside
the username; on iOS and Android, where the username is the screen title, it
shows as a pill under the avatar. On posts and comments every client shows a
small pill right after the author's name. The owner's editor offers the presets as chips plus
a "write your own" field (picking a preset fills the field, so it can be
tweaked).

Free-form moods are named in the privacy policy as content sent to the
moderation providers (policy version `2026-12-06`).

A free-form mood is part of what the account shows everyone, so it is reviewed
with the bio when the account is reported — see
[Reporting an account](reporting.md#reporting-an-account-issue-602).
