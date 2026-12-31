# Post classification (async)

Every new post is checked against the guidelines by an AI classifier — a text
cascade over the caption and, for image posts, a vision cascade over the
image (`backend/user_system/classifiers/`). Classification runs **off the
request path** (issue #282): `make_post` performs no LLM calls, so a slow
provider can never surface as a gateway timeout.

All non-prefilter classifier calls go through **OpenRouter** (issue #393), an
OpenAI-compatible gateway reached with a single `OPENROUTER_API_KEY`. The
cascade consults models in a fixed priority order, cheapest first by
OpenRouter's per-token price: `gemma`, then `openai` (ChatGPT), then `claude`,
with `mistral` (Mistral Small, the priciest default) only as a last resort. Clear content is
usually settled by the cheapest tier and only ambiguous content escalates to
the others. The cascade decides by the third usable score, so on the normal path
only the first three tiers are consulted. The fourth tier is a genuine last
resort, reached only when a cheaper tier returns no usable score (an error or
unparseable response). Until issue #618 the order was `gemma`, `gemini`,
`openai`, `claude`. It changed because the new defaults' prices changed, so
re-check it whenever the defaults change. Issue #636 replaced the `gemini` tier
with `mistral` (see Zero Data Retention below). The model behind
each tier is overridable per deploy via `OPENROUTER_MODEL_GEMMA` / `_OPENAI` /
`_CLAUDE` / `_MISTRAL` (see
`backend/user_system/classifiers/classifier_utils.py`), so swapping models is a
config change, not a code change.

The defaults (refreshed in issues #618 and #636) and their prices are listed in
`backend/user_system/classifiers/default_models.json`. The
[model bot](#keeping-the-models-current) proposes a replacement when OpenRouter
retires one. All four accept images, so the text and image
cascades use the same tiers. Every call asks OpenRouter to turn reasoning off
(`reasoning: {effort: "none"}`). Reasoning tokens count against the
16-token reply budget, so a model that thinks by default would often return an
empty, unparseable reply and be skipped. That means any model you configure
for a tier must allow reasoning to be turned off. In OpenRouter's model list,
its `reasoning.mandatory` must not be true.

Every call also requests **Zero Data Retention** (issue #636) by sending
`provider: {zdr: true}`, and OpenRouter's terms reject requests that don't ask
for ZDR. The flag alone is not strict no-retention: OpenRouter routes to ZDR
endpoints, which include Safety Retention endpoints (see below). Only the
account-level "ZDR only" privacy setting excludes those. The flag only narrows routing and is OR-ed with the OpenRouter account's
privacy settings, so it can't weaken a stricter account policy. A model with no
ZDR endpoint can't be served at all, so its tier would fail on every call. Any
model you configure for a tier must appear in
`https://openrouter.ai/api/v1/endpoints/zdr`. As of December 2026 all four
defaults do, and each has at least one endpoint with `safety_retention: false`.
Safety Retention endpoints may keep requests briefly for abuse monitoring, and
OpenRouter skips them if the account is set to strict "ZDR only", so the
cascade keeps all four tiers even then. Prefer models that keep this property.
No Gemini model has it, because every Gemini runs only on Google Vertex and
Vertex requires Safety Retention. That is why the old `gemini` tier
(`google/gemini-3.1-flash-lite`) was replaced with `mistral`. Content rows
classified before the swap can still list `gemini` in their
model chain fields (described below). The chain ignores tiers that no longer
exist, so the new `mistral` tier counts as fresh for that content.
Because ZDR excludes some hosts, a model may run on a host other than its
vendor's own API. Claude, for example, runs on Google Vertex or Amazon Bedrock.

**The privacy policy names these providers** (issue #617): it tells users that
the content they submit — captions, images, comments, username, bio, a mood
they write themselves (issue #628), profile photo and interests — goes to Google (Gemma), OpenAI (ChatGPT),
Anthropic (Claude) and Mistral AI (Mistral) via OpenRouter. Each request carries only the content and
the prompt, so account fields (email, password, date of birth, IP address) are
never attached — but the content goes unredacted, so the policy says any
personal information a user writes into it is sent too, and that a Google
sign-up's generated username (built from the email local part, see
[Authentication](authentication.md#signing-in-with-google)) is classified the
same way. Pointing a tier at a model from a different provider, or sending a new
kind of user data to the cascade, means updating the policy text in all three
clients and bumping `POLICY_VERSION` on every surface, so members are asked to
accept the new text (see [Accounts](accounts.md#terms-of-service-issue-493)).
Issue #636 did this when Mistral replaced Gemini (version `2026-12-08`).

Each model is also told **which line of defense it is** (issue #491), because
the three stages do not carry equal weight: a clear rejection from the *first*
reviewer is final and non-appealable, while the *third* reviewer's uncertainty
is itself a rejection, there being nobody left to escalate to. So stage 1 is
told that a middle score is a legitimate answer that escalates — cheap models
are overconfident, and the aim is to convert spurious hard rejections into
escalations — and stage 3 is told that a middle score no longer defers
anything, so it should not retreat there merely to avoid deciding. This is
about calibration, not making the first pass vaguer: clear content should still
be settled cheaply at stage 1.

What stage 3 is *not* told is that an unsure answer and a confident rejection
amount to the same thing, because they do not: a middle score at the last stage
is an **appealable** rejection, a reject-zone score a final one. Flattening that
would push a genuinely uncertain model into false confidence and quietly strip
the author's right to appeal — the very thing the middle zone preserves at the
last stage. The instruction is against strategic hedging only.

The earlier stages promise nothing about the reviewer that follows — not that
one is better, and not that one exists. Neither would be true in general.
Cheapest-first holds for a first look, but a later round puts fresh tiers first
and may rotate from a random start (below), so stage 2 can be a *cheaper* tier
than stage 1. And a middle score is not always an escalation: with a short
cascade it is the last word (an appealable rejection), and even with a full
cascade every remaining tier might error and leave that score standing. Whether
a later tier returns a usable score simply is not knowable when the prompt is
built, so the wording motivates abstaining without asserting a successor.
Two things are deliberately withheld. Models are never told the earlier
reviewers' **scores**, which would anchor them toward the middle and defeat the
point of asking again — each stage judges the content, not its predecessor. And
the stage is the reviewer's position among the scores that actually *counted*,
not its index in the tier order: a tier that errors or answers unusably is
skipped without consuming a stage, so the next tier inherits the line of defense
it failed to provide (the same number the cascade's own decision rules use).
Stage position is the only per-call context any model ever receives — in
particular the re-review a report triggers adds nothing about the report, by
design (see [Reporting](reporting.md)).

That fixed order is the order for a post's **first** look only. Content can be
judged by the cascade more than once — the retry of a classification that
reached no verdict, and the automated re-review a user report triggers (see
[Reporting](reporting.md)) — and a repeat round that
replayed the same order would just hand the content back to the model that
already decided it. So every post and comment keeps a **model chain** (issue
#511): which tiers have been consulted about it and which tier's score settled
each verdict (a duplicate-free list whose last entry is always the *final
determiner* of the latest decision — a tier that decides again moves to the
end; both lists are on the row as `classification_models_tried` /
`classification_model_chain`, and the moderator queue shows them). Each later
round is ordered to put fresh eyes first — tiers that have never looked at the
content, then tiers that looked but did not decide (a middle-zone score the
cascade escalated past, or an error), then the earlier deciders last as
fallbacks only, cheapest-first within each group. Once every available tier
has decided once, the cycle is complete: the lists are cleared and the next
round starts from a tier chosen at random (the cascade rotated to begin there),
so the second cycle is not a predictable replay of the first. A post's text and
image cascades share one order per round, so the same tier opens on both. See
`backend/user_system/classifiers/model_chain.py`. Model identities are
bookkeeping for the pipeline and moderators and are never exposed to users.

The flow is:

1. A cheap local **text pre-filter** (`classifiers/prefilter.py`, no LLM) runs
   inline. It matches the caption against a curated slur list (reported as hate
   speech) and the vendored **LDNOOBW** profanity list (issue #393,
   "List of Dirty, Naughty, Obscene and Otherwise Bad Words",
   `classifiers/data/ldnoobw_en.txt`), on whole-word/phrase boundaries. A hit
   is rejected immediately with a final, non-appealable `400` and the post is
   never created (its uploaded image is cleaned up). The list is broad, so it
   errs toward catching blatant obscenity; subtler text is the async cascade's
   job.
2. Otherwise the post is created hidden in a **`pending_classification`**
   state and a job is enqueued; the request returns `201` with
   `status: "pending"`. A pending post is visible only to its author, who
   sees it in their own grid with an "In review" state.
3. A worker (RQ on the same Redis used for rate limiting; run
   `python manage.py classification_worker`) runs the text + image cascades
   and resolves the post exactly once. Image posts first pass a **local image
   pre-filter** (`classifiers/image_prefilter.py`, issue #393): blunt, zero-API
   detectors for the two most objective image violations — nudity (NudeNet) and
   gore (an optional ONNX NSFW/gore model at `LOCAL_GORE_MODEL_PATH`). A
   confident hit is a final rejection, skipping the paid vision cascade
   entirely, exactly like the text pre-filter. These detectors are heavy
   *optional* dependencies (`backend/requirements-local-image-filter.txt`,
   installed on the worker host); when absent or erroring the pre-filter **fails
   open** — it allows the image and defers to the AI cascade, so it can only
   ever add a rejection the cascade might also have made, never fail a post shut
   on infrastructure grounds. The post is then resolved to one of:
   - **visible** (`hidden_reason` cleared) — both cascades passed;
   - **hidden + appealable** (`classifier`) — an appealable rejection, which
     appears on the appeals screens as before;
   - **final rejection** (`classifier_final`) — a terminal, non-appealable
     tombstone: the S3 image is deleted, the row is kept (invisible to
     everyone, its author included) only so clients can reconcile the
     outcome, and the sweep purges it after a few days.
   On either rejection the author receives an email (with the public reason
   and, when appealable, how to appeal) and, best-effort, a native push
   notification (see [Push notifications](push-notifications.md)). Approval sends
   neither — the post simply appears.
4. Provider failures (no usable score from any AI, unreachable S3) are not
   verdicts: the job retries with backoff and, if retries are exhausted, the
   post **fails closed** — it stays hidden-pending rather than ever publishing
   unclassified content or falsely rejecting the author.

Clients reconcile the outcome via the author-only
`GET posts/<id>/status/` endpoint: after a pending create they poll it a
bounded handful of times (no standing timers), and the normal
load-on-mount/pull-to-refresh picks up the state after that. Author-facing
post payloads carry `status` / `reason_code` / `appealable` for the author's
own posts only.

Without `REDIS_URL` (local dev, tests, CI) there is no queue, so the job runs
eagerly in-process; production must set `REDIS_URL` and run the worker. The
`sweep_classifications` management command (scheduled, like
`cleanup_orphan_images`) re-enqueues posts, **pending profile photos**,
**pending report reviews** and [replacement
photos](images.md#replacing-a-compressed-photo-with-the-original) stuck past a threshold (default 15 min,
`--stuck-minutes`), alerts (log error) once an item has exhausted its retry
budget — a report review escalates to the moderator queue instead, since its
content is visible meanwhile — and purges old final-rejection tombstones
(default 7 days, `--tombstone-days`; preview with `--dry-run`).

On the app host these async pieces are provisioned by `backend/tools/setup-django.sh`
as systemd units (see [Deploying and restarting services](deployment.md)):

- **`classification-worker.service`** — the long-lived RQ worker
  (`manage.py classification_worker`). Installed always but only enabled when
  `REDIS_URL` is set in `.env` (queue mode); in eager mode it is not needed.
- **`sweep-classifications.timer`** — runs `manage.py sweep_classifications`
  every 15 minutes (matching the stuck threshold).
- **`cleanup-orphan-images.timer`** — the daily S3 orphan sweep (see
  [Post image cleanup](images.md#post-image-cleanup)).

Comments are still classified inline in the request (text-only, much smaller
worst case); moving them to the same async flow is a tracked follow-up. Edits to
a caption or a comment are classified inline the same way, and a rejected edit
keeps the original rather than hiding anything (see
[Editing captions and comments](navigation-and-post-actions.md#editing-captions-and-comments-issue-462)).

## Keeping the models current

OpenRouter retires models, and a tier whose model is gone fails on every call.
A daily job (issue #551, `.github/workflows/update-models.yml`, which runs
`backend/tools/update_models.py`) compares each default on `dev` with
OpenRouter's public model and ZDR lists. A tier needs a new model when its
current one:

- is no longer listed, or has an `expiration_date`
- no longer accepts images, or makes reasoning mandatory
- has no ZDR endpoint left

The replacement is the newest model of the **same family** (Gemma, GPT Luna,
Claude Haiku or Mistral Small) that passes the same checks, preferring one with
a `safety_retention: false` endpoint. Gemma models under 20b don't count: that
tier is the first line of defense. The bot opens one PR per tier against
`dev`, editing only `default_models.json`. The PR warns when the
cheapest-first order no longer holds, or when the replacement is older than the
current model. It never merges anything, and never
changes vendor, because the privacy policy names them. If the family has no
usable model, or the best one costs more than twice the recorded price, it
opens an issue instead.

When the `OPENROUTER_API_KEY` repo secret is set, the bot first runs the new
model on a few fixed text and image samples through the real classifier prompts
and puts the scores in the PR, with a warning if it gets any wrong or never gives
a confident answer. This is a smoke test, not an evaluation.

Closing a bot PR without merging rejects that replacement: it is not proposed
again, though a different model is once it becomes the best match. Closing a bot
issue likewise silences it. If the tier's current model then stops working
altogether, the daily run fails until someone fixes it. When the bot would no
longer pick the model in an open PR, it comments there.

The bot does not see `OPENROUTER_MODEL_*` overrides on a server. To fix
production before a merged replacement is deployed, set the tier's override.

Setup, in the repo's Actions secrets:

- `MODEL_BOT_CLIENT_ID` and `MODEL_BOT_PRIVATE_KEY`: a GitHub App installed on
  this repo with read and write access to Contents, Pull requests and Issues.
  PRs opened with the built-in Actions token would not start CI normally.
- `OPENROUTER_API_KEY` (optional): a key with a low spending cap.

GitHub runs the schedule from `main`, so workflow changes take effect after a
release. Run it by hand from the Actions tab; `dry_run` shows the plan only.
