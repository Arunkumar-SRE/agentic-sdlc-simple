# Agentic SDLC: requirement in, reviewed engineering output out

You type a software requirement in plain English. A small team of agents turns it into a
reviewed result: a clear problem statement, a task plan, a design, an API contract, working
code, tests that actually run, documentation, a risk review and a one-page engineering summary.
A human approves the plan and the release.

The required use case, a URL shortener, is included both as the thing the agents build and as a
real service you can run.

No API key is needed. By default the agents run offline and give the same result every time.

---

## Try it in 3 minutes

You need Python 3.11 or newer.

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
.\.venv\Scripts\python.exe -m agentic_sdlc demo --auto-approve
```

**macOS / Linux**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest                                   # 28 tests
python -m agentic_sdlc demo --auto-approve
```

The demo runs five scenarios and ends with this table:

```
Scenario            outcome       expected
1-greenfield        completed     completed  OK
2-brownfield        completed     completed  OK
3-ambiguous         needs_human   needs_human  OK
4-recovery          completed     completed  OK
5-out-of-domain     needs_human   needs_human  OK
```

Every scenario's full output is already saved in [`examples/`](examples), so you can read the
results without running anything. Start with `examples/1-greenfield/ENGINEERING_SUMMARY.md`.

---

## Run your own requirement

```bash
python -m agentic_sdlc run -r "Build a scalable URL shortener service with APIs, persistence, and analytics."
```

It stops twice and asks `Approve? [y/N]`: once for the plan and once before release. Output goes
to `runs/latest/`.

Useful options:

| Option | What it does |
|---|---|
| `--auto-approve` / `--reject` | Answer every human gate automatically (for demos and CI) |
| `--inject-fault` | Plant a bug in the first code attempt, to watch the system catch and repair it |
| `--repo PATH` | The existing codebase for a change request (default: `url_shortener/`) |
| `--max-repairs N` | How many repair rounds are allowed after validation fails (default 2) |
| `--llm claude` | Use Claude (`claude-opus-5-5`) to enrich the requirement analysis. Needs `ANTHROPIC_API_KEY` or `ant auth login` |

---

## The five example scenarios

| Folder | Requirement | What it shows |
|---|---|---|
| `1-greenfield` | "Build a scalable URL shortener service with APIs, persistence, and analytics." | Full flow: plan, parallel steps, code, 19 tests passing, contract check |
| `2-brownfield` | "Add a max_clicks limit per link; once reached, redirects return 410…" | Reads the existing code, finds the impacted modules and request flows, edits a copy, adds tests, keeps the old API working |
| `3-ambiguous` | "Make links better and track stuff." | Does not guess: stops and asks three specific questions |
| `4-recovery` | Same as greenfield, with a planted bug | A test catches the bug, the code step re-runs, and the second attempt passes |
| `5-out-of-domain` | "Build a todo list REST API…" | Says honestly that it only knows URL shorteners and stops, instead of faking it |

Each run folder holds:

- `ENGINEERING_SUMMARY.md`: plan and rationale, generated files, risks, validation, assumptions and limitations
- `docs/`: requirement analysis, design, validation report, risk review (and for a change: codebase map, impact analysis, patch)
- `api/`: the planned API contract and the API the code really serves
- `project/`: the generated service and its tests
- `plan.json` and `run_log.jsonl`: every task, wave, retry and approval, for audit

---

## The URL shortener service

`url_shortener/` is a working FastAPI service.

```bash
cd url_shortener
uvicorn app.main:app --reload      # then open http://127.0.0.1:8000/docs
```

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/urls` | Create a short link (optional custom alias and expiry) |
| `GET /{code}` | Redirect (302) and record the click |
| `GET /api/v1/urls/{code}/analytics` | Total clicks, clicks per day, top referrers |
| `GET /health`, `GET /ready` | Liveness and readiness |
| `GET /metrics`, `GET /ops/golden-signals`, `GET /ops/dashboard` | Latency, traffic, errors, saturation, with SLOs and error budgets |

Main design choices: random 7-character codes with a database UNIQUE constraint (safe across many
servers), 302 redirects so every click is counted, click recording that never breaks a redirect,
and a per-client rate limit. Settings: `DATABASE_URL` (SQLite by default, Postgres in production)
and `RATE_LIMIT_PER_MIN`.

Windows extras: `scripts\demo_url_shortener.ps1` calls every endpoint for you, and
`scripts\golden_signals_report.py` puts load on the service and checks the four SLOs.

---

## How the assignment's asks are covered

| Ask | Where |
|---|---|
| Requirement understanding | `agents/requirement.py`; output in `docs/REQUIREMENT_ANALYSIS.md` |
| Task decomposition with dependencies | `agents/planner.py`; the graph is drawn in every summary |
| Codebase reasoning (brownfield) | `agents/codebase.py`; `docs/CODEBASE_MAP.md` and `docs/IMPACT_ANALYSIS.md` |
| Orchestration, parallel steps, recovery | `orchestrator.py` |
| Code, API contract, tests, docs | `agents/architect.py`, `codegen.py`, `testgen.py`, `review.py` |
| Validation, risks, guardrails | `agents/validator.py`, `agents/review.py`, `guardrails.py` |
| Controlled autonomy | Human gates for plan and release; the run stops on blocking questions |
| Engineering summary | `summary.py`; `ENGINEERING_SUMMARY.md` in every run |
| Architecture overview | [HOW_IT_WORKS.md](HOW_IT_WORKS.md) |

---

## Assumptions and limitations

- **Offline by default.** The offline mode builds the URL shortener from a reviewed reference
  implementation, so the demo is repeatable and free. That means it only knows URL shorteners, and
  it says so (scenario 5) rather than pretending.
- **Claude mode is narrow on purpose.** With `--llm claude`, Claude improves the requirement
  analysis; its answer is checked against a fixed shape before it is used. Code still comes from
  the reference, and every result is checked by really running the tests.
- **The brownfield example knows one change well** (max_clicks). Other change requests get a full
  impact analysis and then stop for a human.
- **Single machine.** Tasks run in parallel threads. A production version would run on a durable
  workflow engine with saved checkpoints.

## Project layout

```
agentic_sdlc/        the agentic workflow (about 1,700 lines of plain Python)
  orchestrator.py    runs the plan: waves, retries, repair loop, human gates
  agents/            one small file per agent
  guardrails.py      sandbox writes, risky-code scan
  summary.py         writes ENGINEERING_SUMMARY.md
url_shortener/       the real service and its 12 tests
tests/               16 tests for the workflow itself
examples/            saved output of the five scenarios
scripts/             Windows setup and demo scripts, load report
```
