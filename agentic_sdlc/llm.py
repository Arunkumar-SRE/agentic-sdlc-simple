"""
LLM access, behind one small interface.

Why an interface?
  * The demo must run anywhere, offline and repeatably (CI, a reviewer's
    laptop). So the default is a deterministic "offline" mode that uses
    rules and templates.
  * When an API key is present, agents can ask Claude for richer analysis.
    Every LLM answer is treated as untrusted: it must parse as JSON and pass
    a schema check, otherwise the agent falls back to the offline result.
    That is one of the system's guardrails.

Enable with:  pip install anthropic  and  `ant auth login` (or set ANTHROPIC_API_KEY),
then run with  --llm claude
"""

from __future__ import annotations

import json
import os
from typing import Any, Protocol


class LLM(Protocol):
    name: str

    def complete_json(self, system: str, prompt: str) -> dict[str, Any] | None:
        """Return parsed JSON, or None if the model is unavailable or the answer was unusable."""
        ...


class OfflineLLM:
    """No model calls. Agents use their built-in rules instead."""
    name = "offline"

    def complete_json(self, system: str, prompt: str) -> dict[str, Any] | None:
        return None


class ClaudeLLM:
    """Calls Claude through the official Anthropic SDK."""
    name = "claude"

    def __init__(self, model: str | None = None) -> None:
        import anthropic  # imported here so offline mode needs no extra package

        self._anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("AGENTIC_SDLC_MODEL", "claude-opus-5-5")

    def complete_json(self, system: str, prompt: str) -> dict[str, Any] | None:
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                thinking={"type": "adaptive"},
                output_config={"effort": "medium"},
                # if a request is declined, retry it on a fallback model server-side
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=system + "\nAnswer with a single JSON object and nothing else.",
                messages=[{"role": "user", "content": prompt}],
            )
        except self._anthropic.APIError as exc:  # network, auth, rate limit...
            print(f"[llm] call failed, using offline rules: {exc.__class__.__name__}")
            return None

        if response.stop_reason in ("refusal", "max_tokens"):
            return None
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        # tolerate ```json fences
        if text.startswith("```"):
            text = text.strip("`").removeprefix("json").strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None


def get_llm(kind: str) -> LLM:
    if kind == "claude":
        try:
            return ClaudeLLM()
        except Exception as exc:  # SDK missing or no credentials
            print(f"[llm] Claude unavailable ({exc}); continuing in offline mode")
    return OfflineLLM()
