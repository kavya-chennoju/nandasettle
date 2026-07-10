"""Ed25519 signing + canonical-JSON for signed requests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey


def canonical_json(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Keypair:
    public_hex: str
    _signing: SigningKey

    @classmethod
    def generate(cls) -> "Keypair":
        sk = SigningKey.generate()
        return cls(public_hex=sk.verify_key.encode().hex(), _signing=sk)

    @classmethod
    def from_seed_hex(cls, seed_hex: str) -> "Keypair":
        sk = SigningKey(bytes.fromhex(seed_hex))
        return cls(public_hex=sk.verify_key.encode().hex(), _signing=sk)

    def seed_hex(self) -> str:
        return self._signing.encode().hex()

    def sign(self, payload: Any) -> str:
        return self._signing.sign(canonical_json(payload)).signature.hex()


def verify(public_hex: str, payload: Any, signature_hex: str) -> bool:
    try:
        VerifyKey(bytes.fromhex(public_hex)).verify(
            canonical_json(payload), bytes.fromhex(signature_hex)
        )
        return True
    except (BadSignatureError, ValueError):
        return False
