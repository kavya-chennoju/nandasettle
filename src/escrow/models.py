"""Wire types — every state-changing request is a SignedRequest."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

State = Literal["FUNDED", "DELIVERED", "RELEASED", "DISPUTED", "ARBITRATED"]


class SignedRequest(BaseModel):
    payload: dict[str, Any]
    signer: str = Field(description="hex-encoded Ed25519 public key of the signer")
    signature: str = Field(description="hex-encoded Ed25519 signature over canonical JSON of payload")


class RegisterReq(BaseModel):
    pubkey: str
    label: Optional[str] = None


class FaucetReq(BaseModel):
    pubkey: str
    amount: int = 1000


class EscrowView(BaseModel):
    id: str
    payer: str
    payee: str
    arbiter: str
    amount: int
    task: str
    deadline: int
    state: State
    head_hash: str
    created_at: int


class EventView(BaseModel):
    seq: int
    event_hash: str
    prev_hash: str
    kind: str
    actor: str
    payload: dict[str, Any]
    signature: str
    ts: int
