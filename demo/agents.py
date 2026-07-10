"""Three autonomous agents driven by Claude tool-use.

Each agent's only spec is SKILL.md (fetched at startup from /skill.md).
Agents call the escrow service via one tool: http_request. The tool internally
signs requests with the agent's private key — keys never enter the model context.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

import httpx
from anthropic import Anthropic
from nacl.signing import SigningKey

MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-4-6")


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


@dataclass
class Agent:
    name: str
    role: str          # "payer" | "payee" | "arbiter"
    base_url: str
    seed_hex: str
    pubkey_hex: str
    skill_md: str
    client: Anthropic = field(default_factory=Anthropic)
    transcript: list[dict] = field(default_factory=list)

    @classmethod
    def new(cls, name: str, role: str, base_url: str, skill_md: str) -> "Agent":
        sk = SigningKey.generate()
        a = cls(
            name=name, role=role, base_url=base_url,
            seed_hex=sk.encode().hex(), pubkey_hex=sk.verify_key.encode().hex(),
            skill_md=skill_md,
        )
        # register with label so dashboards / debug show meaningful names
        httpx.post(f"{base_url}/agents/register",
                   json={"pubkey": a.pubkey_hex, "label": name}, timeout=10).raise_for_status()
        return a

    # --- the one tool the agent gets ----------------------------------------

    def _tool_schema(self) -> dict:
        return {
            "name": "http_request",
            "description": (
                "Call the AgentEscrow service. For state-changing endpoints the request "
                "body will be wrapped as a SignedRequest and signed with YOUR key — "
                "you just supply the payload. For GETs, leave payload null."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "method":  {"type": "string", "enum": ["GET", "POST"]},
                    "path":    {"type": "string", "description": "Path, e.g. /escrows or /escrows/esc_abc/deliver"},
                    "payload": {"type": ["object", "null"], "description": "Required for state-changing POSTs"},
                },
                "required": ["method", "path"],
            },
        }

    def _execute_tool(self, args: dict) -> str:
        method = args["method"]
        path = args["path"]
        url = self.base_url + path
        payload = args.get("payload")
        try:
            if method == "GET":
                r = httpx.get(url, timeout=10)
            else:
                if payload is None:
                    return json.dumps({"error": "POST requires a payload"})
                sig = SigningKey(bytes.fromhex(self.seed_hex)).sign(_canonical(payload)).signature.hex()
                body = {"payload": payload, "signer": self.pubkey_hex, "signature": sig}
                r = httpx.post(url, json=body, timeout=10)
            return json.dumps({"status": r.status_code, "body": r.json() if r.content else None})
        except Exception as e:
            return json.dumps({"error": f"{type(e).__name__}: {e}"})

    # --- one decision turn --------------------------------------------------

    def decide(self, situation: str, max_turns: int = 6) -> str:
        """Run an inner tool-use loop until the agent stops calling tools or hits the cap.
        Returns the agent's final text message."""
        system = (
            f"You are {self.name}, an autonomous agent acting in the role of '{self.role}' "
            f"in an escrow transaction. Your Ed25519 public key (your identity) is:\n"
            f"  {self.pubkey_hex}\n\n"
            "The only API spec you have is the following SKILL.md. Read it and act accordingly. "
            "When you call http_request, the tool signs payloads with YOUR key — never include "
            "signer/signature/seed yourself; just provide the payload. "
            "Be decisive: take the next correct action, then STOP. Do not explain at length.\n\n"
            "===== SKILL.md =====\n" + self.skill_md
        )
        messages: list[dict] = [{"role": "user", "content": situation}]
        for _ in range(max_turns):
            resp = self.client.messages.create(
                model=MODEL, max_tokens=1024, system=system,
                tools=[self._tool_schema()], messages=messages,
            )
            messages.append({"role": "assistant", "content": resp.content})
            tool_uses = [b for b in resp.content if b.type == "tool_use"]
            if not tool_uses:
                text = "".join(b.text for b in resp.content if b.type == "text").strip()
                self.transcript.append({"situation": situation, "answer": text})
                return text
            tool_results = []
            for tu in tool_uses:
                result = self._execute_tool(tu.input)
                tool_results.append({"type": "tool_result", "tool_use_id": tu.id, "content": result})
            messages.append({"role": "user", "content": tool_results})
        return "(agent exhausted turn budget)"
