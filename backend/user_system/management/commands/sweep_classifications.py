import logging
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from user_system import tasks
from user_system.constants import (
    CLASSIFICATION_MAX_ATTEMPTS,
    HIDDEN_REASON_CLASSIFIER_FINAL,
    HIDDEN_REASON_PENDING_CLASSIFICATION,
    IMAGE_REPLACEMENT_PENDING,
    PROFILE_IMAGE_STATUS_PENDING,
    REVIEW_STATUS_ESCALATED,
    REVIEW_STATUS_PENDING,
)
from user_system.models import ModerationReview, Post, PositiveOnlySocialUser, PostImageReplacement

logger = logging.getLogger(__name__)

# A healthy classification finishes in under a minute, so a pending post with
# no classification activity for this long has fallen out of the queue
# (worker crash, deploy, Redis flush). "Activity" is the post's updated_time,
# which the worker bumps on every attempt — keying on it rather than
# creation_time means back-to-back sweep runs don't pile duplicate jobs onto
# a post that was attempted moments ago.
DEFAULT_STUCK_MINUTES = 15

# Final-rejection tombstones only exist so the author's client can reconcile
# the outcome; after this long every client has had ample opportunity.
DEFAULT_TOMBSTONE_DAYS = 7


class Command(BaseCommand):
    help = (
        "Reconcile async post classification (issue #282): re-enqueue posts "
        "stuck in pending_classification past a threshold (alerting instead "
        "once their retry budget is exhausted — they stay hidden, fail "
        "closed), re-enqueue report reviews stuck the same way (escalating "
        "exhausted ones to the moderator queue — issue #467), and purge "
        "final-rejection tombstone rows old enough that every client has "
        "reconciled. Run from cron alongside cleanup_orphan_images."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--stuck-minutes', type=int, default=DEFAULT_STUCK_MINUTES,
            help=("Re-enqueue pending posts with no classification activity for this many "
                  f"minutes (default {DEFAULT_STUCK_MINUTES})."),
        )
        parser.add_argument(
            '--tombstone-days', type=int, default=DEFAULT_TOMBSTONE_DAYS,
            help=f"Delete final-rejection tombstones older than this (default {DEFAULT_TOMBSTONE_DAYS}).",
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help="Report what would be done without enqueueing or deleting anything.",
        )

    def handle(self, *args, **options):
        stuck_minutes = options['stuck_minutes']
        tombstone_days = options['tombstone_days']
        if stuck_minutes < 0 or tombstone_days < 0:
            raise CommandError("--stuck-minutes and --tombstone-days must be non-negative.")
        dry_run = options['dry_run']
        now = timezone.now()

        # --- Stuck pending posts: re-enqueue or alert. ---
        # Keyed on updated_time (bumped by every worker attempt, and set at
        # creation) so "stuck" means "no classification activity recently",
        # not merely "old": a post that was just attempted or re-enqueued is
        # left alone until the window passes again.
        stuck_cutoff = now - timedelta(minutes=stuck_minutes)
        # only() + iterator(): the sweep touches two columns per row, so a
        # large backlog streams through in chunks instead of materializing
        # full model instances for every stuck post.
        stuck = Post.objects.filter(
            hidden_reason=HIDDEN_REASON_PENDING_CLASSIFICATION,
            updated_time__lte=stuck_cutoff,
        ).only('post_identifier', 'classification_attempts', 'classification_alerted')
        requeued = exhausted = newly_alerted = 0
        for post in stuck.iterator():
            if post.classification_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
                # Fail closed: the post stays hidden-pending forever rather
                # than ever publishing unclassified content. The error log is
                # the operator alert; classification_alerted persists that it
                # fired so the same post cannot flood alerts on every cron run
                # (the summary still counts it while it stays exhausted).
                exhausted += 1
                if not post.classification_alerted:
                    newly_alerted += 1
                    if dry_run:
                        self.stdout.write(f"[dry-run] would alert on exhausted post {post.post_identifier}")
                    else:
                        logger.error(
                            "sweep_classifications: post %s has exhausted its %d classification "
                            "attempts and needs operator attention.",
                            post.post_identifier, post.classification_attempts)
                        Post.objects.filter(pk=post.pk).update(classification_alerted=True)
                continue
            requeued += 1
            if dry_run:
                self.stdout.write(f"[dry-run] would re-enqueue {post.post_identifier} "
                                  f"(attempts={post.classification_attempts})")
            else:
                tasks.enqueue_classification(post.post_identifier)

        # --- Stuck pending profile photos: re-enqueue or alert (issue #7). ---
        # The same reconciliation as posts, for the avatar classification
        # pipeline: a photo whose classification has had no activity for the
        # window has fallen out of the queue, so re-enqueue it — unless its
        # retry budget is spent, in which case it stays pending (fail closed,
        # never shown) and the error log alerts an operator exactly once.
        # Require an actual pending URL: a row left in the pending status with no
        # pending_profile_image_url (a data fix, partial update, or bug) would
        # otherwise be re-enqueued forever into jobs that always no-op, adding
        # pointless queue traffic.
        stuck_photos = PositiveOnlySocialUser.objects.filter(
            profile_image_status=PROFILE_IMAGE_STATUS_PENDING,
            profile_image_classification_time__lte=stuck_cutoff,
            pending_profile_image_url__isnull=False,
        ).only('id', 'profile_image_classification_attempts', 'profile_image_classification_alerted')
        photos_requeued = photos_exhausted = photos_newly_alerted = 0
        for user in stuck_photos.iterator():
            if user.profile_image_classification_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
                photos_exhausted += 1
                if not user.profile_image_classification_alerted:
                    photos_newly_alerted += 1
                    if dry_run:
                        self.stdout.write(f"[dry-run] would alert on exhausted profile photo for user {user.id}")
                    else:
                        logger.error(
                            "sweep_classifications: user %s profile photo has exhausted its %d "
                            "classification attempts and needs operator attention.",
                            user.id, user.profile_image_classification_attempts)
                        PositiveOnlySocialUser.objects.filter(pk=user.pk).update(
                            profile_image_classification_alerted=True)
                continue
            photos_requeued += 1
            if dry_run:
                self.stdout.write(f"[dry-run] would re-enqueue profile photo for user {user.id} "
                                  f"(attempts={user.profile_image_classification_attempts})")
            else:
                tasks.enqueue_profile_photo_classification(user.id)

        # --- Stuck photo replacements: re-enqueue (issue #651). ---
        # The job itself gives up once its attempts are spent, which leaves the
        # post as it was, so there is nothing to alert about. Old failures have
        # been seen by now and are cleared.
        stuck_replacements = PostImageReplacement.objects.filter(
            status=IMAGE_REPLACEMENT_PENDING, updated_time__lte=stuck_cutoff)
        replacements_requeued = 0
        for post_id in list(stuck_replacements.values_list('post_id', flat=True)):
            replacements_requeued += 1
            if dry_run:
                self.stdout.write(f"[dry-run] would re-enqueue the new photo check for post {post_id}")
            else:
                tasks.enqueue_image_replacement(post_id)
        if not dry_run:
            PostImageReplacement.objects.exclude(status=IMAGE_REPLACEMENT_PENDING).filter(
                updated_time__lte=now - timedelta(days=tombstone_days)).delete()

        # --- Stuck report reviews: re-enqueue or escalate (issue #467). ---
        # Same reconciliation, opposite fail direction. Reported content is
        # visible while its review is pending, so a review that fell out of the
        # queue must not be left there silently: re-enqueue it, and once its
        # retry budget is spent escalate it to the moderator queue rather than
        # alerting into a log nobody reads — a human deciding is exactly the
        # backstop this pipeline has, and a report may never fail closed into a
        # hide.
        stuck_reviews = ModerationReview.objects.filter(
            status=REVIEW_STATUS_PENDING, updated__lte=stuck_cutoff,
        ).only('review_identifier', 'review_attempts')
        reviews_requeued = reviews_escalated = 0
        for review in stuck_reviews.iterator():
            if review.review_attempts >= CLASSIFICATION_MAX_ATTEMPTS:
                reviews_escalated += 1
                if dry_run:
                    self.stdout.write(f"[dry-run] would escalate exhausted review {review.review_identifier}")
                else:
                    logger.error(
                        "sweep_classifications: review %s has exhausted its %d attempts; "
                        "escalating it to a moderator.",
                        review.review_identifier, review.review_attempts)
                    ModerationReview.objects.filter(
                        pk=review.pk, status=REVIEW_STATUS_PENDING,
                    ).update(status=REVIEW_STATUS_ESCALATED, updated=now,
                             resolution_note="Automated review could not reach a verdict; "
                                             "escalated for a moderator")
                continue
            reviews_requeued += 1
            if dry_run:
                self.stdout.write(f"[dry-run] would re-enqueue review {review.review_identifier} "
                                  f"(attempts={review.review_attempts})")
            else:
                tasks.enqueue_report_review(review.review_identifier)

        # --- Old final-rejection tombstones: purge. ---
        tombstone_cutoff = now - timedelta(days=tombstone_days)
        tombstones = Post.objects.filter(
            hidden_reason=HIDDEN_REASON_CLASSIFIER_FINAL,
            creation_time__lte=tombstone_cutoff,
        )
        # Count posts before deleting: delete() reports cascaded rows too.
        purged = tombstones.count()
        if dry_run:
            for post in tombstones.only('post_identifier').iterator():
                self.stdout.write(f"[dry-run] would purge tombstone {post.post_identifier}")
        else:
            # The worker already stripped image_url on the transition, so no S3
            # cleanup is owed here (cleanup_orphan_images backstops any miss).
            tombstones.delete()

        # --- Public accounts still holding follow requests: re-enqueue. ---
        # Going public converts the backlog in the background (issue #96); an
        # enqueue that failed (Redis down) or a job that died leaves requests
        # pending on a public account, which this picks back up. The job is
        # idempotent, so re-enqueueing one that is still running is harmless.
        unconverted_owner_ids = list(
            PositiveOnlySocialUser.objects.filter(is_private=False, follow_requests_received__isnull=False)
            .values_list('pk', flat=True).distinct()
        )
        for owner_id in unconverted_owner_ids:
            if dry_run:
                self.stdout.write(f"[dry-run] would re-enqueue follow-request conversion for user {owner_id}")
            else:
                tasks.enqueue_follow_request_conversion(owner_id)

        verb = "Would re-enqueue" if dry_run else "Re-enqueued"
        purge_verb = "would purge" if dry_run else "purged"
        summary = (f"{verb} {requeued} stuck pending post(s); {exhausted} exhausted "
                   f"(fail-closed, {newly_alerted} newly alerted); "
                   f"{photos_requeued} stuck pending profile photo(s); {photos_exhausted} "
                   f"photo(s) exhausted (fail-closed, {photos_newly_alerted} newly alerted); "
                   f"{replacements_requeued} stuck photo replacement(s); "
                   f"{reviews_requeued} stuck report review(s); {reviews_escalated} escalated "
                   f"to a moderator; "
                   f"{len(unconverted_owner_ids)} public account(s) with unconverted follow requests; "
                   f"{purge_verb} {purged} tombstone(s) older than {tombstone_days}d.")
        self.stdout.write(summary)
        logger.info("sweep_classifications: %s", summary)
