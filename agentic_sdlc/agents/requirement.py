"""
Requirement Agent: turns free text into a clear engineering problem.

It decides three things:
  1. Scenario   greenfield (build new), brownfield (change existing code),
                or ambiguous (too unclear to build safely)
  2. Domain     which system this is about. Offline, the demo knows one:
                "url_shortener"
  3. Gaps       what the text leaves open. Each gap gets a default
                assumption and a risk: "low" means we may assume it and say
                so; "high" means a human must answer before any code is written

Offline mode uses simple keyword rules you can read below. With --llm claude,
Claude also reviews the text, and any extra gaps it finds are added only if
its answer passes a schema check (see _enrich_with_llm).
"""

from __future__ import annotations

import re

from ..models import Ambiguity, Requirement, Scenario
from .base import Agent

BROWNFIELD_WORDS = r"\b(existing|current|legacy|fix|bug|enhance|refactor|extend|migrate)\b"
VAGUE_WORDS = r"\b(better|faster|improve|stuff|something|somehow|nicer|robust|modern|optimi[sz]e)\b"
CONCRETE_WORDS = r"\b(api|apis|endpoint|expir\w*|analytics|persist\w*|alias|limit|max_clicks|redirect\w*|service|rest)\b"
URL_SHORTENER_WORDS = r"\b(url shortener|short(en)? (url|link)s?|shorten\w*|short links?)\b"


class RequirementAgent(Agent):
    name = "requirement"

    def analyze(self, text: str) -> Requirement:
        lowered = text.lower()
        req = Requirement(raw_text=text.strip())
        req.domain = "url_shortener" if re.search(URL_SHORTENER_WORDS + r"|\blinks?\b", lowered) else None

        vague = re.findall(VAGUE_WORDS, lowered)
        concrete = re.search(CONCRETE_WORDS, lowered) or re.search(r"\d", lowered)

        if vague and not concrete:
            req.scenario = Scenario.AMBIGUOUS        # mostly open words, nothing we could test
            self._ambiguous(req, vague)
        elif re.search(BROWNFIELD_WORDS, lowered):     # "existing", "enhance", "fix" ...
            req.scenario = Scenario.BROWNFIELD
            self._brownfield(req, lowered)
        else:
            req.scenario = Scenario.GREENFIELD
            self._greenfield(req)

        self._enrich_with_llm(req)
        req.assumptions = [a.default_assumption for a in req.ambiguities if a.risk == "low"]
        return req

    # ---- greenfield: the mandatory use case -------------------------------
    def _greenfield(self, req: Requirement) -> None:
        if req.domain != "url_shortener":
            req.ambiguities.append(Ambiguity(
                "domain", "Offline mode only knows how to build a URL shortener. "
                          "Should this run use a real model (--llm claude), or is a URL shortener what you need?",
                "Stop and ask", risk="high"))
            return
        req.problem_statement = (
            "Build an HTTP service that turns long URLs into short codes, redirects short codes to the long URL, "
            "stores links durably, and reports click analytics per link. Redirects are the hot path and must stay "
            "fast and available as traffic grows."
        )
        req.functional = [
            "Create a short link for an http(s) URL, with an optional custom alias and optional expiry time",
            "GET /{code} redirects to the long URL (404 unknown code, 410 expired)",
            "Record every redirect (time, referrer, user agent)",
            "Analytics per link: total clicks, last access, clicks per day, top referrers",
            "Health, readiness and Prometheus metrics endpoints for operations",
        ]
        req.non_functional = [
            "Redirect p99 latency under 100 ms at the service",
            "Redirect availability 99.9%; a failed analytics write must never break a redirect",
            "Short codes unique without coordination between replicas",
            "Input validation (only http/https URLs, safe aliases) and per-client rate limiting",
            "Stateless API tier so it can scale out behind a load balancer",
        ]
        req.ambiguities += [
            Ambiguity("scale", "What traffic should we size for?",
                      "About 1,000 redirects per second at peak and 10 million links"),
            Ambiguity("analytics", "Which analytics are needed?",
                      "Total clicks, last access, clicks per day and top referrers; no geo or device data"),
            Ambiguity("datastore", "Which database?",
                      "SQLite for the prototype; PostgreSQL in production through DATABASE_URL"),
            Ambiguity("redirect type", "Permanent (301) or temporary (302) redirects?",
                      "302, so browsers do not cache it and every click is counted"),
            Ambiguity("auth", "Who may create links?",
                      "No login in the prototype; creation is rate-limited instead"),
        ]
        req.out_of_scope = ["User accounts and a web UI", "Custom domains", "Malware scanning of target URLs (listed as a risk)"]

    # ---- brownfield: change the existing service --------------------------
    def _brownfield(self, req: Requirement, lowered: str) -> None:
        req.problem_statement = "Change the existing URL shortener safely: " + req.raw_text
        if re.search(r"max_clicks|click limit|limit .*clicks?", lowered):
            req.functional += [
                "A link may be created with max_clicks = N; it redirects N times, then answers 410",
                "Analytics report max_clicks and remaining_clicks",
            ]
            req.ambiguities.append(Ambiguity(
                "default limit", "Do existing and new links get a limit by default?",
                "No: max_clicks is optional and links without it stay unlimited"))
        req.non_functional = [
            "Backward compatible: existing requests and responses keep working",
            "Safe under concurrent redirects: the limit is never exceeded",
            "All existing tests still pass (regression)",
        ]
        if not req.functional:
            req.ambiguities.append(Ambiguity(
                "change scope", "Offline mode knows one brownfield change (a max_clicks limit). "
                                "Which behaviour should change?", "Stop and ask", risk="high"))

    # ---- ambiguous: stop and ask ------------------------------------------
    def _ambiguous(self, req: Requirement, vague: list[str]) -> None:
        req.problem_statement = "Not buildable yet: the request has no concrete change or measurable goal."
        words = ", ".join(sorted(set(vague)))
        req.ambiguities += [
            Ambiguity("goal", f"The request uses open words ({words}). Which outcome matters most: "
                              "speed, reliability, new features, or analytics?", "No safe default", risk="high"),
            Ambiguity("success", "What result would count as done (for example: redirect p99 under 50 ms, "
                                 "or clicks broken down by country)?", "No safe default", risk="high"),
            Ambiguity("tracking", "What should be tracked, and may it include personal data?",
                      "No safe default", risk="high"),
        ]

    # ---- optional: let Claude add anything the rules missed ---------------
    def _enrich_with_llm(self, req: Requirement) -> None:
        answer = self.llm.complete_json(
            system="You are a senior engineer reviewing a software requirement.",
            prompt=("List gaps in this requirement that block design. JSON: "
                    '{"ambiguities": [{"topic": str, "question": str, "default_assumption": str, '
                    '"risk": "low"|"high"}]}\n\nRequirement:\n' + req.raw_text),
        )
        if not answer:
            return
        known = {a.topic.lower() for a in req.ambiguities}
        for item in answer.get("ambiguities", [])[:5]:
            # schema check: untrusted model output must have exactly the fields we expect
            if not isinstance(item, dict) or item.get("risk") not in ("low", "high"):
                continue
            if not all(isinstance(item.get(k), str) and item[k] for k in ("topic", "question", "default_assumption")):
                continue
            if item["topic"].lower() not in known:
                req.ambiguities.append(Ambiguity(item["topic"][:60], item["question"][:300],
                                                 item["default_assumption"][:300], item["risk"]))
