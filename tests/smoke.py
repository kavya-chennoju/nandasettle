"""End-to-end smoke test of the API + signing + hash chain — no LLM needed.

Run:
    uvicorn escrow.main:app --port 8000 &
    python tests/smoke.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import httpx
from nacl.signing import SigningKey

BASE = os.environ.get("ESCROW_BASE_URL", "http://127.0.0.1:8000")


def canon(p): return json.dumps(p, sort_keys=True, separators=(",", ":")).encode()


def signed(sk: SigningKey, payload: dict) -> dict:
    return {
        "payload": payload,
        "signer": sk.verify_key.encode().hex(),
        "signature": sk.sign(canon(payload)).signature.hex(),
    }


def post(path: str, body: dict) -> dict:
    r = httpx.post(BASE + path, json=body, timeout=10)
    if r.status_code >= 300:
        raise AssertionError(f"POST {path} → {r.status_code} {r.text}")
    return r.json()


def get(path: str) -> dict:
    r = httpx.get(BASE + path, timeout=10)
    r.raise_for_status()
    return r.json()


def assert_eq(actual, expected, msg=""):
    assert actual == expected, f"{msg}: expected {expected!r}, got {actual!r}"


def make_agent(label: str) -> tuple[SigningKey, str]:
    sk = SigningKey.generate()
    pk = sk.verify_key.encode().hex()
    post("/agents/register", {"pubkey": pk, "label": label})
    return sk, pk


def run() -> None:
    print(f"[smoke] base={BASE}")
    print(f"[smoke] health: {get('/health')}")

    # ----- happy path -----
    print("\n[smoke] === happy path ===")
    payer_sk,   payer   = make_agent("test-payer-A")
    payee_sk,   payee   = make_agent("test-payee-A")
    arbiter_sk, arbiter = make_agent("test-arbiter-A")

    post("/faucet", {"pubkey": payer, "amount": 1000})
    assert_eq(get(f"/agents/{payer}/balance")["balance"], 1000, "faucet")

    create_payload = {
        "op": "create", "payer": payer, "payee": payee, "arbiter": arbiter,
        "amount": 250, "task": "haiku about consensus", "deadline": int(time.time()) + 3600,
    }
    esc = post("/escrows", signed(payer_sk, create_payload))
    eid = esc["escrow_id"]
    print(f"  created {eid}, state={esc['state']}")
    assert_eq(esc["state"], "FUNDED")
    assert_eq(get(f"/agents/{payer}/balance")["balance"], 750, "payer debited")

    post(f"/escrows/{eid}/deliver", signed(payee_sk, {
        "op": "deliver", "escrow_id": eid, "proof": "inline:chains of state / cryptographic truth / consensus emerges"
    }))
    assert_eq(get(f"/escrows/{eid}")["state"], "DELIVERED")

    post(f"/escrows/{eid}/release", signed(payer_sk, {"op": "release", "escrow_id": eid}))
    assert_eq(get(f"/escrows/{eid}")["state"], "RELEASED")
    assert_eq(get(f"/agents/{payee}/balance")["balance"], 250, "payee credited")

    v = get(f"/escrows/{eid}/verify")
    print(f"  verify: {v}")
    assert v["ok"], "happy-path chain broken"
    assert_eq(v["events_checked"], 3)

    # ----- dispute path -----
    print("\n[smoke] === dispute path ===")
    payer_sk,   payer   = make_agent("test-payer-B")
    payee_sk,   payee   = make_agent("test-payee-B")
    arbiter_sk, arbiter = make_agent("test-arbiter-B")
    post("/faucet", {"pubkey": payer, "amount": 1000})

    esc = post("/escrows", signed(payer_sk, {
        "op": "create", "payer": payer, "payee": payee, "arbiter": arbiter,
        "amount": 400, "task": "5min SRT transcript", "deadline": int(time.time()) + 3600,
    }))
    eid = esc["escrow_id"]

    post(f"/escrows/{eid}/deliver", signed(payee_sk, {
        "op": "deliver", "escrow_id": eid, "proof": "inline:00:00 hello (rest missing)"
    }))
    post(f"/escrows/{eid}/dispute", signed(payer_sk, {
        "op": "dispute", "escrow_id": eid, "reason": "only first 30s delivered"
    }))
    post(f"/escrows/{eid}/arbitrate", signed(arbiter_sk, {
        "op": "arbitrate", "escrow_id": eid, "payee_bps": 1000,
        "rationale": "approx 10% of contracted work delivered"
    }))
    assert_eq(get(f"/escrows/{eid}")["state"], "ARBITRATED")
    assert_eq(get(f"/agents/{payee}/balance")["balance"], 40,  "payee got 10% (40 of 400)")
    assert_eq(get(f"/agents/{payer}/balance")["balance"], 960, "payer refunded 90% (1000-400+360)")

    v = get(f"/escrows/{eid}/verify")
    print(f"  verify: {v}")
    assert v["ok"] and v["events_checked"] == 4

    # ----- negative: invalid sig -----
    print("\n[smoke] === negative cases ===")
    wrong_sk, _ = make_agent("test-wrong")
    bad = {
        "payload": {"op": "release", "escrow_id": eid},
        "signer": payer,                              # claims to be payer
        "signature": wrong_sk.sign(canon({"op": "release", "escrow_id": eid})).signature.hex(),
    }
    r = httpx.post(f"{BASE}/escrows/{eid}/release", json=bad, timeout=10)
    assert r.status_code == 400 and "invalid signature" in r.text, f"expected invalid sig, got {r.status_code} {r.text}"
    print("  ✓ rejected forged signature")

    # ----- negative: wrong role -----
    payer_sk_C, payer_C = make_agent("test-payer-C")
    payee_sk_C, payee_C = make_agent("test-payee-C")
    arbiter_sk_C, arbiter_C = make_agent("test-arbiter-C")
    post("/faucet", {"pubkey": payer_C, "amount": 100})
    esc = post("/escrows", signed(payer_sk_C, {
        "op": "create", "payer": payer_C, "payee": payee_C, "arbiter": arbiter_C,
        "amount": 50, "task": "x", "deadline": int(time.time()) + 3600,
    }))
    eid_C = esc["escrow_id"]
    # payer tries to deliver — should fail (only payee may)
    r = httpx.post(f"{BASE}/escrows/{eid_C}/deliver", json=signed(payer_sk_C, {
        "op": "deliver", "escrow_id": eid_C, "proof": "x",
    }), timeout=10)
    assert r.status_code == 400 and "only payee" in r.text, f"expected role error, got {r.text}"
    print("  ✓ rejected wrong-role action")

    print("\n[smoke] ALL CHECKS PASSED")


if __name__ == "__main__":
    try:
        httpx.get(f"{BASE}/health", timeout=2).raise_for_status()
    except Exception:
        sys.exit(f"escrow service not reachable at {BASE} — start it first")
    run()
