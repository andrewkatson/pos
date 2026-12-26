"""Push notifications for social activity (issue #444).

Beyond the post-rejection push (#342), a user can be told when someone they
follow publishes a post, when someone comments on their post or replies to
their comment, when someone tags them with @username in a post or comment
(issue #635), and when someone likes their post or comment — and, for follow
activity (issue #604), when someone asks to follow their private account,
starts following their public one, or accepts their follow request. Each recipient
filters these in Settings by kind and by who the activity came from (the
category they gave the actor — following / friend / family — or "other" for
someone they do not follow); see PUSH_TYPE_TREE and push.is_push_type_enabled.

Push is a nudge, never the source of truth, so all of this is best-effort and
off the request path: the views and the classification worker only *enqueue*
a job here, and the job re-reads the content and re-checks visibility when it
runs, so a like withdrawn, a comment hidden or a block placed in the meantime
simply sends nothing. A recipient is only ever told about content they can
see — the same visibility rules (audience, privacy, age band, shadow ban,
hidden) that govern feeds and comment lists — and never about an actor they
have blocked or who has blocked them.
"""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q

from . import push
from .constants import (
    AUDIENCE_ALLOWED_CATEGORIES, BAN_TYPE_SHADOW, POST_AUDIENCE_PUBLIC, PUSH_SOURCE_OTHER,
    PUSH_TYPE_NEW_POST, PUSH_TYPE_NEW_COMMENT, PUSH_TYPE_NEW_LIKE,
    PUSH_TYPE_NEW_MENTION, PUSH_TYPE_FOLLOW_REQUEST, PUSH_TYPE_NEW_FOLLOWER, PUSH_TYPE_FOLLOW_ACCEPTED,
    push_source_type,
)
from .mentions import extract_mention_names, users_for_mention_names
from .models import (
    Comment, CommentLike, DeviceToken, FollowRequest, Post, PostLike, UserBan, UserBlock,
    UserFollow,
)
from .visibility import audience_admits, can_view_post, in_same_age_band

logger = logging.getLogger(__name__)

# Jobs are enqueued by dotted path, like the classification jobs in tasks.py.
_JOB_PATH_PREFIX = 'user_system.notifications.'

# Liking, unliking and liking again must not turn into a stream of pushes: the
# first like on a piece of content by a given user notifies, and repeats within
# this window are dropped.
LIKE_PUSH_DEDUPE_SECONDS = 24 * 60 * 60

# The same for follow activity (issue #604): follow/unfollow/follow, or
# request/cancel/request, tells the other person once per window.
FOLLOW_PUSH_DEDUPE_SECONDS = 24 * 60 * 60

# And for mentions (issue #635): editing a tag out and back in tells the person
# once per window.
MENTION_PUSH_DEDUPE_SECONDS = 24 * 60 * 60

# Followers one new-post job notifies. Each follower costs a few queries and a
# provider round trip, so a job stays well inside JOB_TIMEOUT_SECONDS; a larger
# following is worked through by a chain of continuation jobs.
NEW_POST_FANOUT_BATCH_SIZE = 50


# ---------------------------------------------------------------------------
# Enqueue (called from views and the classification worker)
# ---------------------------------------------------------------------------

def _enqueue(job_name, *args):
    """Run a notification job off the request path.

    Mirrors tasks.enqueue_post_categorization: inline in eager mode (dev/tests,
    no Redis), otherwise enqueued on commit so the worker never runs before the
    content it reads is visible. Jobs go to their own queue (PUSH_QUEUE_NAME),
    which the worker drains only when the classification queue is empty.
    Best-effort either way — no retry budget, and any failure is logged and
    swallowed, since a missed push is harmless.
    """
    if settings.CLASSIFICATION_EAGER:
        try:
            globals()[job_name](*args)
        except Exception:
            logger.exception("Eager notification job %s failed for %s.", job_name, args)
        return

    def _enqueue_on_commit():
        # Lazy: tasks imports this module (to notify followers on approval).
        from .tasks import _queue, JOB_TIMEOUT_SECONDS
        try:
            _queue(settings.PUSH_QUEUE_NAME).enqueue(
                _JOB_PATH_PREFIX + job_name, *args, job_timeout=JOB_TIMEOUT_SECONDS)
        except Exception:
            logger.exception("Failed to enqueue notification job %s for %s.", job_name, args)

    transaction.on_commit(_enqueue_on_commit)


def notify_new_post(post_identifier):
    """A post was just approved: tell the author's followers who can see it."""
    _enqueue('push_new_post', str(post_identifier))


def notify_new_comment(comment):
    """A visible comment or reply was just created."""
    _enqueue('push_new_comment', str(comment.comment_identifier))


def notify_post_mentions(post, previous_text=None):
    """A post was just approved, or its caption edited from `previous_text`:
    tell the people it tags (after an edit, only those newly tagged)."""
    _enqueue_mentions('push_post_mentions', post.post_identifier, post.caption, previous_text)


def notify_edited_comment_mentions(comment, previous_text):
    """A comment was just edited: tell the people the new text newly tags. A new
    comment needs no call of its own — push_new_comment covers its mentions."""
    _enqueue_mentions('push_comment_mentions', comment.comment_identifier, comment.body, previous_text)


def _enqueue_mentions(job_name, identifier, text, previous_text):
    """Queue a mention job, unless the text tags nobody new."""
    previous_names = extract_mention_names(previous_text)
    if set(extract_mention_names(text)) - set(previous_names):
        _enqueue(job_name, str(identifier), previous_names)


def notify_post_like(post, liker):
    _enqueue('push_post_like', str(post.post_identifier), liker.pk)


def notify_comment_like(comment, liker):
    _enqueue('push_comment_like', str(comment.comment_identifier), liker.pk)


# The follow jobs take the id of the exact row that queued them — the request
# or follow edge — not the pair of users, so deleting that row (a cancel, an
# unfollow) invalidates the job for good: a later request or follow between the
# same two people is a different row and never revives it. The 24-hour dedupe
# stays keyed by the pair.

def notify_follow_request(follow_request):
    """A follow request to a private account was just filed."""
    _enqueue('push_follow_request', follow_request.pk)


def notify_new_follower(follow):
    """A public account was just followed outright (`follow` is the new edge)."""
    _enqueue('push_new_follower', follow.pk)


def notify_follow_accepted(follow):
    """A follow request was just approved (`follow` is the resulting edge)."""
    _enqueue('push_follow_accepted', follow.pk)


# ---------------------------------------------------------------------------
# Shared checks
# ---------------------------------------------------------------------------

def _is_shadow_banned(user):
    return UserBan.objects.active().filter(user=user, ban_type=BAN_TYPE_SHADOW).exists()


def _may_notify(recipient, actor):
    """Whether `recipient` may hear about anything `actor` did: never about
    themselves, never across age bands, never from a shadow-banned actor (whose
    activity nobody else can see), and never across a block in either
    direction."""
    if recipient.pk == actor.pk:
        return False
    if not in_same_age_band(recipient, actor):
        return False
    if _is_shadow_banned(actor):
        return False
    return not _blocked_either_way(recipient, actor)


def _blocked_either_way(user_a, user_b):
    return UserBlock.objects.filter(
        Q(user_blocker=user_a, user_blocked=user_b) | Q(user_blocker=user_b, user_blocked=user_a)
    ).exists()


def _source(recipient, actor):
    """Who `actor` is to `recipient`: the category on the recipient's follow
    edge to them, or "other" when the recipient does not follow them."""
    category = UserFollow.objects.filter(
        user_from=recipient, user_to=actor).values_list('category', flat=True).first()
    return category or PUSH_SOURCE_OTHER


def _send(recipient, payload, notification_type, **kwargs):
    """send_push for one recipient, isolated so one failure never stops a
    fan-out to the others."""
    try:
        push.send_push(recipient, payload, notification_type, **kwargs)
    except Exception:
        logger.exception("Activity push %s failed for user %s", notification_type, recipient.pk)


def _first_like(kind, target_id, liker_id):
    """True the first time this user's like on this content is seen inside the
    dedupe window; False for a like/unlike/like repeat."""
    return cache.add(f"push:like:{kind}:{target_id}:{liker_id}", True, LIKE_PUSH_DEDUPE_SECONDS)


def _first_follow(kind, actor_id, recipient_id):
    """True the first time this follow (or follow request) from `actor_id` to
    `recipient_id` is seen inside the dedupe window; False for a repeat."""
    return cache.add(f"push:follow:{kind}:{actor_id}:{recipient_id}", True, FOLLOW_PUSH_DEDUPE_SECONDS)


def _mention_key(content, recipient_id):
    """Cache key marking that `recipient_id` was told `content` (a post or a
    comment) mentions them. Identifiers are UUIDs, so the two never collide."""
    return f"push:mention:{content.pk}:{recipient_id}"


def _already_told_of_mention(content, recipient_ids):
    """Which of these users were told of a mention in `content` inside the
    dedupe window, whatever its text says now: an edit may have removed the tag
    since. One cache round trip."""
    keys = {_mention_key(content, recipient_id): recipient_id for recipient_id in recipient_ids}
    return {keys[key] for key in cache.get_many(keys)}


def _push_mentions(actor, post, text, comment=None, previous_names=()):
    """Tell everyone `text` tags that `actor` mentioned them, and return the ids
    of those told, so the caller can skip a second push about the same content.

    `text` is the post's caption, or the body of `comment` on it. People tagged
    by `previous_names` (the text before an edit) were told already, even if the
    edit swaps a former username for their current one. Each
    recipient must be able to see the content, and for a comment must not be
    across a block from the post's author either. Someone who turned mentions
    off is not counted as told, so they still get, say, the comment push; someone
    another job already told (an edit's job can overtake the new comment's) is.
    """
    content, where = (post, 'post') if comment is None else (comment, 'comment')
    told = set()
    names = [name for name in extract_mention_names(text) if name not in previous_names]
    previous_ids = {user.pk for user in users_for_mention_names(previous_names)}
    for recipient in users_for_mention_names(names):
        if recipient.pk in previous_ids:
            continue
        if not _may_notify(recipient, actor) or not can_view_post(post, recipient):
            continue
        if comment is not None and (
                not audience_admits(comment, recipient) or _blocked_either_way(recipient, post.author)):
            continue
        notification_type = push_source_type(PUSH_TYPE_NEW_MENTION, _source(recipient, actor))
        if not push.is_push_type_enabled(recipient, notification_type):
            continue
        told.add(recipient.pk)
        if not cache.add(_mention_key(content, recipient.pk), True, MENTION_PUSH_DEDUPE_SECONDS):
            continue
        payload = push.build_activity_payload(
            PUSH_TYPE_NEW_MENTION, post, f"{actor.username} mentioned you in a {where}", text)
        _send(recipient, payload, notification_type)
    return told


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

def push_new_post(post_identifier, after_follow_id=None):
    """Fan a newly approved post out to the author's followers.

    Only followers are ever told (the category on their follow edge picks the
    preference type), and each must be able to see the post — so a friends-only
    post reaches friends and family alone, exactly as the feed would show it.

    One job handles a bounded batch of follow edges, in id order after
    `after_follow_id`. When the batch is full it enqueues the next one *before*
    sending, so a batch that dies (a timeout behind a slow provider) costs only
    its own followers, never the rest. Each batch re-reads the post, so one
    hidden or deleted mid-way stops the remaining batches.

    Everything a batch needs is loaded up front in a handful of queries, not
    per follower: the post-level checks (hidden, the author's shadow ban) run
    once, and blocks, the post's audience, preferences and device tokens are
    each read for the whole batch. Together with the age-band check these are
    exactly can_view_post plus _may_notify — privacy needs no check, since
    every recipient follows the author.

    A follower the caption tags is left to push_post_mentions, which applies
    the same checks, unless they turned mentions off.
    """
    post = Post.objects.select_related('author').filter(post_identifier=post_identifier).first()
    if post is None or post.hidden:
        return
    author = post.author
    if _is_shadow_banned(author):
        return
    edges = UserFollow.objects.filter(user_to=author).select_related('user_from').order_by('pk')
    if after_follow_id is not None:
        edges = edges.filter(pk__gt=after_follow_id)
    batch = list(edges[:NEW_POST_FANOUT_BATCH_SIZE])
    if len(batch) == NEW_POST_FANOUT_BATCH_SIZE:
        _enqueue('push_new_post', str(post_identifier), batch[-1].pk)
    follower_ids = [edge.user_from_id for edge in batch]
    blocked_ids = set()
    for blocker_id, blocked_id in UserBlock.objects.filter(
            Q(user_blocker=author, user_blocked_id__in=follower_ids)
            | Q(user_blocked=author, user_blocker_id__in=follower_ids)
    ).values_list('user_blocker_id', 'user_blocked_id'):
        blocked_ids.add(blocked_id if blocker_id == author.pk else blocker_id)
    if post.audience == POST_AUDIENCE_PUBLIC:
        admitted_ids = set(follower_ids)
    else:
        # The author's own labels decide a restricted post's audience.
        admitted_ids = set(UserFollow.objects.filter(
            user_from=author, user_to_id__in=follower_ids,
            category__in=AUDIENCE_ALLOWED_CATEGORIES.get(post.audience, []),
        ).values_list('user_to_id', flat=True))
    disabled = push.disabled_push_types(follower_ids)
    mentioned_ids = {user.pk for user in users_for_mention_names(extract_mention_names(post.caption))}
    told_of_mention = _already_told_of_mention(post, follower_ids)
    tokens_by_user = {}
    for row in DeviceToken.objects.filter(user_id__in=follower_ids):
        tokens_by_user.setdefault(row.user_id, []).append(row)

    payload = push.build_activity_payload(
        PUSH_TYPE_NEW_POST, post, f"{author.username} shared a new post", post.caption or "Tap to see it.")
    for edge in batch:
        follower = edge.user_from
        if (follower.pk == author.pk or follower.pk in blocked_ids or follower.pk not in admitted_ids
                or not in_same_age_band(follower, author)):
            continue
        notification_type = push_source_type(PUSH_TYPE_NEW_POST, edge.category)
        disabled_types = disabled.get(follower.pk, ())
        if not push.push_type_enabled_in(disabled_types, notification_type):
            continue
        if follower.pk in told_of_mention:
            continue
        if follower.pk in mentioned_ids and push.push_type_enabled_in(
                disabled_types, push_source_type(PUSH_TYPE_NEW_MENTION, edge.category)):
            continue
        tokens = tokens_by_user.get(follower.pk)
        if not tokens:
            continue
        _send(follower, payload, notification_type, tokens=tokens)


def push_post_mentions(post_identifier, previous_names=()):
    """Tell the people a post's caption tags with @username (issue #635)."""
    post = Post.objects.select_related('author').filter(post_identifier=post_identifier).first()
    if post is None or post.hidden:
        return
    _push_mentions(post.author, post, post.caption, previous_names=previous_names)


def push_comment_mentions(comment_identifier, previous_names=()):
    """Tell the people an edited comment newly tags with @username (issue #635)."""
    comment = (Comment.objects
               .select_related('author', 'comment_thread__post__author')
               .filter(comment_identifier=comment_identifier).first())
    if comment is None or comment.hidden:
        return
    _push_mentions(comment.author, comment.comment_thread.post, comment.body,
                   comment=comment, previous_names=previous_names)


def push_new_comment(comment_identifier):
    """Tell the people a new comment or reply concerns.

    A top-level comment notifies the post's author. A reply notifies the
    thread's starter ("replied to your comment") and, when that is someone
    else, the post's author too. Anyone the comment tags with @username is told
    of the mention instead, never both. Each recipient must be able to see both
    the post and the comment (its audience may exclude them).
    """
    comment = (Comment.objects
               .select_related('author', 'comment_thread__post__author')
               .filter(comment_identifier=comment_identifier).first())
    if comment is None or comment.hidden:
        return
    actor = comment.author
    post = comment.comment_thread.post
    starter = (Comment.objects.filter(comment_thread=comment.comment_thread)
               .select_related('author').order_by('creation_time', 'pk').first())
    is_reply = starter is not None and starter.pk != comment.pk

    recipients = []
    if is_reply:
        recipients.append((starter.author, f"{actor.username} replied to your comment"))
        if starter.author_id != post.author_id:
            recipients.append((post.author, f"{actor.username} replied to a comment on your post"))
    else:
        recipients.append((post.author, f"{actor.username} commented on your post"))

    told = _push_mentions(actor, post, comment.body, comment=comment)
    told |= _already_told_of_mention(comment, [recipient.pk for recipient, _ in recipients])
    for recipient, title in recipients:
        if recipient.pk in told:
            continue
        if not _may_notify(recipient, actor):
            continue
        if not can_view_post(post, recipient) or not audience_admits(comment, recipient):
            continue
        payload = push.build_activity_payload(PUSH_TYPE_NEW_COMMENT, post, title, comment.body)
        _send(recipient, payload, push_source_type(PUSH_TYPE_NEW_COMMENT, _source(recipient, actor)))


def push_post_like(post_identifier, liker_id):
    """Tell a post's author someone liked it (once per liker per window)."""
    post = Post.objects.select_related('author').filter(post_identifier=post_identifier).first()
    liker = get_user_model().objects.filter(pk=liker_id).first()
    if post is None or liker is None or post.hidden:
        return
    # Unliked before the job ran: nothing to announce.
    if not PostLike.objects.filter(post=post, user=liker).exists():
        return
    author = post.author
    if not _may_notify(author, liker):
        return
    if not _first_like('post', post.post_identifier, liker.pk):
        return
    payload = push.build_activity_payload(
        PUSH_TYPE_NEW_LIKE, post, f"{liker.username} liked your post", post.caption)
    _send(author, payload, push_source_type(PUSH_TYPE_NEW_LIKE, _source(author, liker)))


def push_comment_like(comment_identifier, liker_id):
    """Tell a comment's author someone liked it (once per liker per window)."""
    comment = (Comment.objects
               .select_related('author', 'comment_thread__post__author')
               .filter(comment_identifier=comment_identifier).first())
    liker = get_user_model().objects.filter(pk=liker_id).first()
    if comment is None or liker is None or comment.hidden:
        return
    if not CommentLike.objects.filter(comment=comment, user=liker).exists():
        return
    author = comment.author
    post = comment.comment_thread.post
    # The commenter may have lost sight of the post since (it went private,
    # was hidden); then the push would point at something they cannot open.
    if not _may_notify(author, liker) or not can_view_post(post, author):
        return
    if not _first_like('comment', comment.comment_identifier, liker.pk):
        return
    payload = push.build_activity_payload(
        PUSH_TYPE_NEW_LIKE, post, f"{liker.username} liked your comment", comment.body)
    _send(author, payload, push_source_type(PUSH_TYPE_NEW_LIKE, _source(author, liker)))


def push_follow_request(follow_request_id):
    """Tell a private account's owner someone asked to follow them (issue #604).

    The request is re-read by id: one cancelled, denied or approved before the
    job ran — or converted to a follow because the account went public — sends
    nothing. An owner who has gone public is skipped even while their backlog
    is still converting, since there is nothing left to approve. Once per
    requester per window, so request/cancel/request does not repeat it.
    """
    follow_request = (FollowRequest.objects.select_related('user_from', 'user_to')
                      .filter(pk=follow_request_id).first())
    if follow_request is None:
        return
    requester, owner = follow_request.user_from, follow_request.user_to
    if not owner.is_private:
        return
    if not _may_notify(owner, requester):
        return
    if not _first_follow(PUSH_TYPE_FOLLOW_REQUEST, requester.pk, owner.pk):
        return
    payload = push.build_follow_payload(
        PUSH_TYPE_FOLLOW_REQUEST, requester, f"{requester.username} asked to follow you",
        "Tap to approve or deny.")
    _send(owner, payload, push_source_type(PUSH_TYPE_FOLLOW_REQUEST, _source(owner, requester)))


def push_new_follower(follow_id):
    """Tell an account's owner someone started following them (issue #604).

    Only for an outright follow of a public account: an approved follow request
    was the owner's own doing, and a going-public backlog converting into
    follows would be a burst of pushes for something the owner just chose.
    The follow edge is re-read by id, so an unfollow before the job ran sends
    nothing, even if the two later follow again some other way; once per
    follower per window, so follow/unfollow/follow does not repeat it.
    """
    edge = UserFollow.objects.select_related('user_from', 'user_to').filter(pk=follow_id).first()
    if edge is None:
        return
    follower, followee = edge.user_from, edge.user_to
    if not _may_notify(followee, follower):
        return
    if not _first_follow(PUSH_TYPE_NEW_FOLLOWER, follower.pk, followee.pk):
        return
    payload = push.build_follow_payload(
        PUSH_TYPE_NEW_FOLLOWER, follower, f"{follower.username} started following you",
        "Tap to see their profile.")
    _send(followee, payload, push_source_type(PUSH_TYPE_NEW_FOLLOWER, _source(followee, follower)))


def push_follow_accepted(follow_id):
    """Tell a requester the private account they asked to follow accepted
    (issue #604).

    Only for an explicit approval: requests converted in bulk when an account
    goes public send nothing, as with push_new_follower. The follow edge the
    approval created is re-read by id, so a requester who unfollowed (or was
    blocked, which removes the edge) before the job ran hears nothing. The
    source is the category the requester asked for, now on their follow edge.
    Once per pair per window.
    """
    edge = UserFollow.objects.select_related('user_from', 'user_to').filter(pk=follow_id).first()
    if edge is None:
        return
    requester, owner = edge.user_from, edge.user_to
    if not _may_notify(requester, owner):
        return
    if not _first_follow(PUSH_TYPE_FOLLOW_ACCEPTED, owner.pk, requester.pk):
        return
    payload = push.build_follow_payload(
        PUSH_TYPE_FOLLOW_ACCEPTED, owner, f"{owner.username} accepted your follow request",
        "Tap to see their posts.")
    _send(requester, payload, push_source_type(PUSH_TYPE_FOLLOW_ACCEPTED, edge.category))
