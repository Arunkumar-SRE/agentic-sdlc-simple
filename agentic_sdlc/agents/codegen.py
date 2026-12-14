"""
Code Generation Agent.

Greenfield: writes the service into project/. Offline, the "model" is a
reference implementation: the URL shortener in url_shortener/app. That keeps
the demo repeatable with no API key, and the orchestration, checks and repair
loop around it are exactly the same as with a real model.

Brownfield: applies the planned edits to the COPY of the repository in
project/ and writes a unified diff (docs/PATCH.diff) for a human to review.
Every edit names the exact text it expects to find. If that text is not
there exactly once, the code changed since the analysis, and the agent stops
instead of guessing.

Repair loop: when the validator rejects an attempt it publishes its findings
as `validation_feedback`; the next attempt reads them. `--inject-fault` makes
the FIRST attempt leave out the expiry check on purpose, so the demo can show
the tests catching a real bug and the repair round fixing it.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from ..models import RunContext, Task
from .base import Agent, NeedsHuman

REFERENCE = Path(__file__).resolve().parents[2] / "url_shortener"
SERVICE_FILES = ["app/__init__.py", "app/database.py", "app/models.py", "app/schemas.py", "app/services.py",
                 "app/metrics.py", "app/ratelimit.py", "app/ops.py", "app/main.py", "pytest.ini"]
REQUIREMENTS = "fastapi>=0.115\nuvicorn>=0.30\nsqlalchemy>=2.0\npydantic>=2.6\nhttpx>=0.27\npytest>=8\n"

# The bug planted by --inject-fault: expired links would still redirect.
EXPIRY_CHECK = "    if url.expires_at and url.expires_at <= models.utcnow():\n        raise LinkExpired()\n"


class CodeGenAgent(Agent):
    name = "codegen"

    def run(self, task: Task, ctx: RunContext) -> str:
        if ctx.requirement.scenario.value == "brownfield":
            return self._apply_change(ctx)
        return self._generate_service(ctx)

    # ---- greenfield --------------------------------------------------------
    def _generate_service(self, ctx: RunContext) -> str:
        feedback = ctx.read("validation_feedback")
        inject = ctx.read("inject_fault") and not feedback  # only on the first attempt
        for rel in SERVICE_FILES:
            content = (REFERENCE / rel).read_text(encoding="utf-8")
            if inject and rel == "app/services.py":
                content = content.replace(EXPIRY_CHECK, "")
            self.write(ctx, f"project/{rel}", content, "code" if rel.endswith(".py") else "config")
        self.write(ctx, "project/requirements.txt", REQUIREMENTS, "config")
        if inject:
            return f"{len(SERVICE_FILES)} files generated (demo fault: expiry check left out)"
        if feedback:
            return f"{len(SERVICE_FILES)} files regenerated using {len(feedback)} validator finding(s)"
        return f"{len(SERVICE_FILES)} service files generated"

    # ---- brownfield --------------------------------------------------------
    def _apply_change(self, ctx: RunContext) -> str:
        originals: dict[str, str] = {}
        current: dict[str, str] = {}
        for rel, find, replace in MAX_CLICKS_EDITS:
            if rel not in current:  # always start from the untouched original, so a repair round can redo the edits
                originals[rel] = current[rel] = (ctx.repo_dir / rel).read_text(encoding="utf-8")
            if current[rel].count(find) != 1:
                raise NeedsHuman(f"planned edit does not match {rel}: the code changed since the analysis")
            current[rel] = current[rel].replace(find, replace)

        diff: list[str] = []
        for rel, updated in current.items():
            self.write(ctx, f"project/{rel}", updated, "code")
            diff += difflib.unified_diff(originals[rel].splitlines(keepends=True), updated.splitlines(keepends=True),
                                         fromfile=f"a/{rel}", tofile=f"b/{rel}")
        self.write(ctx, "docs/PATCH.diff", "".join(diff), "patch")
        return f"{len(MAX_CLICKS_EDITS)} edits applied to {len(current)} files; diff in docs/PATCH.diff"


# The max_clicks change. Each edit: (file, exact text expected, replacement).
MAX_CLICKS_EDITS = [
    ("app/models.py",
     "    expires_at = Column(DateTime, nullable=True)\n",
     "    expires_at = Column(DateTime, nullable=True)\n"
     "    max_clicks = Column(Integer, nullable=True)  # NULL = unlimited\n"
     "    click_count = Column(Integer, nullable=False, default=0, server_default=\"0\")\n"),
    ("app/schemas.py",
     "    expires_at: Optional[datetime] = Field(None, description=\"ISO-8601; must be in the future. "
     "Naive values are treated as UTC.\")\n",
     "    expires_at: Optional[datetime] = Field(None, description=\"ISO-8601; must be in the future. "
     "Naive values are treated as UTC.\")\n"
     "    max_clicks: Optional[int] = Field(None, ge=1, description=\"Redirect limit; unset means unlimited.\")\n"),
    ("app/schemas.py",
     "    created_at: datetime\n    expires_at: Optional[datetime] = None\n\n\nclass ClickEvent",
     "    created_at: datetime\n    expires_at: Optional[datetime] = None\n    max_clicks: Optional[int] = None\n\n\n"
     "class ClickEvent"),
    ("app/schemas.py",
     "    last_accessed: Optional[datetime] = None\n",
     "    last_accessed: Optional[datetime] = None\n    max_clicks: Optional[int] = None\n"
     "    remaining_clicks: Optional[int] = None\n"),
    ("app/services.py",
     "from sqlalchemy import desc, func, select\n",
     "from sqlalchemy import desc, func, select, update\n"),
    ("app/services.py",
     "class LinkExpired(ServiceError):\n    status_code, detail = 410, \"Short URL expired\"\n",
     "class LinkExpired(ServiceError):\n    status_code, detail = 410, \"Short URL expired\"\n\n\n"
     "class LinkExhausted(ServiceError):\n    status_code, detail = 410, \"Short URL click limit reached\"\n"),
    ("app/services.py",
     "long_url=str(payload.long_url), expires_at=payload.expires_at)",
     "long_url=str(payload.long_url), expires_at=payload.expires_at,\n"
     "                         max_clicks=payload.max_clicks)"),
    ("app/services.py",
     "            expires_at=url.expires_at,\n        )\n",
     "            expires_at=url.expires_at,\n            max_clicks=url.max_clicks,\n        )\n"),
    ("app/services.py",
     "    long_url, url_id = url.long_url, url.id  # capture before commit expires the instance\n",
     "    long_url, url_id, limited = url.long_url, url.id, url.max_clicks is not None  # capture before commit\n"
     "    if limited:\n"
     "        # Check and count in ONE statement, so parallel redirects cannot go over the limit.\n"
     "        consumed = db.execute(update(models.URL)\n"
     "                              .where(models.URL.id == url_id, models.URL.click_count < models.URL.max_clicks)\n"
     "                              .values(click_count=models.URL.click_count + 1))\n"
     "        db.commit()\n"
     "        if consumed.rowcount == 0:\n"
     "            metrics.inc(\"click_limit_reached_total\")\n"
     "            raise LinkExhausted()\n"),
    ("app/services.py",
     "        last_accessed=last,\n",
     "        last_accessed=last,\n        max_clicks=url.max_clicks,\n"
     "        remaining_clicks=None if url.max_clicks is None else max(url.max_clicks - url.click_count, 0),\n"),
]
