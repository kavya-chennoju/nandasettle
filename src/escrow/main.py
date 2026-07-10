"""AgentEscrow HTTP service.

Every state-changing endpoint takes a SignedRequest:
    { "payload": {...}, "signer": "<hex pubkey>", "signature": "<hex sig>" }
The signature is Ed25519 over canonical_json(payload). The payload includes the
escrow_id (where applicable) so signatures are bound to a specific escrow.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pathlib import Path

from contextlib import asynccontextmanager

from . import ledger
from .db import init_db
from .models import EscrowView, EventView, FaucetReq, RegisterReq, SignedRequest


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="AgentEscrow", version="0.1.0", lifespan=_lifespan)
init_db()


def _bad(msg: str) -> HTTPException:
    return HTTPException(status_code=400, detail=msg)


# --- agents -------------------------------------------------------------------

@app.post("/agents/register")
def register(req: RegisterReq) -> dict:
    ledger.register_agent(req.pubkey, req.label)
    return {"pubkey": req.pubkey, "balance": ledger.balance_of(req.pubkey)}


@app.post("/faucet")
def faucet(req: FaucetReq) -> dict:
    try:
        bal = ledger.faucet(req.pubkey, req.amount)
    except ledger.LedgerError as e:
        raise _bad(str(e))
    return {"pubkey": req.pubkey, "balance": bal}


@app.get("/agents/{pubkey}/balance")
def balance(pubkey: str) -> dict:
    return {"pubkey": pubkey, "balance": ledger.balance_of(pubkey)}


# --- escrow lifecycle ---------------------------------------------------------

@app.post("/escrows")
def create_escrow(req: SignedRequest) -> dict:
    try:
        escrow_id = ledger.create_and_fund(req.signer, req.payload, req.signature)
    except ledger.LedgerError as e:
        raise _bad(str(e))
    return {"escrow_id": escrow_id, **ledger.get_escrow(escrow_id)}


def _apply(req: SignedRequest, escrow_id: str, fn) -> dict:
    if req.payload.get("escrow_id") != escrow_id:
        raise _bad("payload.escrow_id must match URL escrow_id")
    try:
        fn(req.signer, req.payload, req.signature)
    except ledger.LedgerError as e:
        raise _bad(str(e))
    return ledger.get_escrow(escrow_id)


@app.post("/escrows/{escrow_id}/deliver")
def deliver(escrow_id: str, req: SignedRequest) -> dict:
    return _apply(req, escrow_id, ledger.deliver)


@app.post("/escrows/{escrow_id}/release")
def release(escrow_id: str, req: SignedRequest) -> dict:
    return _apply(req, escrow_id, ledger.release)


@app.post("/escrows/{escrow_id}/dispute")
def dispute(escrow_id: str, req: SignedRequest) -> dict:
    return _apply(req, escrow_id, ledger.dispute)


@app.post("/escrows/{escrow_id}/arbitrate")
def arbitrate(escrow_id: str, req: SignedRequest) -> dict:
    return _apply(req, escrow_id, ledger.arbitrate)


# --- reads --------------------------------------------------------------------

@app.get("/escrows/{escrow_id}", response_model=EscrowView)
def get_escrow(escrow_id: str) -> dict:
    try:
        return ledger.get_escrow(escrow_id)
    except ledger.LedgerError as e:
        raise HTTPException(404, str(e))


@app.get("/escrows/{escrow_id}/events", response_model=list[EventView])
def get_events(escrow_id: str) -> list[dict]:
    return ledger.get_events(escrow_id)


@app.get("/escrows/{escrow_id}/verify")
def verify_chain(escrow_id: str) -> dict:
    try:
        return ledger.verify_chain(escrow_id)
    except ledger.LedgerError as e:
        raise HTTPException(404, str(e))


# --- discovery ----------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "AgentEscrow", "version": "0.1.0"}


_SKILL_PATH = Path(__file__).resolve().parents[2] / "SKILL.md"


@app.get("/skill.md", response_class=PlainTextResponse)
def skill_md() -> str:
    """Discovery endpoint — agents fetch SKILL.md to learn how to use this service."""
    if _SKILL_PATH.exists():
        return _SKILL_PATH.read_text()
    return "SKILL.md not bundled with this deployment"


@app.get("/", response_class=PlainTextResponse)
def root() -> str:
    return "AgentEscrow. See /skill.md for agent-usable instructions."
