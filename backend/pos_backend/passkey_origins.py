"""Turning Android signing certificates into passkey origins (issue #694).

Kept apart from ``user_system`` so ``settings.py`` can import it before the apps
are loaded.
"""

import base64


def android_passkey_origins(fingerprints):
    """The origins Android reports for apps signed with the given certificates.

    ``fingerprints`` is a comma-separated list of SHA-256 fingerprints as Play
    Console shows them ("AB:CD:..."). Android's origin is the same 32 bytes in
    base64url. A malformed fingerprint raises, so a typo stops the deploy rather
    than quietly breaking passkeys for every Android user.
    """
    origins = []
    for fingerprint in filter(None, (part.strip() for part in fingerprints.split(","))):
        digest = bytes.fromhex(fingerprint.replace(":", ""))
        if len(digest) != 32:
            raise ValueError(f"Not a SHA-256 certificate fingerprint: {fingerprint}")
        encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        origins.append(f"android:apk-key-hash:{encoded}")
    return origins
