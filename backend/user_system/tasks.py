"""Async post classification (issue #282).

make_post used to run the text/image AI cascades inline, which put minutes of
worst-case LLM latency on the request path and could surface as a 504. Now the
post is created hidden in a pending state and the cascade runs here instead:
either in an RQ worker fed by `enqueue_classification` (production, REDIS_URL
set) or eagerly in-process (dev/tests, no Redis).

The job is safe under at-least-once delivery: it only acts on posts still in
`pending_classification` and claims the row with `select_for_update` before
transitioning, so a redelivered or duplicate job is a no-op. Provider failures
(no usable score from any AI, unreachable S3) raise instead of rejecting, so
RQ retries them with backoff; when retries are exhausted the post simply stays
pending — fail closed, never publish unclassified content — and the
`sweep_classifications` command re-enqueues or alerts.
"""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .blurhash_utils import compute_blurhash_for_image_url
from .classifiers import image_classifier, text_classifier, interest_classifier, model_chain
from .classifiers.classifier_utils import ClassificationResult, get_available_apis
from .classifiers.prefilter import prefilter_text
from .constants import (
    CLASSIFICATION_MAX_ATTEMPTS, MOOD_PRESETS,
    HIDDEN_REASON_NONE, HIDDEN_REASON_CLASSIFIER,
    HIDDEN_REASON_PENDING_CLASSIFICATION, HIDDEN_REASON_CLASSIFIER_FINAL,
    PROFILE_IMAGE_STATUS_PENDING, PROFILE_IMAGE_STATUS_APPROVED,
    PROFILE_IMAGE_STATUS_REJECTED,
    MAX_INTEREST_TAGS_PER_POST, NON_CATEGORIZABLE_HIDDEN_REASONS,
    REVIEW_STATUS_PENDING, REVIEW_STATUS_CLEARED, REVIEW_STATUS_ESCALATED,
    REVIEW_STATUS_HIDDEN,
    IMAGE_REPLACEMENT_PENDING, IMAGE_REPLACEMENT_DIFFERENT, IMAGE_REPLACEMENT_REJECTED, IMAGE_REPLACEMENT_FAILED,
)
from .models import (
    Post, PositiveOnlySocialUser, InterestCategory, ModerationReview, FollowRequest, UserFollow,
    PostImageReplacement,
)
from .uncompressed_images import photo_can_be_replaced, replacement_shows_same_photo
from .visibility import same_age_band_users
from . import notifications, push
from .s3 import delete_image

# Module-level aliases so tests can patch the classifiers here, mirroring the
# `user_system.views.text_classifier_class` pattern.
image_classifier_class = image_classifier
text_classifier_class = text_classifier
interest_classifier_class = interest_classifier
# Aliased here for the same reason (patchable in tests) and so the (best-effort)
# BlurHash computation lives behind one name at its single call site.
compute_blurhash = compute_blurhash_for_image_url

logger = logging.getLogger(__name__)

# Shared, bounded thread pool so a post's text and image cascades run
# concurrently (latency is max(text, image), not their sum) without a traffic
# spike spawning unbounded threads. The work is I/O-bound (external AI APIs).
_CLASSIFICATION_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="classify")

# The job is enqueued by dotted path so the web process never needs to pickle
# a callable, and RQ retries provider failures with growing backoff.
CLASSIFY_JOB_PATH = 'user_system.tasks.classify_post'
CLASSIFY_PROFILE_PHOTO_JOB_PATH = 'user_system.tasks.classify_profile_photo'
CLASSIFY_IMAGE_REPLACEMENT_JOB_PATH = 'user_system.tasks.classify_image_replacement'
# Offline interest categorization (issues #446/#35). Best-effort topic tagging
# of an already-approved post, so — unlike classification — it carries no retry
# budget: a miss is harmless and the `categorize_posts` command re-runs it.
POST_CATEGORIZE_JOB_PATH = 'user_system.tasks.categorize_post'
# Report-triggered re-review of already-published content (issue #467). Carries
# the same retry budget as classification: a provider outage must not decide
# anything, so the job retries and the review escalates to a human if the
# budget runs out.
REPORT_REVIEW_JOB_PATH = 'user_system.tasks.review_reported_content'
# Turning a newly public account's pending follow requests into follows (issue
# #96). Background work so set_account_privacy returns promptly however large
# the backlog; retried like classification, and idempotent, so a rerun simply
# continues where an interrupted one stopped.
FOLLOW_REQUEST_CONVERSION_JOB_PATH = 'user_system.tasks.convert_follow_requests_job'
# Requests converted per round (one short transaction each).
FOLLOW_REQUEST_BULK_BATCH_SIZE = 500
# Rounds one job runs before handing the rest to a continuation job, so every
# job finishes well inside JOB_TIMEOUT_SECONDS however large the backlog.
FOLLOW_REQUEST_CHUNKS_PER_JOB = 20
RETRY_INTERVALS_SECONDS = [60, 300, 900]

# RQ kills jobs that exceed this. Worst case is two sequential cascades of
# three ~15s LLM calls plus an S3 fetch, so 5 minutes is comfortable headroom
# without letting a wedged job occupy the worker forever.
JOB_TIMEOUT_SECONDS = 300
# How long a replacement photo's claim lasts if its worker dies without giving it
# back: longer than any job can run, shorter than the sweep waits.
IMAGE_REPLACEMENT_CLAIM_SECONDS = JOB_TIMEOUT_SECONDS + 60


class ClassificationProviderError(Exception):
    """No provider could evaluate the content (infrastructure, not a verdict).

    Raised so RQ retries the job; the post stays pending (hidden) meanwhile.
    """


def _queue(name=None):
    # Imported lazily so simply importing this module (e.g. from views) never
    # requires rq/redis to be importable in environments that run eagerly.
    from redis import Redis
    from rq import Queue
    return Queue(
        name or settings.CLASSIFICATION_QUEUE_NAME,
        connection=Redis.from_url(os.environ['REDIS_URL']),
    )


def enqueue_classification(post_identifier):
    """Schedule async classification for a freshly created pending post.

    In eager mode (no Redis) the job runs inline; a failure is swallowed
    because the post is already safely hidden-pending and the sweep command
    will pick it up. In queue mode the enqueue is deferred to on_commit so the
    worker can never fetch the job before the Post row is visible to it.
    """
    post_identifier = str(post_identifier)
    if settings.CLASSIFICATION_EAGER:
        try:
            classify_post(post_identifier)
        except Exception:
            logger.exception("Eager classification failed for post %s; it stays pending.", post_identifier)
        return

    def _enqueue():
        from rq import Retry
        try:
            _queue().enqueue(
                CLASSIFY_JOB_PATH,
                post_identifier,
                retry=Retry(max=len(RETRY_INTERVALS_SECONDS), interval=RETRY_INTERVALS_SECONDS),
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except Exception:
            # The post is hidden-pending either way; the sweep re-enqueues it.
            logger.exception("Failed to enqueue classification for post %s; the sweep will retry it.", post_identifier)

    transaction.on_commit(_enqueue)


def enqueue_post_categorization(post_identifier):
    """Schedule offline interest categorization for an approved post.

    Mirrors enqueue_classification's eager/queue split, but best-effort: no
    Retry budget (a categorization miss is harmless; the `categorize_posts`
    command is the backstop) and eager failures are swallowed. In queue mode the
    enqueue is deferred to on_commit so the worker can't run before the post's
    approval transition is visible.
    """
    post_identifier = str(post_identifier)
    if settings.CLASSIFICATION_EAGER:
        try:
            categorize_post(post_identifier)
        except Exception:
            logger.exception("Eager categorization failed for post %s; a later sweep can retry it.", post_identifier)
        return

    def _enqueue():
        try:
            _queue().enqueue(POST_CATEGORIZE_JOB_PATH, post_identifier, job_timeout=JOB_TIMEOUT_SECONDS)
        except Exception:
            logger.exception("Failed to enqueue categorization for post %s; the categorize_posts command will retry it.",
                             post_identifier)

    transaction.on_commit(_enqueue)


def enqueue_follow_request_conversion(owner_id):
    """Schedule turning a newly public account's pending follow requests into
    follows (issue #96). Mirrors enqueue_classification's eager/queue split: in
    eager mode (no Redis) it runs inline, capped at the same number of chunks a
    queued job processes, leaving any remainder to the sweep; otherwise it is enqueued on_commit, so
    the worker sees the committed privacy change. A failure is logged and
    leaves the requests pending, which is harmless on a public account until
    sweep_classifications re-enqueues it."""
    owner_id = str(owner_id)
    if settings.CLASSIFICATION_EAGER:
        # Bounded like a queued job, so a huge backlog can't hold the request's
        # worker indefinitely; sweep_classifications picks up any remainder.
        try:
            convert_follow_requests(owner_id, max_rounds=FOLLOW_REQUEST_CHUNKS_PER_JOB)
        except Exception:
            logger.exception("Eager follow-request conversion failed for user %s; the sweep will retry it.",
                             owner_id)
        return

    def _enqueue():
        from rq import Retry
        try:
            _queue().enqueue(
                FOLLOW_REQUEST_CONVERSION_JOB_PATH,
                owner_id,
                retry=Retry(max=len(RETRY_INTERVALS_SECONDS), interval=RETRY_INTERVALS_SECONDS),
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except Exception:
            # Not lost: sweep_classifications re-enqueues any public account
            # that still has pending requests.
            logger.exception("Failed to enqueue follow-request conversion for user %s; the sweep will retry it.",
                             owner_id)

    transaction.on_commit(_enqueue)


def convert_follow_requests_job(owner_id):
    """RQ entry point: convert a bounded number of rounds, then enqueue a
    continuation if requests remain, so no single job's runtime grows with the
    backlog (and an exhausted job can't strand the rest)."""
    done, stalled = _convert_follow_requests(owner_id, max_rounds=FOLLOW_REQUEST_CHUNKS_PER_JOB)
    # A stalled run (every remaining requester's row busy) isn't continued at
    # once, which could spin; sweep_classifications retries it later.
    if not done and not stalled:
        enqueue_follow_request_conversion(owner_id)


def convert_follow_requests(owner_id, max_rounds=None):
    """Turn every pending request to `owner` into the follow edge it asked for
    (issue #96), one bounded chunk per committed transaction: each round locks
    the owner, reads at most FOLLOW_REQUEST_BULK_BATCH_SIZE requests,
    bulk-creates their follows and deletes them. Memory stays flat and no single
    transaction (or hold on the owner's row) grows with the backlog. If the
    owner goes private again part-way through, the rest stay pending, which is
    exactly right for a private account. ignore_conflicts keeps an edge that
    already exists, just as _approve_follow_request's get_or_create does.

    Only requesters still in the owner's age band are approved (issue #329): a
    requester can verify into the other band after asking, and approving them
    one at a time is already refused. Each chunk's requesters are row-locked
    before their band is read, so a verification can't move one across between
    the check and the insert; a requester whose row is busy right now (SKIP
    LOCKED — the owner is already locked, so waiting could deadlock) is left
    pending for a later round, continuation or sweep rather than decided now.
    Every request whose requester was locked is deleted, followed or not: the
    cross-band ones are hidden from the owner's list and could never be
    approved, and the account is public now, so anyone dropped can just follow.

    `max_rounds` caps the chunks processed; returns True when nothing is left to
    convert (or the owner is gone or private again), False if requests remain —
    because the cap was hit, or because every requester left in a chunk was
    busy."""
    done, _ = _convert_follow_requests(owner_id, max_rounds)
    return done


def _lock_free_requesters(requester_ids):
    """Row-lock whichever of these accounts aren't locked by someone else right
    now (SKIP LOCKED), returning their ids; the busy ones are left out."""
    return set(
        PositiveOnlySocialUser.objects.select_for_update(no_key=True, skip_locked=True)
        .filter(pk__in=requester_ids).order_by('pk').values_list('pk', flat=True)
    )


def _convert_follow_requests(owner_id, max_rounds=None):
    """convert_follow_requests, also reporting whether it stopped because a
    whole chunk's requesters were busy (no progress possible right now)."""
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        with transaction.atomic():
            locked_owner = PositiveOnlySocialUser.objects.select_for_update(no_key=True).filter(pk=owner_id).first()
            if locked_owner is None:
                return True, False  # account deleted since; its requests cascaded away
            if locked_owner.is_private:
                return True, False
            chunk = list(
                FollowRequest.objects.filter(user_to=locked_owner).order_by('pk')
                .values_list('pk', 'user_from_id', 'category')[:FOLLOW_REQUEST_BULK_BATCH_SIZE]
            )
            if not chunk:
                return True, False
            requester_ids = [requester_id for _, requester_id, _ in chunk]
            locked_ids = _lock_free_requesters(requester_ids)
            if not locked_ids:
                # Every requester in the chunk is busy: the same chunk would be
                # read again, so stop and let a later run pick it up.
                return False, True
            eligible = set(
                same_age_band_users(PositiveOnlySocialUser.objects.filter(pk__in=locked_ids), locked_owner)
                .values_list('pk', flat=True)
            )
            UserFollow.objects.bulk_create(
                [UserFollow(user_from_id=requester_id, user_to=locked_owner, category=category)
                 for _, requester_id, category in chunk if requester_id in eligible],
                ignore_conflicts=True,
            )
            # A busy requester's request stays pending for a later run.
            FollowRequest.objects.filter(
                pk__in=[pk for pk, requester_id, _ in chunk if requester_id in locked_ids]).delete()
    # Out of rounds: done only if nothing is left.
    return not FollowRequest.objects.filter(user_to_id=owner_id).exists(), False


def categorize_post(post_identifier):
    """Assign interest buckets to one approved post (issues #446/#35).

    Best-effort and idempotent: runs the interest categorizer over the caption
    and image, unions/caps the results, and replaces the post's
    interest_categories — except that an empty result never clears existing
    buckets, since the categorizer cannot distinguish "matches nothing" from
    "could not run" (see below). A post that never passed classification
    (pending or rejected) is skipped — there is nothing to surface. The
    categorizer helpers never raise, so this only fails on a DB error, which
    RQ/the command treats as a retryable miss.
    """
    post_identifier = str(post_identifier)
    try:
        post = Post.objects.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.info("categorize_post: post %s no longer exists; nothing to do.", post_identifier)
        return
    if post.hidden_reason in NON_CATEGORIZABLE_HIDDEN_REASONS:
        logger.info("categorize_post: post %s is not approved (%s); skipping categorization.",
                    post_identifier, post.hidden_reason)
        return

    text_slugs = interest_classifier_class.categorize_text_interests(post.caption or "")
    image_slugs = (interest_classifier_class.categorize_image_interests(post.image_url)
                   if post.image_url else [])

    # Union in text-first order, capped — a post gets a handful of "what this is
    # about" buckets, not an exhaustive labeling. The order decides *which*
    # buckets survive the cap (caption beats image); it carries no meaning once
    # stored, since interest_categories is an unordered M2M.
    slugs = []
    for slug in list(text_slugs) + list(image_slugs):
        if slug not in slugs:
            slugs.append(slug)
        if len(slugs) >= MAX_INTEREST_TAGS_PER_POST:
            break

    if not slugs:
        # The categorizer is best-effort: it returns nothing both when the
        # content genuinely matches no bucket AND when it could not run at all
        # (no provider configured, provider down, unparseable reply). Those are
        # indistinguishable here, so never let an empty result *clear* tags a
        # previous run found — a redelivered job during an outage would
        # otherwise silently strip a post's buckets and degrade its feed
        # weighting. Leaving them is the safe reading of an empty result, and
        # for a post with no tags this is a no-op either way.
        logger.info("categorize_post: post %s produced no interest buckets; "
                    "leaving any existing ones untouched.", post_identifier)
        return

    # Re-order the fetched rows back into slug order (the queryset returns them
    # in the model's default ordering, by name) so the log below reports them by
    # priority rather than alphabetically.
    by_slug = {c.slug: c for c in InterestCategory.objects.filter(slug__in=slugs)}
    categories = [by_slug[s] for s in slugs if s in by_slug]
    with transaction.atomic():
        # The caption may have been edited while the categorizer ran (issue
        # #462). These buckets describe the caption read above, and the edit
        # queued its own run for the new one — so if this run finishes last it
        # must not overwrite that one's result. edit_post writes the caption
        # under this same row lock.
        current = Post.objects.select_for_update(no_key=True).filter(pk=post.pk, caption=post.caption).first()
        if current is None:
            logger.info("categorize_post: post %s changed or vanished while categorizing; "
                        "discarding the stale buckets.", post_identifier)
            return
        current.interest_categories.set(categories)
    logger.info("categorize_post: post %s tagged with interests %s",
                post_identifier, [c.slug for c in categories])


def _blocked_parts(text_result, image_result):
    """User-facing phrases for what was rejected, mirroring the wording the old
    synchronous make_post response used."""
    parts = []
    if not text_result:
        parts.append(f"your caption {text_result.public_reason()}")
    if not image_result:
        parts.append(f"your image {image_result.public_reason()}")
    return parts


def _notify_author_of_rejection(post, text_result, image_result, final):
    """Email the author that their post was rejected (appealable or final).

    This rides the one-time pending -> rejected transition, so it fires exactly
    once per post. Best-effort like the ban email: a mail failure is logged and
    swallowed, and never blocks recording the classification outcome. There is
    deliberately no email on approval — the post simply appears.
    """
    if not post.author.email:
        return
    what = ' and '.join(_blocked_parts(text_result, image_result))
    if final:
        outcome = ("The decision is final and cannot be appealed, and the post "
                   "has been removed.")
    else:
        outcome = ("The post is hidden for now, but you can appeal the decision "
                   f"from the app or at {settings.FRONTEND_BASE_URL}.")
    body = (
        "Your recent post did not pass automated review because "
        f"{what}. {outcome}"
    )
    try:
        send_mail(
            "Your post was not approved",
            body,
            settings.EMAIL_HOST_USER,
            [post.author.email],
        )
    except Exception:
        logger.exception("Failed to send rejection email for post %s", post.post_identifier)


def _push_author_of_rejection(post, final):
    """Fire a best-effort native push that the author's post was rejected.

    Rides the same one-time pending -> rejected transition as the rejection
    email, so it notifies exactly once per post. Push is a nudge, never the
    source of truth (#282 in-app reconciliation is), so a failure — no device
    registered, provider down, permission denied — is logged and swallowed and
    never blocks recording the outcome. There is deliberately no push on
    approval; the post simply appears.
    """
    try:
        payload = push.build_rejection_payload(post, final)
        push.send_push(post.author, payload, push.PUSH_TYPE_POST_REJECTED)
    except Exception:
        logger.exception("Failed to send rejection push for post %s", post.post_identifier)


def _record_unfinished_round(target, results, available):
    """Persist which tiers a round that reached no verdict consulted.

    A provider failure raises so RQ retries, and the retry must not simply
    replay the same order: the tiers this round did consult go on the record
    now (issue #511) so the next round starts elsewhere. (When only one of a
    post's two cascades failed, the other's decider is recorded too — it did
    judge the content.) The fold happens on the row re-read under lock, not on
    the instance the round was planned from: a duplicate delivery or a
    concurrent re-review may have recorded its own round while this one's
    cascades were running, and writing pre-cascade lists back would erase it.
    Deliberately not gated on the pending/review state — the lists describe the
    content regardless of what happened to it meanwhile; a row that is gone is
    simply nothing to record.
    """
    with transaction.atomic():
        current = type(target).objects.select_for_update().filter(pk=target.pk).first()
        if current is None:
            return
        model_chain.apply_round(current, results, available)
        current.save(update_fields=model_chain.CHAIN_FIELDS)


def classify_post(post_identifier):
    """RQ job: classify one pending post and record the outcome.

    Transitions (one-way): pending_classification -> visible, or
    -> classifier (hidden, appealable), or -> classifier_final (tombstone,
    image deleted). Any post not in pending_classification — already resolved,
    or deleted by its author while queued — is left alone, which is the whole
    idempotency story for at-least-once delivery.
    """
    try:
        post = Post.objects.get(post_identifier=post_identifier)
    except Post.DoesNotExist:
        logger.info("classify_post: post %s no longer exists; nothing to do.", post_identifier)
        return
    if post.hidden_reason != HIDDEN_REASON_PENDING_CLASSIFICATION:
        logger.info("classify_post: post %s already resolved (%s); nothing to do.",
                    post_identifier, post.hidden_reason)
        return

    # Hard cap on the retry budget: once it is spent, return successfully
    # (no raise) so RQ stops retrying, do no further (billable) provider
    # work, and leave the post hidden-pending — the fail-closed terminal
    # state the sweep alerts on.
    if post.classification_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
        logger.error(
            "classify_post: post %s has exhausted its %d classification attempts; "
            "leaving it pending (fail closed) and dropping the job.",
            post_identifier, post.classification_attempts)
        return

    # Count the attempt before doing the (fallible) external work, so the
    # sweep's alerting sees every try including ones that raised. The pending
    # filter makes the re-check and the increment one atomic UPDATE: a
    # duplicate delivery that lost the race neither burns retry budget nor
    # runs the (billable) cascades below. updated_time is bumped explicitly
    # (queryset updates skip auto_now) so the sweep can tell "no recent
    # classification activity" apart from merely "created a while ago".
    still_pending = Post.objects.filter(
        pk=post.pk, hidden_reason=HIDDEN_REASON_PENDING_CLASSIFICATION,
    ).update(classification_attempts=F('classification_attempts') + 1,
             updated_time=timezone.now())
    if not still_pending:
        logger.info("classify_post: post %s was resolved concurrently; nothing to do.", post_identifier)
        return

    # Which tier gets the first look this round (issue #511): on a fresh post
    # the normal cheapest-first order, on a retry an order that starts past
    # the tiers the earlier attempt already consulted. One order for both
    # cascades, so the same tier opens on the caption and the image.
    available = get_available_apis()
    order = model_chain.plan_round(post, available)

    # The cascades run outside any DB transaction/lock: they can take minutes
    # in the worst case and must never pin a row lock while they do.
    text_future = _CLASSIFICATION_EXECUTOR.submit(
        text_classifier_class.is_text_positive, post.caption, available_apis=order)
    image_future = (_CLASSIFICATION_EXECUTOR.submit(
        image_classifier_class.is_image_positive, post.image_url, available_apis=order)
        if post.image_url else None)
    text_result = text_future.result()
    # A text-only post has no image to classify; visibility depends solely on
    # the text result.
    image_result = image_future.result() if image_future else ClassificationResult(allowed=True)

    if text_result.provider_failure or image_result.provider_failure:
        # Not a verdict on the content: fail closed (stay pending) and let RQ
        # retry with backoff — from a different tier than this attempt led with.
        _record_unfinished_round(post, [text_result, image_result], available)
        raise ClassificationProviderError(
            f"Providers unavailable while classifying post {post_identifier} "
            f"(text failure={text_result.provider_failure}, image failure={image_result.provider_failure})")

    allowed = bool(text_result) and bool(image_result)
    text_final = not text_result and not text_result.appealable
    image_final = not image_result and not image_result.appealable
    final = text_final or image_final
    # The recorded machine-readable code comes from the decisive rejection:
    # a final rejection outranks an appealable one (a final image rejection is
    # what actually sank a post whose caption was merely appealable), and when
    # both sides carry the same finality, text takes precedence — both rules
    # matching the old synchronous responses.
    if final:
        reason_result = text_result if text_final else image_result
    else:
        reason_result = text_result if not text_result else image_result

    # Best-effort BlurHash placeholder for the image (issue #387), computed off
    # the request path here in the worker. Done before the transaction so the
    # (slow) S3 fetch + encode never pins the row lock, and skipped for final
    # rejections (their image is deleted below, so a placeholder is pointless).
    image_blurhash = (compute_blurhash(post.image_url)
                      if post.image_url and not final else None)

    image_url_to_delete = None
    with transaction.atomic():
        # Re-claim the row under lock so a concurrent duplicate delivery
        # cannot apply the transition (and its side effects) twice.
        claimed = Post.objects.select_for_update().filter(
            pk=post.pk, hidden_reason=HIDDEN_REASON_PENDING_CLASSIFICATION).first()
        if claimed is None:
            logger.info("classify_post: post %s was resolved concurrently; nothing to do.", post_identifier)
            return
        # Record which tiers judged the post and which settled it, so a later
        # re-review (issue #511) leads with a different one. Folded into the
        # locked row, so a duplicate delivery's bookkeeping is merged, not lost.
        model_chain.apply_round(claimed, [text_result, image_result], available,
                                decisive=None if allowed else reason_result)
        if allowed:
            claimed.hidden = False
            claimed.hidden_reason = HIDDEN_REASON_NONE
            # Explicitly cleared (it is in update_fields below) so a stale
            # value — e.g. a manual admin edit — can never survive an approval
            # and leak into the author-visible status payloads.
            claimed.classification_reason_code = None
            claimed.image_blurhash = image_blurhash
        elif final:
            # Terminal rejection: keep the row as a tombstone (so the author's
            # client can reconcile the outcome) but strip the image reference;
            # the S3 object is deleted below, after the transition commits.
            claimed.hidden = True
            claimed.hidden_reason = HIDDEN_REASON_CLASSIFIER_FINAL
            claimed.classification_reason_code = reason_result.public_reason_code()
            image_url_to_delete = claimed.image_url
            claimed.image_url = None
            claimed.image_blurhash = None
        else:
            claimed.hidden = True
            claimed.hidden_reason = HIDDEN_REASON_CLASSIFIER
            claimed.classification_reason_code = reason_result.public_reason_code()
            # Kept even while hidden: an appeal can un-hide this post later
            # (without re-running classification), and the placeholder should be
            # ready when it does.
            claimed.image_blurhash = image_blurhash
        claimed.save(update_fields=['hidden', 'hidden_reason', 'classification_reason_code',
                                    'image_url', 'image_blurhash', *model_chain.CHAIN_FIELDS])

    # Side effects only after the one-time transition has committed, so they
    # can neither fire twice nor fire for a rolled-back transition.
    if allowed:
        logger.info("classify_post: post %s approved and visible.", post_identifier)
        # Now that the post is public, tag it with interest buckets for feed
        # weighting (issues #446/#35). Best-effort and off the approval's
        # critical path: enqueue_post_categorization swallows eager failures and
        # carries no retry budget, so a categorization hiccup never disturbs the
        # (already committed) approval.
        enqueue_post_categorization(post_identifier)
        # Tell the author's followers (issue #444). Rides the same one-time
        # pending -> visible transition, so each follower hears about a post
        # once; best-effort and queued, so it never touches the approval.
        notifications.notify_new_post(post_identifier)
        # And anyone the caption tags with @username (issue #635).
        notifications.notify_post_mentions(claimed)
        return
    logger.info("classify_post: post %s rejected (final=%s, reason=%s).",
                post_identifier, final, reason_result.public_reason_code())
    _notify_author_of_rejection(claimed, text_result, image_result, final)
    _push_author_of_rejection(claimed, final)
    if image_url_to_delete:
        # Best-effort: delete_image never raises, and cleanup_orphan_images is
        # the backstop for a missed delete (the row no longer references the
        # key, so the sweeper reclaims it after its grace window).
        delete_image(image_url_to_delete)


def enqueue_image_replacement(post_identifier):
    """Schedule the check of an original that should replace a post's photo
    (issue #651). Mirrors enqueue_classification; the sweep retries a failure."""
    post_identifier = str(post_identifier)
    if settings.CLASSIFICATION_EAGER:
        try:
            classify_image_replacement(post_identifier)
        except Exception:
            logger.exception("Eager check of the new photo for post %s failed; it stays pending.", post_identifier)
        return

    def _enqueue():
        from rq import Retry
        try:
            _queue().enqueue(
                CLASSIFY_IMAGE_REPLACEMENT_JOB_PATH,
                post_identifier,
                retry=Retry(max=len(RETRY_INTERVALS_SECONDS), interval=RETRY_INTERVALS_SECONDS),
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to enqueue the new photo check for post %s; the sweep will retry it.",
                             post_identifier)

    transaction.on_commit(_enqueue)


def classify_image_replacement(post_identifier):
    """RQ job: check a pending original and, if it passes, make it the post's
    photo (issue #651).

    It must show the photo the post already has, and the image cascade must
    allow it. That runs even when the hash matches: for a compressed post the
    hash is only what the author's client claimed. Until both have passed, and
    if either fails, the post is untouched.

    Safe under at-least-once delivery: one job at a time claims the replacement,
    and every write filters on the pending image, so a duplicate, or a job
    outlived by a newer attempt, does nothing.
    """
    replacement = PostImageReplacement.objects.select_related('post').filter(
        post_id=post_identifier, status=IMAGE_REPLACEMENT_PENDING).first()
    if replacement is None:
        logger.info("classify_image_replacement: nothing pending for post %s.", post_identifier)
        return
    pending = PostImageReplacement.objects.filter(
        pk=replacement.pk, status=IMAGE_REPLACEMENT_PENDING, image_url=replacement.image_url)
    now = timezone.now()
    if not pending.filter(Q(claimed_until=None) | Q(claimed_until__lte=now)).update(
            claimed_until=now + timedelta(seconds=IMAGE_REPLACEMENT_CLAIM_SECONDS),
            attempts=F('attempts') + 1, updated_time=now):
        logger.info("classify_image_replacement: post %s is being handled elsewhere.", post_identifier)
        return
    try:
        _check_claimed_replacement(replacement, pending)
    except BaseException:
        # Including RQ's timeout: the retry must be able to claim it again.
        pending.update(claimed_until=None)
        raise


def _check_claimed_replacement(replacement, pending):
    """The checks and the swap itself, for the job holding the claim. `pending`
    matches the replacement only while it is still the one being checked."""
    post, new_url = replacement.post, replacement.image_url
    post_identifier = post.pk

    def drop(status, reason_code=None):
        logger.info("classify_image_replacement: post %s keeps its photo (%s).", post_identifier, status)
        if pending.update(status=status, reason_code=reason_code, image_url=None, updated_time=timezone.now()):
            delete_image(new_url)

    # Unlike a new post, there is a photo to fall back on, so running out of
    # attempts frees the slot and lets the author try again.
    if pending.filter(attempts__gt=CLASSIFICATION_MAX_ATTEMPTS).exists():
        logger.error("classify_image_replacement: post %s has exhausted its %d attempts.",
                     post_identifier, CLASSIFICATION_MAX_ATTEMPTS)
        drop(IMAGE_REPLACEMENT_FAILED)
        return
    if not photo_can_be_replaced(post):
        drop(IMAGE_REPLACEMENT_FAILED)
        return

    if not replacement_shows_same_photo(replacement):
        drop(IMAGE_REPLACEMENT_DIFFERENT)
        return
    available = get_available_apis()
    result = image_classifier_class.is_image_positive(
        new_url, available_apis=model_chain.plan_round(post, available))
    if result.provider_failure:
        _record_unfinished_round(post, [result], available)
        raise ClassificationProviderError(f"Providers unavailable while checking the new photo of post {post_identifier}")
    if not result:
        drop(IMAGE_REPLACEMENT_REJECTED, result.public_reason_code())
        return

    # The old placeholder still fits, as it is the same photo.
    blurhash = compute_blurhash(new_url) or post.image_blurhash
    with transaction.atomic():
        # Post, author, replacement: the order the view locks them in. The
        # post's row is also what every report review locks. The author's is what
        # counting slots locks: the slot moves from the replacement to the post
        # here, and a count taken in between would miss it.
        locked = Post.objects.select_for_update(no_key=True).filter(pk=post.pk).first()
        PositiveOnlySocialUser.objects.select_for_update(no_key=True).filter(pk=post.author_id).first()
        if locked is None or pending.select_for_update().first() is None:
            logger.info("classify_image_replacement: post %s changed meanwhile; nothing to do.", post_identifier)
            return
        # The photo that was compared must still be the one being replaced.
        swapped = photo_can_be_replaced(locked) and locked.image_url == post.image_url
        if swapped:
            locked.image_url = new_url
            locked.image_sha256 = replacement.image_sha256
            locked.is_uncompressed = True
            locked.image_blurhash = blurhash
            model_chain.apply_round(locked, [result], available)
            locked.save(update_fields=['image_url', 'image_sha256', 'is_uncompressed', 'image_blurhash',
                                       'updated_time', *model_chain.CHAIN_FIELDS])
            pending.delete()
    if not swapped:
        drop(IMAGE_REPLACEMENT_FAILED)
        return
    logger.info("classify_image_replacement: post %s now shows the original.", post_identifier)
    # The old photo is left to cleanup_orphan_images, which checks what else uses
    # it: an older post can share its upload with another post or an avatar.


def _notify_author_of_review_hide(post, text_result, image_result):
    """Email the author that a reported post was hidden by the automated re-review.

    Deliberately says nothing about who reported it or how many did: reports
    trigger a look at the content, they never decide the outcome, and telling
    authors otherwise would advertise mass-reporting as a weapon. Best-effort
    like every other moderation email — a mail failure is logged and swallowed.
    """
    if not post.author.email:
        return
    what = ' and '.join(_blocked_parts(text_result, image_result))
    body = (
        "A post of yours was re-checked against our content guidelines and did "
        f"not pass because {what}. The post is hidden for now, but you can "
        f"appeal the decision from the app or at {settings.FRONTEND_BASE_URL}."
    )
    try:
        send_mail(
            "Your post was hidden after a review",
            body,
            settings.EMAIL_HOST_USER,
            [post.author.email],
        )
    except Exception:
        logger.exception("Failed to send review-hide email for post %s", post.post_identifier)


def enqueue_report_review(review_identifier):
    """Schedule the automated re-review of freshly reported content (issue #467).

    Mirrors enqueue_classification: inline in eager mode (dev/tests), otherwise
    queued on_commit so the worker cannot fetch the job before the review row is
    visible to it. An eager failure is swallowed — the review simply stays
    pending, and nothing about the content changes until a verdict exists.
    """
    review_identifier = str(review_identifier)
    if settings.CLASSIFICATION_EAGER:
        try:
            review_reported_content(review_identifier)
        except Exception:
            logger.exception("Eager report review failed for review %s; it stays pending.", review_identifier)
        return

    def _enqueue():
        from rq import Retry
        try:
            _queue().enqueue(
                REPORT_REVIEW_JOB_PATH,
                review_identifier,
                retry=Retry(max=len(RETRY_INTERVALS_SECONDS), interval=RETRY_INTERVALS_SECONDS),
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to enqueue report review %s; it stays pending for a moderator.",
                             review_identifier)

    transaction.on_commit(_enqueue)


def _review_content_results(target, is_post, order):
    """Run the moderation cascades over reported content and return
    (text_result, image_result).

    The content and nothing else is classified: the report count, the reporters'
    identities and the reasons they typed are never passed to a model. That is
    what makes the verdict unspammable — and it also keeps reporter-authored
    text out of a prompt, so a report cannot be written to steer the answer.
    `order` is this round's cascade order (issue #511), shared by both cascades.
    """
    text = (target.caption if is_post else target.body) or ''
    image_url = target.image_url if is_post else None

    if text:
        # The zero-cost local list check first, exactly as make_post runs it —
        # the word lists grow over time, so content published before an addition
        # is caught here without spending a provider call.
        prefiltered = prefilter_text(text)
        if not prefiltered:
            return prefiltered, ClassificationResult(allowed=True)

    text_future = (_CLASSIFICATION_EXECUTOR.submit(
        text_classifier_class.is_text_positive, text, available_apis=order)
        if text else None)
    image_future = (_CLASSIFICATION_EXECUTOR.submit(
        image_classifier_class.is_image_positive, image_url, available_apis=order)
        if image_url else None)
    text_result = text_future.result() if text_future else ClassificationResult(allowed=True)
    image_result = image_future.result() if image_future else ClassificationResult(allowed=True)
    return text_result, image_result


def review_reported_content(review_identifier):
    """RQ job: re-examine one reported post, comment or account and record the outcome.

    (An account — issue #602 — branches off once its attempt is claimed; see
    _finish_account_review. What follows describes posts and comments.)

    Transitions out of `pending` (one-way): `hidden` when the cascades reject the
    content, or `cleared` when they do not — and `escalated` when no verdict can
    be reached, so an outage sends the case to a human instead of hiding
    anything. A rejection here is always recorded as an APPEALABLE classifier
    hide, even when the cascade's verdict was a final one: this content was
    already published under an earlier verdict, so its author gets a route back.

    Only acts on a review still in `pending` and claims the row before
    transitioning, so a redelivered or duplicate job is a no-op (the same
    idempotency story as classify_post). Provider failures raise so RQ retries
    with backoff; the content stays visible meanwhile — reports must never fail
    closed, or an outage would hand reporters the takedown power this whole
    design removes.
    """
    review = ModerationReview.objects.filter(review_identifier=review_identifier).first()
    if review is None:
        logger.info("review_reported_content: review %s no longer exists; nothing to do.", review_identifier)
        return
    if review.status != REVIEW_STATUS_PENDING:
        logger.info("review_reported_content: review %s already resolved (%s); nothing to do.",
                    review_identifier, review.status)
        return

    target = review.target
    is_post = review.post_id is not None
    is_account = review.account_id is not None
    if not is_account and target.hidden:
        # Already hidden (classifier, or a moderator) — there is nothing for the
        # re-review to decide, and its reason must not be overwritten.
        ModerationReview.objects.filter(pk=review.pk, status=REVIEW_STATUS_PENDING).update(
            status=REVIEW_STATUS_HIDDEN, reviewed_time=timezone.now(), updated=timezone.now(),
            resolution_note=f"Already hidden ({target.hidden_reason or 'unspecified'}) when the review ran")
        logger.info("review_reported_content: review %s targets already-hidden content; closing it.",
                    review_identifier)
        return

    if review.review_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
        # The retry budget is spent and no verdict was reached. Escalate rather
        # than retry or hide: a human decides what an unreachable provider could
        # not. Returning successfully stops RQ retrying.
        ModerationReview.objects.filter(pk=review.pk, status=REVIEW_STATUS_PENDING).update(
            status=REVIEW_STATUS_ESCALATED, updated=timezone.now(),
            resolution_note="Automated review could not reach a verdict; escalated for a moderator")
        logger.error("review_reported_content: review %s exhausted its %d attempts; escalating to a moderator.",
                     review_identifier, review.review_attempts)
        return

    # Claim the attempt before doing the fallible (and billable) external work.
    #
    # This is a compare-and-swap, not just a still-pending check: the WHERE pins
    # the attempt count this job read, and the SET writes the successor
    # explicitly rather than as F('review_attempts') + 1. That matters because a
    # bare status=pending guard does NOT serialize duplicate deliveries — two
    # jobs that both read the row before either resolves it would both match it
    # and both run the cascades, since the row lock only orders the UPDATEs, it
    # never makes one of them fail. With the count pinned, the loser
    # re-evaluates its WHERE against the winner's committed row, matches
    # nothing, and drops out here.
    #
    # What this does not buy is a lease: a delivery that arrives *after* the
    # winner claimed — reading the already-incremented count — claims the next
    # attempt and runs its own cascade. Holding that off needs a locked_at lease
    # with an expiry, and a stuck-lease state for the sweep to reconcile, which
    # is not worth it here: the cost of that rarer overlap is duplicate provider
    # spend, never a duplicate outcome (the select_for_update claim below admits
    # exactly one verdict), and the `updated` bump this UPDATE performs already
    # keeps the sweep from re-enqueueing a review that was claimed recently.
    claimed_attempt = review.review_attempts
    claimed = ModerationReview.objects.filter(
        pk=review.pk, status=REVIEW_STATUS_PENDING, review_attempts=claimed_attempt,
    ).update(review_attempts=claimed_attempt + 1, updated=timezone.now())
    if not claimed:
        logger.info("review_reported_content: review %s was claimed or resolved concurrently; nothing to do.",
                    review_identifier)
        return

    if is_account:
        _finish_account_review(review, target)
        return

    # The point of a re-review is a second opinion, so this round leads with a
    # tier that has not yet judged this content (issue #511) — the one that
    # approved it at creation comes last, as a fallback only.
    available = get_available_apis()
    order = model_chain.plan_round(target, available)

    # The cascades run outside any transaction/lock: they can take minutes.
    text_result, image_result = _review_content_results(target, is_post, order)

    if text_result.provider_failure or image_result.provider_failure:
        # Not a verdict on the content: leave the content visible and let RQ
        # retry with backoff, leading with yet another tier.
        _record_unfinished_round(target, [text_result, image_result], available)
        raise ClassificationProviderError(
            f"Providers unavailable while reviewing reported content for review {review_identifier} "
            f"(text failure={text_result.provider_failure}, image failure={image_result.provider_failure})")

    allowed = bool(text_result) and bool(image_result)
    # The decisive rejection, by the same rules as classify_post: a final
    # rejection outranks an appealable one, then text takes precedence. It
    # supplies the recorded reason code and the model chain's final determiner.
    text_final = not text_result and not text_result.appealable
    image_final = not image_result and not image_result.appealable
    if text_final or image_final:
        reason_result = text_result if text_final else image_result
    else:
        reason_result = text_result if not text_result else image_result
    now = timezone.now()

    with transaction.atomic():
        # Content row first, then the review row — the lock order every review
        # transition and caption/comment edit shares (see
        # moderation.lock_reviewed_content), so this cannot deadlock with them.
        locked_target = type(target).objects.select_for_update(no_key=True).filter(pk=target.pk).first()
        # Re-claim the row under lock so a concurrent duplicate delivery cannot
        # apply the transition (and its side effects) twice.
        claimed = ModerationReview.objects.select_for_update().filter(
            pk=review.pk, status=REVIEW_STATUS_PENDING).first()
        if claimed is None or locked_target is None:
            logger.info("review_reported_content: review %s was resolved concurrently; nothing to do.",
                        review_identifier)
            return
        # Re-read the target inside the lock, because the pre-cascade check that
        # it was visible is minutes stale by now: a moderator (or any other hide
        # path) can have hidden it while the providers were being consulted. The
        # verdict computed against a since-hidden target is moot, and applying it
        # would overwrite whatever reason actually hid it — the same invariant
        # the pre-cascade check enforces, which must hold here too. Overwriting a
        # classifier_final reason would be worse than untidy: it would make a
        # terminal, image-deleted tombstone look appealable again. Locked, so
        # the model-chain fold below merges with — rather than overwrites —
        # anything a concurrent round of this content recorded meanwhile.
        target = locked_target
        if target.hidden:
            claimed.status = REVIEW_STATUS_HIDDEN
            claimed.reviewed_time = now
            claimed.resolution_note = (
                f"Already hidden ({target.hidden_reason or 'unspecified'}) "
                "by the time the review finished")
            claimed.save(update_fields=['status', 'reviewed_time', 'resolution_note', 'updated'])
            logger.info("review_reported_content: review %s found its %s already hidden (%s); "
                        "leaving that decision alone.",
                        review_identifier, claimed.target_kind, target.hidden_reason or 'unspecified')
            return
        # Extend the content's model chain with this round's deciders, so any
        # further round leads with a tier that has still not judged it.
        model_chain.apply_round(target, [text_result, image_result], available,
                                decisive=None if allowed else reason_result)
        target_fields = list(model_chain.CHAIN_FIELDS)
        if allowed:
            claimed.status = REVIEW_STATUS_CLEARED
            # Reports counted from here decide whether a human takes a look, so
            # the ones this review already accounted for cannot escalate it too.
            claimed.restart_escalation_count()
        else:
            claimed.status = REVIEW_STATUS_HIDDEN
            target.hidden = True
            target.hidden_reason = HIDDEN_REASON_CLASSIFIER
            target_fields += ['hidden', 'hidden_reason']
            if is_post:
                target.classification_reason_code = reason_result.public_reason_code()
                target_fields.append('classification_reason_code')
        target.save(update_fields=target_fields)
        claimed.reviewed_time = now
        claimed.save(update_fields=['status', 'reports_at_last_review', 'escalation_counted_since',
                                    'reviewed_time', 'updated'])

    # Side effects only after the one-time transition has committed.
    if allowed:
        logger.info("review_reported_content: review %s cleared; the %s stays visible.",
                    review_identifier, claimed.target_kind)
        return
    logger.info("review_reported_content: review %s hid the %s (reason=%s).",
                review_identifier, claimed.target_kind, reason_result.public_reason_code())
    if is_post:
        # Comments are hidden silently, as they always have been; only posts
        # carry an author-facing moderation lifecycle (email + push + appeal).
        _notify_author_of_review_hide(target, text_result, image_result)
        _push_author_of_rejection(target, final=False)


def _classify_text_for_review(text, order):
    """One text through the re-review's text cascade: the local word-list
    pre-filter first (free, and the lists grow over time), then the models."""
    prefiltered = prefilter_text(text)
    if not prefiltered:
        return prefiltered
    return text_classifier_class.is_text_positive(text, available_apis=order)


def _review_account_results(account, order):
    """Run the moderation cascades over what a reported account shows everyone
    (issue #602) and return (username_result, bio_result, mood_result,
    photo_result).

    As for posts and comments, the profile alone is classified — never the
    report count or the reporters' words. The parts are judged separately,
    because what a failing verdict does differs by part. A mood (issue #628)
    that is one of MOOD_PRESETS is fixed text we wrote, so only a free-form
    one is sent through the cascade.
    """
    allowed = ClassificationResult(allowed=True)
    username_future = _CLASSIFICATION_EXECUTOR.submit(
        _classify_text_for_review, account.username, order)
    bio_future = (_CLASSIFICATION_EXECUTOR.submit(_classify_text_for_review, account.bio, order)
                  if account.bio else None)
    mood_future = (_CLASSIFICATION_EXECUTOR.submit(_classify_text_for_review, account.mood, order)
                   if account.mood and account.mood not in MOOD_PRESETS else None)
    photo_future = (_CLASSIFICATION_EXECUTOR.submit(
        image_classifier_class.is_image_positive, account.profile_image_url, available_apis=order)
        if account.profile_image_url else None)
    return (username_future.result(),
            bio_future.result() if bio_future else allowed,
            mood_future.result() if mood_future else allowed,
            photo_future.result() if photo_future else allowed)


def _finish_account_review(review, account):
    """The account half of review_reported_content, run once the attempt is
    claimed (issue #602).

    A failing bio, mood or photo is removed — the remedy the owner already has when
    one is rejected on write is to set another, so no appeal is needed — and the
    owner is emailed. A username is fixed once chosen, so a failing username
    cannot be removed: it escalates the review to a moderator, who can ban. A
    profile that passes, or whose failing bio/photo has been removed, is
    cleared, and further reports count toward a human look as usual.

    Profiles carry no model-chain lists, so the cascade runs in its normal
    order. Only the exact bio, mood and photo that were judged are ever removed:
    the owner may have replaced any of them while the cascades ran, and a new
    one was moderated on its own way in. Likewise a failing username escalates
    only if the account still has it: a rename that committed meanwhile was
    moderated on write, so the old name's verdict no longer applies.
    """
    from . import moderation  # moderation imports this module at load time

    review_identifier = review.review_identifier
    judged_username = account.username
    judged_bio = account.bio
    judged_mood = account.mood
    judged_photo = account.profile_image_url
    username_result, bio_result, mood_result, photo_result = _review_account_results(
        account, get_available_apis())

    results = (username_result, bio_result, mood_result, photo_result)
    if any(result.provider_failure for result in results):
        # Not a verdict: the profile stays as it is and RQ retries with backoff.
        raise ClassificationProviderError(
            f"Providers unavailable while reviewing reported account for review {review_identifier}")

    now = timezone.now()
    removed_parts = []
    with transaction.atomic():
        # The user's row first, then the review row — the shared lock order.
        locked = PositiveOnlySocialUser.objects.select_for_update(no_key=True).filter(pk=account.pk).first()
        claimed = ModerationReview.objects.select_for_update().filter(
            pk=review.pk, status=REVIEW_STATUS_PENDING).first()
        if claimed is None or locked is None:
            logger.info("review_reported_content: review %s was resolved concurrently; nothing to do.",
                        review_identifier)
            return
        strip_bio = not bio_result and bool(judged_bio) and locked.bio == judged_bio
        strip_mood = not mood_result and bool(judged_mood) and locked.mood == judged_mood
        strip_photo = not photo_result and bool(judged_photo) and locked.profile_image_url == judged_photo
        if strip_bio:
            removed_parts.append('bio')
        if strip_mood:
            removed_parts.append('mood')
        if strip_photo:
            removed_parts.append('profile photo')
        moderation.strip_profile_content(
            locked, bio=strip_bio, mood=strip_mood, photo=strip_photo,
            reason_code=photo_result.public_reason_code())

        notes = [f"Removed the {part} (automated review)" for part in removed_parts]
        if not username_result and locked.username == judged_username:
            claimed.status = REVIEW_STATUS_ESCALATED
            notes.append(f"Username did not pass automated review ({username_result.public_reason_code()}); "
                         "escalated for a moderator")
        else:
            claimed.status = REVIEW_STATUS_CLEARED
            claimed.restart_escalation_count()
        claimed.reviewed_time = now
        claimed.resolution_note = '; '.join(notes) or None
        claimed.save(update_fields=['status', 'reports_at_last_review', 'escalation_counted_since',
                                    'reviewed_time', 'resolution_note', 'updated'])

    logger.info("review_reported_content: account review %s is %s (removed: %s).",
                review_identifier, claimed.status, ', '.join(removed_parts) or 'nothing')
    # The removed photo's S3 object is left to cleanup_orphan_images, which only
    # reclaims it once no post or avatar references it (see strip_profile_content).
    moderation.notify_owner_of_profile_removal(locked, removed_parts)


def enqueue_profile_photo_classification(user_id):
    """Schedule async classification for a freshly uploaded pending profile photo.

    The user's pending_profile_image_url is already stored (and never shown to
    others) before this runs, so — exactly like enqueue_classification for
    posts — an eager failure is swallowed (the sweep re-enqueues) and the queued
    enqueue is deferred to on_commit so the worker cannot fetch the job before
    the pending photo is visible to it.
    """
    user_id = str(user_id)
    if settings.CLASSIFICATION_EAGER:
        try:
            classify_profile_photo(user_id)
        except Exception:
            logger.exception("Eager profile-photo classification failed for user %s; it stays pending.", user_id)
        return

    def _enqueue():
        from rq import Retry
        try:
            _queue().enqueue(
                CLASSIFY_PROFILE_PHOTO_JOB_PATH,
                user_id,
                retry=Retry(max=len(RETRY_INTERVALS_SECONDS), interval=RETRY_INTERVALS_SECONDS),
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to enqueue profile-photo classification for user %s; the sweep will retry it.", user_id)

    transaction.on_commit(_enqueue)


def classify_profile_photo(user_id):
    """RQ job: classify one user's pending profile photo and record the outcome.

    Transitions (one-way, from the pending state): approved — the pending photo
    becomes the live profile_image_url and the previously approved photo (if
    any) is cleaned from S3; or rejected — the pending photo is dropped and its
    S3 object cleaned up, while any previously approved photo is left untouched.
    Only acts on a user still in PROFILE_IMAGE_STATUS_PENDING and re-claims the
    row under lock before transitioning, so a redelivered or duplicate job is a
    no-op (the idempotency story for at-least-once delivery, mirroring
    classify_post). A provider failure raises so RQ retries with backoff; the
    photo stays pending (never shown) meanwhile.
    """
    try:
        user = PositiveOnlySocialUser.objects.get(pk=user_id)
    except PositiveOnlySocialUser.DoesNotExist:
        logger.info("classify_profile_photo: user %s no longer exists; nothing to do.", user_id)
        return
    if user.profile_image_status != PROFILE_IMAGE_STATUS_PENDING or not user.pending_profile_image_url:
        logger.info("classify_profile_photo: user %s has no pending photo (status=%s); nothing to do.",
                    user_id, user.profile_image_status)
        return

    # Hard cap on the retry budget: once spent, return successfully (no raise)
    # so RQ stops retrying and no further billable provider work runs; the photo
    # stays pending (fail closed — never shown) and the sweep alerts.
    if user.profile_image_classification_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
        logger.error(
            "classify_profile_photo: user %s has exhausted its %d classification attempts; "
            "leaving the photo pending (fail closed) and dropping the job.",
            user_id, user.profile_image_classification_attempts)
        return

    # The exact upload this job is about. Both the increment-UPDATE and the
    # row-claim below filter on it, so if the user replaces their pending photo
    # while this job runs (or a duplicate delivery already resolved it), this job
    # becomes a no-op: it neither burns retry budget nor applies its verdict to a
    # *different* upload than the one it classified.
    pending_url = user.pending_profile_image_url

    # Count the attempt before the fallible external work (so the sweep sees
    # every try) and bump classification_time so "stuck" means "no recent
    # activity". Filtering on the specific pending URL makes the re-check and
    # increment one atomic UPDATE.
    still_pending = PositiveOnlySocialUser.objects.filter(
        pk=user.pk, profile_image_status=PROFILE_IMAGE_STATUS_PENDING,
        pending_profile_image_url=pending_url,
    ).update(profile_image_classification_attempts=F('profile_image_classification_attempts') + 1,
             profile_image_classification_time=timezone.now())
    if not still_pending:
        logger.info("classify_profile_photo: user %s pending photo changed or was resolved concurrently; nothing to do.", user_id)
        return

    result = image_classifier_class.is_image_positive(pending_url)
    if result.provider_failure:
        # Not a verdict on the content: fail closed (stay pending) and let RQ
        # retry with backoff.
        raise ClassificationProviderError(
            f"Provider unavailable while classifying profile photo for user {user_id}")

    allowed = bool(result)

    # Best-effort BlurHash placeholder for the avatar (issue #460), the profile
    # counterpart of the one classify_post computes. Done here, before the
    # transaction, so the (slow) S3 fetch + encode never pins the row lock, and
    # only for an approval — a rejected upload's image is deleted below, and a
    # pending one is never shown to anyone, so neither needs a placeholder.
    profile_image_blurhash = compute_blurhash(pending_url) if allowed else None

    old_live_url = None
    rejected_url = None
    with transaction.atomic():
        # Re-claim on the same specific pending URL: a photo swapped out from
        # under this job (now a different pending_profile_image_url) must not be
        # transitioned by this job's stale verdict.
        claimed = PositiveOnlySocialUser.objects.select_for_update().filter(
            pk=user.pk, profile_image_status=PROFILE_IMAGE_STATUS_PENDING,
            pending_profile_image_url=pending_url).first()
        if claimed is None:
            logger.info("classify_profile_photo: user %s pending photo changed or was resolved concurrently; nothing to do.", user_id)
            return
        if allowed:
            # Promote the pending photo to live; the previously approved photo
            # (if different) is now orphaned and deleted after the commit.
            old_live_url = claimed.profile_image_url
            claimed.profile_image_url = claimed.pending_profile_image_url
            claimed.pending_profile_image_url = None
            claimed.profile_image_status = PROFILE_IMAGE_STATUS_APPROVED
            claimed.profile_image_reason_code = None
            # Always assigned (it is in update_fields below), so the previous
            # photo's hash can never survive as a placeholder for a new one —
            # a None here just means "no placeholder", never "the old blur".
            claimed.profile_image_blurhash = profile_image_blurhash
            # A new photo is a new profile: release any decision a report
            # review made about the old one (issue #602).
            from . import moderation  # moderation imports this module at load time
            moderation.profile_content_changed(claimed)
        else:
            # Drop the rejected photo; keep any previously approved photo intact
            # so a bad new upload does not wipe out a good current avatar.
            rejected_url = claimed.pending_profile_image_url
            claimed.pending_profile_image_url = None
            claimed.profile_image_status = PROFILE_IMAGE_STATUS_REJECTED
            claimed.profile_image_reason_code = result.public_reason_code()
        claimed.save(update_fields=[
            'profile_image_url', 'pending_profile_image_url',
            'profile_image_status', 'profile_image_reason_code',
            'profile_image_blurhash',
        ])

    # Side effects only after the one-time transition has committed, so they can
    # neither fire twice nor fire for a rolled-back transition.
    if allowed:
        logger.info("classify_profile_photo: user %s photo approved.", user_id)
        if old_live_url and old_live_url != claimed.profile_image_url:
            delete_image(old_live_url)
        return
    logger.info("classify_profile_photo: user %s photo rejected (reason=%s).",
                user_id, result.public_reason_code())
    if rejected_url:
        delete_image(rejected_url)
