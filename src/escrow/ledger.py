"""Escrow state machine + tamper-evident event log.

Every state transition is a signed event appended to a per-escrow hash chain:
    event_hash[n] = sha256(prev_hash || canonical_json(event_body))

The escrow row caches head_hash for fast verify; replaying events MUST reproduce it.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from .crypto import canonical_json, sha256_hex, verify
from .db import connect


class LedgerError(Exception):
    pass


GENESIS_PREV = "0" * 64


def _now() -> int:
    return int(time.time())


def _check_sig(signer: str, payload: dict[str, Any], signature: str) -> None:
    if not verify(signer, payload, signature):
        raise LedgerError("invalid signature")


def _append_event(cx, escrow_id: str, kind: str, actor: str, payload: dict[str, Any], signature: str) -> str:
    row = cx.execute(
        "SELECT COALESCE(MAX(seq), -1) AS s FROM events WHERE escrow_id=?", (escrow_id,)
    ).fetchone()
    seq = row["s"] + 1
    prev_hash = GENESIS_PREV if seq == 0 else cx.execute(
        "SELECT event_hash FROM events WHERE escrow_id=? AND seq=?", (escrow_id, seq - 1)
    ).fetchone()["event_hash"]
    body = {"seq": seq, "kind": kind, "actor": actor, "payload": payload, "prev_hash": prev_hash}
    event_hash = sha256_hex(canonical_json(body))
    cx.execute(
        "INSERT INTO events(escrow_id,seq,event_hash,prev_hash,kind,actor,payload,signature,ts) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (escrow_id, seq, event_hash, prev_hash, kind, actor, json.dumps(payload, sort_keys=True), signature, _now()),
    )
    return event_hash


# --- agents / balances ---------------------------------------------------------

def register_agent(pubkey: str, label: str | None) -> None:
    with connect() as cx:
        cx.execute(
            "INSERT OR IGNORE INTO agents(pubkey,label,balance,created_at) VALUES (?,?,?,?)",
            (pubkey, label, 0, _now()),
        )


def faucet(pubkey: str, amount: int) -> int:
    if amount <= 0 or amount > 10_000:
        raise LedgerError("faucet amount must be 1..10000")
    with connect() as cx:
        cx.execute(
            "INSERT INTO agents(pubkey,label,balance,created_at) VALUES (?,?,?,?) "
            "ON CONFLICT(pubkey) DO UPDATE SET balance=balance+excluded.balance",
            (pubkey, None, amount, _now()),
        )
        return cx.execute("SELECT balance FROM agents WHERE pubkey=?", (pubkey,)).fetchone()["balance"]


def balance_of(pubkey: str) -> int:
    with connect() as cx:
        row = cx.execute("SELECT balance FROM agents WHERE pubkey=?", (pubkey,)).fetchone()
        return row["balance"] if row else 0


# --- escrow operations ---------------------------------------------------------

def create_and_fund(signer: str, payload: dict[str, Any], signature: str) -> str:
    _check_sig(signer, payload, signature)
    required = {"op", "payer", "payee", "arbiter", "amount", "task", "deadline"}
    if not required.issubset(payload) or payload["op"] != "create":
        raise LedgerError("payload missing fields or wrong op")
    if signer != payload["payer"]:
        raise LedgerError("only payer may create an escrow")
    amount = int(payload["amount"])
    if amount <= 0:
        raise LedgerError("amount must be positive")

    escrow_id = "esc_" + uuid.uuid4().hex[:12]
    with connect() as cx:
        bal = cx.execute("SELECT balance FROM agents WHERE pubkey=?", (signer,)).fetchone()
        if not bal or bal["balance"] < amount:
            raise LedgerError("payer has insufficient balance")
        cx.execute("UPDATE agents SET balance=balance-? WHERE pubkey=?", (amount, signer))
        # ensure payee and arbiter exist (so balances can be credited later)
        for k in ("payee", "arbiter"):
            cx.execute(
                "INSERT OR IGNORE INTO agents(pubkey,label,balance,created_at) VALUES (?,?,?,?)",
                (payload[k], None, 0, _now()),
            )
        head = _append_event(cx, escrow_id, "CREATE", signer, payload, signature)
        cx.execute(
            "INSERT INTO escrows(id,payer,payee,arbiter,amount,task,deadline,state,head_hash,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (escrow_id, payload["payer"], payload["payee"], payload["arbiter"],
             amount, payload["task"], int(payload["deadline"]), "FUNDED", head, _now()),
        )
    return escrow_id


def _load(cx, escrow_id: str):
    row = cx.execute("SELECT * FROM escrows WHERE id=?", (escrow_id,)).fetchone()
    if not row:
        raise LedgerError("escrow not found")
    return row


def deliver(signer: str, payload: dict[str, Any], signature: str) -> str:
    _check_sig(signer, payload, signature)
    if payload.get("op") != "deliver" or "escrow_id" not in payload or "proof" not in payload:
        raise LedgerError("payload requires op=deliver, escrow_id, proof")
    with connect() as cx:
        esc = _load(cx, payload["escrow_id"])
        if signer != esc["payee"]:
            raise LedgerError("only payee may mark delivered")
        if esc["state"] != "FUNDED":
            raise LedgerError(f"cannot deliver from state {esc['state']}")
        head = _append_event(cx, esc["id"], "DELIVER", signer, payload, signature)
        cx.execute("UPDATE escrows SET state='DELIVERED', head_hash=? WHERE id=?", (head, esc["id"]))
        return head


def release(signer: str, payload: dict[str, Any], signature: str) -> str:
    _check_sig(signer, payload, signature)
    if payload.get("op") != "release" or "escrow_id" not in payload:
        raise LedgerError("payload requires op=release, escrow_id")
    with connect() as cx:
        esc = _load(cx, payload["escrow_id"])
        if signer != esc["payer"]:
            raise LedgerError("only payer may release")
        if esc["state"] != "DELIVERED":
            raise LedgerError(f"cannot release from state {esc['state']}")
        head = _append_event(cx, esc["id"], "RELEASE", signer, payload, signature)
        cx.execute("UPDATE agents SET balance=balance+? WHERE pubkey=?", (esc["amount"], esc["payee"]))
        cx.execute("UPDATE escrows SET state='RELEASED', head_hash=? WHERE id=?", (head, esc["id"]))
        return head


def dispute(signer: str, payload: dict[str, Any], signature: str) -> str:
    _check_sig(signer, payload, signature)
    if payload.get("op") != "dispute" or "escrow_id" not in payload or "reason" not in payload:
        raise LedgerError("payload requires op=dispute, escrow_id, reason")
    with connect() as cx:
        esc = _load(cx, payload["escrow_id"])
        if signer != esc["payer"]:
            raise LedgerError("only payer may dispute")
        if esc["state"] != "DELIVERED":
            raise LedgerError(f"cannot dispute from state {esc['state']}")
        head = _append_event(cx, esc["id"], "DISPUTE", signer, payload, signature)
        cx.execute("UPDATE escrows SET state='DISPUTED', head_hash=? WHERE id=?", (head, esc["id"]))
        return head


def arbitrate(signer: str, payload: dict[str, Any], signature: str) -> str:
    _check_sig(signer, payload, signature)
    if payload.get("op") != "arbitrate" or "escrow_id" not in payload or "payee_bps" not in payload:
        raise LedgerError("payload requires op=arbitrate, escrow_id, payee_bps (0..10000), rationale")
    bps = int(payload["payee_bps"])
    if not 0 <= bps <= 10_000:
        raise LedgerError("payee_bps must be 0..10000")
    with connect() as cx:
        esc = _load(cx, payload["escrow_id"])
        if signer != esc["arbiter"]:
            raise LedgerError("only the named arbiter may arbitrate")
        if esc["state"] != "DISPUTED":
            raise LedgerError(f"cannot arbitrate from state {esc['state']}")
        head = _append_event(cx, esc["id"], "ARBITRATE", signer, payload, signature)
        to_payee = esc["amount"] * bps // 10_000
        to_payer = esc["amount"] - to_payee
        if to_payee:
            cx.execute("UPDATE agents SET balance=balance+? WHERE pubkey=?", (to_payee, esc["payee"]))
        if to_payer:
            cx.execute("UPDATE agents SET balance=balance+? WHERE pubkey=?", (to_payer, esc["payer"]))
        cx.execute("UPDATE escrows SET state='ARBITRATED', head_hash=? WHERE id=?", (head, esc["id"]))
        return head


# --- reads ---------------------------------------------------------------------

def get_escrow(escrow_id: str) -> dict[str, Any]:
    with connect() as cx:
        row = _load(cx, escrow_id)
        return dict(row)


def get_events(escrow_id: str) -> list[dict[str, Any]]:
    with connect() as cx:
        rows = cx.execute(
            "SELECT seq,event_hash,prev_hash,kind,actor,payload,signature,ts "
            "FROM events WHERE escrow_id=? ORDER BY seq", (escrow_id,)
        ).fetchall()
    return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]


def verify_chain(escrow_id: str) -> dict[str, Any]:
    """Replay events from scratch; return {ok, head_hash, events_checked}."""
    events = get_events(escrow_id)
    prev = GENESIS_PREV
    for e in events:
        body = {"seq": e["seq"], "kind": e["kind"], "actor": e["actor"], "payload": e["payload"], "prev_hash": prev}
        recomputed = sha256_hex(canonical_json(body))
        if recomputed != e["event_hash"] or e["prev_hash"] != prev:
            return {"ok": False, "broken_at_seq": e["seq"], "events_checked": e["seq"]}
        if not verify(e["actor"], e["payload"], e["signature"]):
            return {"ok": False, "bad_signature_at_seq": e["seq"], "events_checked": e["seq"]}
        prev = recomputed
    with connect() as cx:
        head_hash = _load(cx, escrow_id)["head_hash"]
    return {"ok": prev == head_hash, "head_hash": head_hash, "events_checked": len(events)}
