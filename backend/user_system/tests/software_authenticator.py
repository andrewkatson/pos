"""A passkey-holding device in Python, for the passkey tests (issue #694).

It answers the server's options with really signed responses, so the tests run
the same verification production does. Each knob on ``create``/``sign_in`` makes
it misbehave in one way a real attacker or broken device might.
"""
import hashlib
import json
import os

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

USER_PRESENT = 0x01
USER_VERIFIED = 0x04
ATTESTED_DATA = 0x40

WEBSITE_ORIGIN = 'https://smiling.social'
RP_ID = 'smiling.social'


class SoftwareAuthenticator:
    def __init__(self, origin=WEBSITE_ORIGIN, rp_id=RP_ID):
        self.origin = origin
        self.rp_id = rp_id
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.user_handle = None
        self.sign_count = 0

    def _client_data(self, ceremony, challenge, origin):
        return json.dumps({
            'type': ceremony, 'challenge': challenge, 'origin': origin or self.origin, 'crossOrigin': False,
        }).encode()

    def _authenticator_data(self, flags, attested=b''):
        return (hashlib.sha256(self.rp_id.encode()).digest() + bytes([flags])
                + self.sign_count.to_bytes(4, 'big') + attested)

    def _credential(self, response):
        encoded = bytes_to_base64url(self.credential_id)
        return {
            'id': encoded, 'rawId': encoded, 'type': 'public-key',
            'clientExtensionResults': {}, 'response': response,
        }

    def create(self, options, *, origin=None, verified=True):
        """Answer registration options: the JSON of a new credential."""
        self.user_handle = options['user']['id']
        numbers = self.private_key.public_key().public_numbers()
        cose_key = cbor2.dumps({
            1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, 'big'), -3: numbers.y.to_bytes(32, 'big'),
        })
        attested = bytes(16) + len(self.credential_id).to_bytes(2, 'big') + self.credential_id + cose_key
        flags = USER_PRESENT | ATTESTED_DATA | (USER_VERIFIED if verified else 0)
        return self._credential({
            'clientDataJSON': bytes_to_base64url(
                self._client_data('webauthn.create', options['challenge'], origin)),
            'attestationObject': bytes_to_base64url(cbor2.dumps({
                'fmt': 'none', 'attStmt': {}, 'authData': self._authenticator_data(flags, attested),
            })),
            'transports': ['internal', 'hybrid', 'made-up'],
        })

    def sign_in(self, options, *, origin=None, verified=True, user_handle=None, key=None):
        """Answer sign-in options: the JSON of a signed assertion."""
        client_data = self._client_data('webauthn.get', options['challenge'], origin)
        authenticator_data = self._authenticator_data(USER_PRESENT | (USER_VERIFIED if verified else 0))
        signature = (key or self.private_key).sign(
            authenticator_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return self._credential({
            'clientDataJSON': bytes_to_base64url(client_data),
            'authenticatorData': bytes_to_base64url(authenticator_data),
            'signature': bytes_to_base64url(signature),
            'userHandle': user_handle or self.user_handle,
        })


def user_id_bytes(options):
    return base64url_to_bytes(options['user']['id'])
