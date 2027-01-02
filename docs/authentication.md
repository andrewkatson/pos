# Authentication

## Signing in with Google

Anyone can sign in — and sign up — with a Google account instead of a username
and password (issue #10). Every client obtains a **Google ID token** natively
and posts it to `login/google/`, which verifies it and hands back exactly the
same session a password login would: same fields, same remember-me cookie, same
new-device email. Nothing downstream of login knows or cares how the session was
obtained.

**Verification.** The backend checks the token's RS256 signature against
Google's published keys, its issuer, its expiry, and — the part that matters —
its **audience**, which must be one of the OAuth client IDs in
`GOOGLE_OAUTH_CLIENT_IDS`. That list is the entire trust boundary: a token minted
for someone else's Google app is just a signed statement addressed elsewhere.
With the setting unset the endpoint refuses every request with
`google_sign_in_unavailable`, so a deployment that has not been configured
cannot accidentally accept anything. Google is also only ever trusted to assert
an address it has itself verified: a token whose `email_verified` claim is false
is rejected with `google_email_unverified`. Every way a *presented* token can
fail verification — bad signature, wrong audience, expired — collapses into one
opaque `invalid_google_token`, because telling a caller which check failed only
helps someone probing the endpoint. Input that isn't shaped like a JWT at all is
refused earlier, as an ordinary `Invalid fields [ID_TOKEN]` validation error
alongside every other malformed request; that reveals nothing, and keeps the
endpoint consistent with the rest of the API.

**Which account it is.** Google's `sub` claim is the join key, stored on
`PositiveOnlySocialUser.google_sub`. It is the only identifier Google guarantees
is permanent and never reused; an email address is neither, so someone who
renames their mailbox still lands on the same account. The email is used only
once, on the first sign-in, to find an account to link to.

**Linking.** If no account carries that `sub` yet but one already holds the
email address, the two are the same person and the Google identity is attached to
the existing account — matched case-insensitively, since accounts were registered
with whatever case the user typed while Google normalizes what it asserts. Both
ways in then work: the password still logs in, and so does Google. Because Google
has proven ownership of the address, linking also settles our own email
verification, so an account still sitting on an unclicked verification link
becomes verified. Nothing enforces email uniqueness in the database; in the rare
case that more than one account holds the address, the sign-in is refused with
`google_email_ambiguous` rather than handing the Google identity to whichever row
sorted first.

Every rejection above is a stable machine-readable code, never prose — clients
map `google_email_ambiguous`, `google_email_unverified`,
`invalid_google_token` and `google_sign_in_unavailable` to their own copy
(and treat `policy_acceptance_required`, below, as a question rather than an error), the
same way they already do for `account_banned` and `email_not_verified`.

**Consent before creating an account.** Every client shows the Google button
on its login screen as well as (on the website) its register page, and a first
Google sign-in from the login screen used to create an account with no privacy
policy or terms in sight. So the backend refuses to create one unless the
request carries `accepted_policies: true`: when no account holds the token's
`sub` or email, a request without the flag gets `policy_acceptance_required`
(403) and nothing is written. Signing in to an existing account — including
the first-time link to a password account above, and the two-factor challenge —
needs no flag, so returning members never see a consent step. The check comes
after the unverified-email and ambiguous-email refusals, so nobody is asked to
agree to the policies for an account that would be refused anyway; an
unparseable flag is an ordinary `Invalid fields [ACCEPTED_POLICIES]` error.

Clients handle the code the same way everywhere: the first attempt never sends
the flag; on `policy_acceptance_required` the login screen holds the ID token,
shows a "Create your account" confirmation, whose Agree button unlocks once the
terms and the privacy policy have each been opened and
[scrolled to the end](accounts.md#terms-of-service-issue-493), and on "Agree" retries with the same
token plus the flag and `policy_version`. Google's ID tokens are valid for an hour, so the retry
needs no second trip through Google. Cancelling discards the token and creates
nothing. The website's register page already asks for agreement to both texts before
its Google button does anything, so it sends the flag on its first and only
attempt.

The new account records when and to which version the user agreed, in
`policies_accepted_time` and `policies_accepted_version` on
`PositiveOnlySocialUser`. The version is the one the **client says it showed**
(`policy_version`, a `YYYY-MM-DD` date; anything else is an
`Invalid fields [POLICY_VERSION]` error), not the server's current
`POLICY_VERSION`: each client bundles its own copy of the texts, so an app build
from before a policy change shows the older version, and recording the server's
would claim agreement to text the user never saw. A consenting request with no
version records the time and a null version. `register/` accepts the same
fields and records them the same way, but does not require them, so an app build
from before the flag still registers; every client sends them from behind its
register-screen terms and privacy-policy confirmation. Accounts created before this, or by a client too
old to send the flag, have both fields null until the member accepts the
[re-accept prompt](accounts.md#terms-and-privacy-policy-re-accept-issues-620-and-632).

Signed-in members' acceptance goes through two authenticated endpoints. `GET /me/`
returns `policies_accepted_version` (null when nothing is on record), and each
client asks again only when it is missing or older than the version it bundles.
`POST /policies/accept/` takes the client's bundled `policy_version` — required
here, and validated exactly as above — and overwrites both fields with the time
and that version, returning `{"policies_accepted_version": ...}`. Like
`register/`, it records what the client showed, not the server's
`POLICY_VERSION`.

**Creating an account.** Otherwise the sign-in creates one. A Google account
brings no username, so one is generated from the email local part (non-word
characters stripped, padded to the ten-character minimum, and given random digits
if it is taken). The generated name still has to clear the positivity bar a
chosen username does — but the user did not choose this one, so a rejection falls
back to a neutral `friend…` name rather than refusing the sign-in over somebody's
email address. The account gets a membership number in the usual join order,
starts already email-verified, and has **no usable password**, so the password
login path can never let anyone in with a guess. Like registering without a date
of birth, it is left identity-unverified and not an adult. The response carries
`created_account: true` and the new membership number so clients can greet a new
member.

**Two-factor authentication is not bypassed.** An account with 2FA enabled
answers `login/google/` with the same short-lived challenge `login/` returns, and
the code is exchanged at `login/2fa/` as usual. Holding the Google account is a
first factor, not a way past a second one the user deliberately turned on. An
active outright ban is refused here exactly as it is on every other login path.

**Configuration.** Google issues a separate OAuth client ID per platform, and
each mints tokens addressed to itself, so all of them go in the backend's
comma-separated `GOOGLE_OAUTH_CLIENT_IDS`:

| Surface | Client ID | Where it is set | How the token is obtained |
| --- | --- | --- | --- |
| Website | Web | `VITE_GOOGLE_CLIENT_ID` (see `website/deploy-web.sh`) | Google Identity Services, loaded from Google's CDN |
| iOS | iOS | `GoogleSignInConfig.clientID` in `ios/…/api/GoogleSignIn.swift` | `ASWebAuthenticationSession` + OAuth 2.0 PKCE, no SDK |
| Android | **Web** | `GOOGLE_WEB_CLIENT_ID` gradle property | Credential Manager (Sign in with Google) |

Android really does want the *web* client ID — Credential Manager mints the token
addressed to it — though an Android client ID keyed to the app's signing
certificate must also exist in the same Google Cloud project. Every surface treats
an unset client ID as "the feature is off" and simply shows no Google button, so
CI and local runs need no Google credentials. Step-by-step wiring lives in
[Google sign-in setup](google-sign-in-setup.md).

## Email verification

Registering does not prove you own the email address you signed up with, so
every new account starts unverified and must click a verification link before
it can be used. This stops someone from creating an account with another
person's email address (issue #237).

At registration a random token is generated (`secrets.token_urlsafe`, stored
only as a SHA-256 hash with a 24-hour expiry, like the password-reset flow)
and the welcome email carries a link to
`https://smiling.social/verify-email?token=...` (base URL configurable via
`FRONTEND_BASE_URL`). The website page POSTs the token to `verify-email/`,
which marks the account verified and clears the token. Sending the email is
best-effort and never blocks registration; `resend-verification-email/`
(rate-limited) issues a fresh token, invalidating the old one.

Until the address is verified, the account is rejected with an
`email_not_verified` error at every entry point: password login, remember-me
login, and every authenticated endpoint (the session issued at registration
is therefore unusable until verification). No client keeps that session, so
verifying the address — or linking Google, which also settles it — discards it;
otherwise it would show up as a [signed-in device](#signed-in-devices-issue-699)
nobody is using. Accounts created before this
feature existed are grandfathered in as verified by the migration.

## Two-factor authentication (TOTP)

Users can opt in to two-factor authentication with a standard authenticator
app (Google Authenticator, 1Password, etc.) using time-based one-time
passwords (issue #348). SMS is deliberately not offered.

**Enrollment** is a two-step handshake from an authenticated session:
`2fa/totp/setup/` generates a secret and returns it with an `otpauth://`
provisioning URI (rendered as a QR code by clients); nothing is enforced yet.
`2fa/totp/confirm/` takes the account password plus one code from the
authenticator to prove it was added correctly, enables 2FA, and returns ten
single-use recovery codes — shown exactly once and stored with Django's salted
password hasher (so a database leak can't be brute-forced offline). Re-running
setup before confirming just replaces the pending secret.

The password on confirm is what stops a stolen session from being upgraded into
a permanent takeover: without it a thief could bind their own authenticator,
read the one-time recovery codes off the response, and lock the real owner out
for good, since turning 2FA back off then requires a code only the thief holds.

**Login** becomes two steps for enrolled accounts. `login/` still checks the
password (and ban/email-verification gates) but returns
`two_factor_required: true` with a short-lived challenge token (5 minutes,
stored hashed) instead of a session. `login/2fa/` exchanges that challenge
plus a TOTP code — or a recovery code — for the real session, and ends in
exactly the same state as a plain login (session token, optional remember-me
cookie, new-device email). A challenge is invalidated after 5 failed code
attempts. Codes are accepted with one 30-second step of clock drift either
way, and an accepted code cannot be replayed within its validity window.
Recovery codes are issued as lowercase hex but accepted in any case and with
stray surrounding whitespace, since they get typed by hand.
Accounts without 2FA get the original single-step response, so older clients
keep working for them.

**Trusted devices**: the remember-me login (`login/remember/`) never asks for
a code — possession of a valid login cookie counts as the second factor.

**Abandoned challenges**: issuing a challenge clears any earlier one for that
user, so only one is ever live. A login that is started and never finished
still leaves a row until that user logs in again (forever, for someone who
never returns), so the `cleanup_expired_two_factor_challenges` management
command sweeps expired rows and is safe to run on a schedule.

**Disabling** (`2fa/disable/`) requires the account password *plus* a current
TOTP or unused recovery code, so a stolen logged-in session alone cannot
strip the protection. Losing the authenticator is what recovery codes are
for; a user who loses both is locked out and must contact support.

## Passkeys

Members can add passkeys and sign in with them on every surface (issue #694). A
passkey is a key pair made by the phone, computer or password manager; the
backend only ever holds the public half, and the private one signs a one-time
challenge after the owner unlocks it with a face, fingerprint or PIN. It only
works on `smiling.social`, so there is nothing to phish and nothing worth
stealing from the database. An account is still created with a password or with
Google; passkeys are added to it afterwards.

**Signing in.** `login/passkey/options/` issues a challenge and says nothing about
any account, since the device finds its own passkeys: no username is typed.
`login/passkey/` checks the signed answer and ends in exactly the same session as
any other login, including `remember_me`, `remember_me_cookie` and the new-device
email. Bans and unverified addresses are refused as everywhere else. Every other
refusal is one opaque `invalid_passkey`. The website also offers passkeys in the
username field's autofill, where the browser can.

**No two-factor code.** A passkey is already two factors: the device that holds it,
and the face, fingerprint or PIN that unlocked it. The backend insists on the
second (WebAuthn user verification), so an account with 2FA on is not asked for a
code.

**Adding one** (Settings → Passkeys) takes more than a session, because a passkey is
a permanent way in that skips the code. `passkeys/register/options/` wants the
password, or a fresh Google ID token from an account that has none, *plus* a TOTP
or recovery code if 2FA is on. A Google token from signing in is good for an hour,
so to be fresh it must carry a one-time nonce from `passkeys/google-nonce/`, which
lasts as long as a challenge and is used up by the first request that presents it.
The challenge in the answer then stands as proof of all this, so
clients can retry for a few minutes without asking again. `passkeys/register/`
stores the passkey under a name the member picks, and emails them about it. An
account can have up to `MAX_PASSKEYS_PER_USER` (20). The error codes are
`reauthentication_required`, `invalid_two_factor_code`, `passkey_limit_reached`,
`google_sign_in_unavailable` and `invalid_passkey`.

**Removing one** needs only the session (`passkeys/<id>/delete/`), as the password
or Google remains. `GET passkeys/` lists them.

**Changing and resetting the password.** A password *reset* removes every passkey:
it is how someone takes an account back, and a passkey the intruder added must not
survive it. A normal password *change* keeps them. Both cancel a passkey that is
still being added, and so does turning on 2FA, as it was approved without a code.

**Challenges** are single-use, last `PASSKEY_CHALLENGE_MINUTES` (5), and are stored
hashed. One issued for signing in is never accepted for adding a passkey, or the
other way round. Expired rows are swept whenever a new one is issued.

**Configuration.**

| Setting (backend) | Default | What it is |
| --- | --- | --- |
| `PASSKEY_RP_ID` | host of `FRONTEND_BASE_URL`, without `www.` | The domain passkeys belong to. **Changing it invalidates every existing passkey.** |
| `ANDROID_SHA256_CERT_FINGERPRINTS` | empty | Signing certificates of the Android app, comma separated. Android reports these instead of a web address, so until it is set the Android app's passkeys are refused and everything else works. |

Each app may only use the site's passkeys because the site names it in a
[published association file](sharing.md#opening-the-app-instead-of-the-browser-issue-382):
iOS through `webcredentials` in `apple-app-site-association` (plus
`webcredentials:smiling.social` in the app's entitlements), Android through
`delegate_permission/common.get_login_creds` in `assetlinks.json`. To roll out:

1. Set `ANDROID_SHA256_CERT_FINGERPRINTS` in the backend's `.env`, with the value
   from Play Console → Setup → App integrity (on a new server, `setup-django.sh
   --android-cert-fingerprints`). Deploy the backend (it has a migration).
2. Deploy the website with the same variable exported, which publishes both files.
   Apple's CDN can take a while to notice.
3. Release the apps. The association is checked on install or update, so it must be
   live first.

iOS and Android builds made without the real signing (CI, most local builds)
cannot create a passkey for `smiling.social`. Android below version 9 has none, so
the app hides the button there.

## Remember me

A login with `remember_me: true` issues a `LoginCookie`: a series identifier plus
a token. `login/remember/` exchanges the pair, together with a live session token
for the same account, for a new session, and replaces the token every time.

**The native apps** get the pair in the JSON body and send it back the same way.
They keep it in the iOS keychain or Android's encrypted preferences.

**The website** never sees it (issue #268). It adds `remember_me_cookie: true` to
`login/`, `login/google/`, `login/passkey/`, `login/2fa/` and `login/remember/`,
and the backend then uses the `__Host-remember_me` cookie and leaves the pair out
of the body.
The cookie is `HttpOnly`, so a script injected into the page cannot read it, and
also `Secure`, `SameSite=Strict` and sent to the API host only. It lasts a year
from the last visit.

- **CSRF:** any request with `remember_me_cookie` must come from an `Origin` in
  `CORS_ALLOWED_ORIGINS`, or it gets a 403. Without the flag the cookie is
  ignored, so a script can't have the token returned in a response body.
- **Clearing it:** scripts can't delete the cookie, so a successful `logout/`
  revokes the `LoginCookie` and expires it, unless it belongs to another login
  made in that browser since. A new website login does the same to
  whatever that browser remembered before. If the logout request fails (offline,
  say) the cookie stays behind, but it is no use without a live session token for
  the same account.
- **Signing out elsewhere:** a refresh locks the user row, as does ending a login,
  so one in flight can't bring back a device that was just
  [signed out](#signed-in-devices-issue-699).
- **Overlapping requests:** the token is only replaced if it is still the one that
  was checked, so a refresh can't bring back a login that was revoked meanwhile.
  The website also runs its refresh, sign-in and logout requests one at a time
  across tabs (`rememberMeCookieLock.ts`), because the browser stores a late
  response's cookie before the page can reject it. Each keeps its turn until the
  session in storage has been saved or cleared to match. After 10 seconds a
  waiting sign-in or logout cancels the request ahead of it and goes ahead, and a
  waiting refresh gives up until the next page load.
- **Admin sessions:** the browser sends its API cookies on these requests, which
  includes a Django session from `/admin`. Website logins don't open or replace
  that session, and logging out only ends one that belongs to the same account.
- **On the client:** localStorage holds a `remembered` marker, not a credential,
  that tells startup to call `login/remember/`. Pairs that older versions of the
  site left in localStorage are sent once in the body and moved into the cookie.

This needs `CORS_ALLOW_CREDENTIALS` on (the default), and the CloudFront
distribution in front of the API must forward the `Cookie` and `Origin` request
headers and `Set-Cookie` responses.

The session token itself is still in localStorage or sessionStorage. Next to it
is `sign_in_id`, which marks the sign-in and stays the same when a refresh
replaces the token. Each tab remembers the one it is using, so logging out or
deleting the account clears a login another tab has refreshed, but not a newer
sign-in made there. For the same reason, a tab doesn't refresh a newer sign-in
that another tab made. If one appears while a page is loading, the page reloads to
use it, rather than show that account's name while acting as the earlier one.

## Signed-in devices (issue #699)

Settings → Security → **Signed-In Devices** lists where the account is signed in
and lets the user sign the other devices out. It is its own screen on every
client: `/devices` on the website, `SignedInDevicesView` on iOS and
`SignedInDevicesScreen` on Android.

**What a row is.** One sign-in on one device. A remember-me refresh issues a new
`Session` and leaves the old one valid, so a device that is opened every day owns
many; they share the `login_identifier` the sign-in was given, and so do its
`LoginCookie` and the push token registered under it
(`backend/user_system/sessions.py`). Signing in again on the same device without
logging out first makes a second row.

**Endpoints** (all need a session):

- `GET /me/devices/` returns `{"devices": [...]}`, the current device first and
  then the most recently used. Each has a `device_identifier`, a `device_name`
  ready to show ("Chrome on macOS", "Vibes for iOS"), the `ip`, `login_time` and
  `last_active_time` (each null when not known), and `is_current`. Session tokens
  are never returned.
- `POST /me/devices/<device_identifier>/sign-out/` signs one device out. It
  succeeds if that device is already signed out. The current device is refused
  (400): that is what `logout/` is for, which also clears the browser's cookies.
- `POST /me/devices/sign-out-others/` signs out every device but the current one.
  The clients ask for confirmation first.

**Signing out** deletes all of the login's sessions, its `LoginCookie` and its push
token, so the device also stops getting notifications. Logging out does the same
for the current device. The signed-out device finds out on its next request, a 401
with `Invalid session token`: every client then drops its copy of the session and
returns to the login or welcome screen, unless it has signed in again meanwhile. The
website's public pages stay where they are, and so does `/delete-account`, which
asks the visitor to sign in again itself. [Passkeys](#passkeys) are kept, like the
password: each is removed in its own list.

**Names and activity.** The name comes from the User-Agent, read the same way as
for [new-device login emails](#new-device-login-emails). The time, IP address and
User-Agent of a session's last use are written at most once every 15 minutes.

**Older sessions.** Sessions from before this existed carry none of this. Each
becomes a normal row, without a sign-in date, the next time it is used. Those not
used since are shown together as **Earlier sign-ins**, which signs them all out.

## New-device login emails

When a user logs in from a device we have not seen before, they get an email
alerting them to the login, naming the kind of device (Android, iOS, Windows,
macOS, ChromeOS or Linux) and its IP address. The first time a user authenticates
from a given device at a given IP address, a `KnownDevice` record (see
`backend/user_system/models.py`) is created and the email is sent. Subsequent
logins from the same device and IP are silent.

What identifies the device depends on what the client can tell us:

- **The apps send an install ID**, `device_id`, in the body of every request that
  signs in or registers: a random UUID the install makes up on first use. It is
  not a hardware or advertising ID. A known ID is a known device and an unknown
  one is a new device, whatever the `User-Agent` says, so two phones of the same
  model are told apart.
  - Android keeps it in `noBackupFilesDir` and iOS in the keychain as a
    this-device-only item, so a backup restored onto a second phone doesn't
    bring the ID along. Uninstalling the Android app or clearing its data
    discards it, and the next login sends one email. On iOS it can survive
    deleting the app, as the saved session can.
  - A missing or malformed ID never blocks a login; it is treated as not sent.
- **Browsers and older app versions send no ID** and are compared by
  `User-Agent`, only with records that have no ID either. Otherwise leaving the
  ID out would be enough to pass for a known phone.
- **The first login that sends an ID takes over** whatever records the same kind
  of device left at that IP before, so updating the app doesn't send an email. This
  holds even if the ID is already known at another IP (one phone, used in two
  places before it was updated), and for a record that itself sent an email (a
  phone that signed in on the old version and was then updated).

`backend/user_system/device_identity.py` interprets the `User-Agent`:

- **The apps describe the device themselves**, as
  `Vibes-Android/<app version> (Android <version>; <model>)` and
  `Vibes-iOS/<app version> (iOS <version>; <hardware identifier>)`. The server
  matches on those prefixes, so changing one means changing both sides.
- **Older app versions** send their HTTP library's default (`okhttp/…` or
  `… CFNetwork/… Darwin/…`), which the server still recognizes as Android or
  iOS. It can't tell two such phones apart. The first login from the updated
  app on the same IP takes over every such record instead of sending an email.
- **Version numbers are ignored** when comparing, so updating a browser, an app
  or an OS does not make a device look new. Two computers with the same browser
  and OS on one IP still look the same.
- **Some browsers misreport the platform.** Safari on an iPad says it is a Mac
  by default, and Chrome on Android says Linux in "desktop site" mode. The
  email repeats what they say.

The CloudFront distribution in front of the API must forward the `User-Agent`
request header. Otherwise every login arrives as `Amazon CloudFront`, and the
email says "Unknown device".

The device recorded at registration is treated as already-known, so a user's first
real login from the device they signed up on is not flagged. Both the
password login and the remember-me login paths perform the check. Sending the
email is best-effort — a mail failure is logged but never blocks the login.
