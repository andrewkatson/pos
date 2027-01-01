# CLAUDE.md

## Repo layout

- `backend/` — Django API; `user_system` is the main app.
- `website/` — React 19 + TypeScript SPA built with Vite (Node 22).
- `ios/` — Xcode project ("Positive Only Social").
- `android/` — Android app.

## Workflow

- Every PR must be opened against the `dev` branch, and work must be done in a worktree (not directly on a checkout of a shared branch).
- `docs/` is the product spec — one page per system or topic (classification, reporting, bans/appeals, visibility, images, deployment, …), indexed by `docs/README.md`. Consult the relevant page before changing domain logic, and update it when behavior changes. The root `README.md` only explains what the project is (plus the content guidelines); don't add feature detail there.
- Backend model changes need a Django migration in `backend/user_system/migrations/`.

## Building and testing

- See the workflows in `.github/workflows/` for how the project is built and tested. Relevant files: `website-tests.yml`, `backend-tests.yml`, `ios-tests.yml`, `android-tests.yml`, and `codeql.yml`.
- Backend (Python 3.14, from `backend/`): run both `python -m pytest tests` and `python manage.py test user_system.tests` before finishing backend work.
- CI also runs `user_system.tests` on PostgreSQL. SQLite ignores `select_for_update`, so the row-lock tests in `test_row_locks_postgres.py` run only there. To run them locally, point `DATABASE_NAME`/`USER`/`PASSWORD`/`HOST`/`PORT` at a Postgres the user can create databases on.
- Website (from `website/`): CI runs `npm run lint`, `npx tsc -b --noEmit`, `npm test`, and `npm run build` — run all four before finishing website work.
- iOS (from `ios/Positive Only Social/`): always run the unit tests (`Positive Only SocialTests`) locally before finishing iOS work. Do not run the full UI test suite (`Positive Only SocialUITests`) locally, because it is slow; let CI run it. If UI tests fail in CI, run only those failing tests locally, with `-only-testing:"Positive Only SocialUITests/<Class>/<test>"`.
- CI is path-filtered: only workflows matching the touched directories run, so a change spanning multiple subprojects needs each affected suite run locally (except the iOS UI tests, as above). Unit tests are never skipped.

## Product invariants

- This is a positivity-only social network — content moderation (classifiers, visibility, bans) is core domain logic, not an add-on. Changes to `backend/user_system/classifiers/`, `visibility.py`, or ban logic deserve extra test coverage.
