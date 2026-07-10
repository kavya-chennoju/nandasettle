"""End-to-end demo: 3 autonomous agents run the happy path AND the dispute path.

Usage:
    # 1. start the server in another shell:
    #    uvicorn escrow.main:app --port 8000
    # 2. export ANTHROPIC_API_KEY=...
    # 3. python demo/run_demo.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "demo"))

from agents import Agent  # noqa: E402

BASE = os.environ.get("ESCROW_BASE_URL", "http://127.0.0.1:8000")


def banner(s: str) -> None:
    print("\n" + "=" * 70)
    print("  " + s)
    print("=" * 70)


def fetch_skill() -> str:
    r = httpx.get(f"{BASE}/skill.md", timeout=10)
    r.raise_for_status()
    return r.text


def fund(agent: Agent, amount: int) -> None:
    httpx.post(f"{BASE}/faucet", json={"pubkey": agent.pubkey_hex, "amount": amount}, timeout=10).raise_for_status()


def show_balances(*agents: Agent) -> None:
    for a in agents:
        bal = httpx.get(f"{BASE}/agents/{a.pubkey_hex}/balance", timeout=10).json()["balance"]
        print(f"  {a.name:10s}  balance={bal}")


def verify_chain(escrow_id: str) -> None:
    r = httpx.get(f"{BASE}/escrows/{escrow_id}/verify", timeout=10).json()
    print(f"  chain verify → {r}")
    assert r["ok"], f"hash chain broken! {r}"


def scenario_happy_path() -> None:
    banner("SCENARIO A — happy path (3 agents, autonomous)")
    skill = fetch_skill()
    buyer   = Agent.new("BuyerBot",   "payer",   BASE, skill)
    seller  = Agent.new("SellerBot",  "payee",   BASE, skill)
    arbiter = Agent.new("ArbiterBot", "arbiter", BASE, skill)
    fund(buyer, 1000)

    print(f"\n  payer={buyer.pubkey_hex[:16]}…  payee={seller.pubkey_hex[:16]}…  arbiter={arbiter.pubkey_hex[:16]}…")
    show_balances(buyer, seller, arbiter)

    # 1. Buyer creates + funds an escrow
    print("\n[step 1] Buyer creates escrow for 'write a haiku about consensus'")
    buyer_answer = buyer.decide(
        "Create a NEW escrow. Task: 'Write a 3-line haiku about distributed consensus.' "
        f"Amount: 250 credits. Payee: {seller.pubkey_hex}. Arbiter: {arbiter.pubkey_hex}. "
        f"Deadline: {int(time.time()) + 3600}. After it succeeds, reply with the escrow_id on a single line."
    )
    escrow_id = next((tok for tok in buyer_answer.split() if tok.startswith("esc_")), None)
    assert escrow_id, f"buyer did not return an escrow_id: {buyer_answer!r}"
    print(f"  → escrow_id={escrow_id}")

    # 2. Seller delivers
    print("\n[step 2] Seller produces work and marks delivered")
    seller.decide(
        f"There is a new escrow assigned to you as payee: {escrow_id}. "
        "Inspect it. The task asks for a haiku. Compose one (3 lines, 5-7-5), then "
        "deliver it: set 'proof' to a string of the form 'inline:<your haiku>'."
    )

    # 3. Buyer inspects + releases
    print("\n[step 3] Buyer reviews delivery and releases funds")
    buyer.decide(
        f"Escrow {escrow_id} has been delivered. Fetch it, look at the latest event's proof. "
        "Assume the haiku is acceptable. Release the funds."
    )

    verify_chain(escrow_id)
    show_balances(buyer, seller, arbiter)
    print("\n  ✓ Seller should now hold 250 credits.")


def scenario_dispute() -> None:
    banner("SCENARIO B — disputed delivery, arbiter rules")
    skill = fetch_skill()
    buyer   = Agent.new("BuyerBot2",   "payer",   BASE, skill)
    seller  = Agent.new("SellerBot2",  "payee",   BASE, skill)
    arbiter = Agent.new("ArbiterBot2", "arbiter", BASE, skill)
    fund(buyer, 1000)

    print("\n[step 1] Buyer creates escrow for a structured transcription task")
    buyer_answer = buyer.decide(
        "Create a NEW escrow. Task: 'Transcribe a 5-minute audio file and return SRT with timestamps.' "
        f"Amount: 400 credits. Payee: {seller.pubkey_hex}. Arbiter: {arbiter.pubkey_hex}. "
        f"Deadline: {int(time.time()) + 3600}. Reply with the escrow_id on a single line."
    )
    escrow_id = next((tok for tok in buyer_answer.split() if tok.startswith("esc_")), None)
    assert escrow_id, f"buyer did not return an escrow_id: {buyer_answer!r}"
    print(f"  → escrow_id={escrow_id}")

    print("\n[step 2] Seller delivers DELIBERATELY POOR work (truncated transcript)")
    seller.decide(
        f"Escrow {escrow_id} is assigned to you. The task asked for a 5-minute SRT transcript. "
        "Deliver a deliberately incomplete result: set 'proof' to "
        "'inline:00:00:00 --> 00:00:30 hello world (REST OF AUDIO NOT TRANSCRIBED)'."
    )

    print("\n[step 3] Buyer reviews → DISPUTES")
    buyer.decide(
        f"Escrow {escrow_id} has been delivered. Fetch it and inspect the latest event proof. "
        "If the delivery is clearly incomplete, DISPUTE with a short reason. Do NOT release."
    )

    print("\n[step 4] Arbiter inspects evidence and rules (partial credit)")
    arbiter.decide(
        f"Escrow {escrow_id} is in dispute and YOU are the arbiter. "
        "Fetch the escrow, fetch its events. Read the original task in the CREATE event "
        "and the proof in the DELIVER event. Decide a fair payee_bps split (0-10000) — "
        "the seller did ~10% of the work, so award ~1000 bps. Submit your arbitration with a brief rationale."
    )

    verify_chain(escrow_id)
    show_balances(buyer, seller, arbiter)
    print("\n  ✓ Buyer refunded ~90%, Seller paid ~10%.")


if __name__ == "__main__":
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("set ANTHROPIC_API_KEY first")
    try:
        httpx.get(f"{BASE}/health", timeout=2).raise_for_status()
    except Exception:
        sys.exit(f"escrow service not reachable at {BASE} — start it with: uvicorn escrow.main:app --port 8000")
    scenario_happy_path()
    scenario_dispute()
    banner("DONE")
