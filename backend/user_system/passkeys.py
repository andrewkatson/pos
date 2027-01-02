"""The WebAuthn side of passkeys (issue #694).

``views.py`` decides who may add or use a passkey; this module issues the
challenges and checks the signed responses. The cryptography is py_webauthn's.
"""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    options_to_json_dict,
    parse_client_data_json,
)
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .constants import PASSKEY_CHALLENGE_MINUTES, PASSKEY_RP_NAME
from .models import Passkey, PasskeyChallenge

logger = logging.getLogger(__name__)

# ES256 first because every platform supports it; the others cover Windows Hello
# and some security keys.
_ALGORITHMS = [
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.EDDSA,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]
_TIMEOUT_MS = PASSKEY_CHALLENGE_MINUTES * 60 * 1000
_TRANSPORTS = {transport.value for transport in AuthenticatorTransport}


class PasskeyError(Exception):
    """A passkey response we are not willing to trust."""


def _hash(challenge):
    return hashlib.sha256(challenge).hexdigest()


def _store_challenge(challenge, user, is_google_nonce=False):
    now = timezone.now()
    PasskeyChallenge.objects.filter(expires__lt=now).delete()
    PasskeyChallenge.objects.create(
        user=user,
        challenge_hash=_hash(challenge),
        is_google_nonce=is_google_nonce,
        expires=now + timedelta(minutes=PASSKEY_CHALLENGE_MINUTES),
    )


def _spend_challenge(credential, user):
    """Use up the challenge `credential` answers and return its bytes.

    The delete is what makes it single-use: of two requests presenting the same
    challenge, only one deletes a row. `user` is None for a sign-in, and only
    matches challenges issued for one.
    """
    try:
        client_data = parse_client_data_json(base64url_to_bytes(credential["response"]["clientDataJSON"]))
        challenge = client_data.challenge
    except Exception as exc:
        raise PasskeyError("Malformed client data") from exc
    deleted, _ = PasskeyChallenge.objects.filter(
        challenge_hash=_hash(challenge), user=user, is_google_nonce=False, expires__gte=timezone.now(),
    ).delete()
    if not deleted:
        raise PasskeyError("Unknown, expired or already used challenge")
    return challenge


def issue_google_nonce(user):
    """A one-time value for `user` to have Google sign into an ID token.

    A token from signing in is good for an hour, so on its own it does not show
    that the owner is there now. One that carries this does.
    """
    nonce = secrets.token_urlsafe(32)
    _store_challenge(nonce.encode(), user, is_google_nonce=True)
    return nonce


def spend_google_nonce(user, nonce):
    """Use up the nonce from a verified ID token; whether it was a live one of `user`'s."""
    if not isinstance(nonce, str):
        return False
    deleted, _ = PasskeyChallenge.objects.filter(
        challenge_hash=_hash(nonce.encode(errors="replace")), user=user, is_google_nonce=True,
        expires__gte=timezone.now(),
    ).delete()
    return bool(deleted)


def registration_options(user):
    """Options for the device to create a passkey for `user`."""
    options = generate_registration_options(
        rp_id=settings.PASSKEY_RP_ID,
        rp_name=PASSKEY_RP_NAME,
        # An opaque identifier, as the spec asks, not the name or email: it is
        # handed back by the device on every sign-in.
        user_id=user.id.bytes,
        user_name=user.username,
        user_display_name=user.username,
        timeout=_TIMEOUT_MS,
        authenticator_selection=AuthenticatorSelectionCriteria(
            # Stored with the account on the device, so signing in needs no username.
            resident_key=ResidentKeyRequirement.REQUIRED,
            # Face, fingerprint or PIN. This is what lets a passkey stand in for
            # the two-factor code as well as the password.
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(
                id=base64url_to_bytes(passkey.credential_id),
                transports=[AuthenticatorTransport(t) for t in passkey.transports if t in _TRANSPORTS],
            )
            for passkey in user.passkeys.all()
        ],
        supported_pub_key_algs=_ALGORITHMS,
    )
    _store_challenge(options.challenge, user)
    return options_to_json_dict(options)


def verify_registration(user, credential):
    """Check a new passkey and return the unsaved row for it.

    Raises PasskeyError if anything about the response is off.
    """
    challenge = _spend_challenge(credential, user)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.PASSKEY_RP_ID,
            expected_origin=settings.PASSKEY_ORIGINS,
            require_user_verification=True,
            supported_pub_key_algs=_ALGORITHMS,
        )
    except Exception as exc:
        # Everything in the response is the caller's own input, so any failure to
        # make sense of it is a refusal, never a server error.
        raise PasskeyError(f"Registration did not verify: {exc}") from exc

    transports = credential["response"].get("transports")
    return Passkey(
        user=user,
        credential_id=bytes_to_base64url(verified.credential_id),
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=sorted({t for t in transports if isinstance(t, str)} & _TRANSPORTS)
        if isinstance(transports, list) else [],
    )


def authentication_options():
    """Options for signing in with any passkey the device holds for this site."""
    options = generate_authentication_options(
        rp_id=settings.PASSKEY_RP_ID,
        timeout=_TIMEOUT_MS,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    _store_challenge(options.challenge, None)
    return options_to_json_dict(options)


def spend_authentication_challenge(credential):
    """Use up a sign-in challenge; see _spend_challenge."""
    return _spend_challenge(credential, None)


def verify_authentication(passkey, credential, challenge):
    """Check a sign-in made with `passkey`, returning its new signature count.

    Raises PasskeyError if anything about the response is off.
    """
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.PASSKEY_RP_ID,
            expected_origin=settings.PASSKEY_ORIGINS,
            credential_public_key=bytes(passkey.public_key),
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
        user_handle = credential["response"].get("userHandle")
        if user_handle and base64url_to_bytes(user_handle) != passkey.user_id.bytes:
            raise PasskeyError("Passkey belongs to a different account")
    except PasskeyError:
        raise
    except Exception as exc:
        raise PasskeyError(f"Sign-in did not verify: {exc}") from exc
    return verified.new_sign_count
