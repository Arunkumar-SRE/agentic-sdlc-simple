"""
Codebase Agent (brownfield): understands an existing repository before anyone changes it.

analyze_codebase
    1. Copies the repository into the run folder. The original is never touched.
    2. Reads every Python file with Python's own parser (the `ast` module) and
       builds a map: functions, HTTP routes, database tables, and which
       service function each route calls.

impact_analysis
    Scores each module against the requirement's keywords, then follows the
    map to describe each affected request flow end to end, for example:
        GET /{short_code} -> redirect -> services.resolve_url -> models.URL (table urls)
"""

from __future__ import annotations

import ast
from pathlib import Path

from ..models import RunContext, Task
from .base import Agent

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv"}

# Requirement word -> code words that usually mean "this part is affected".
KEYWORD_HINTS = {
    "max_clicks": ["redirect", "resolve", "click", "create", "analytics", "urlcreate", "urlresponse", "url"],
    "limit": ["redirect", "resolve", "click"],
    "analytics": ["analytics", "click"],
    "expir": ["expires", "resolve", "create"],
    "link": ["create", "urlcreate", "urlresponse", "url"],   # a change to links in general
    "redirect": ["redirect", "resolve"],
    "click": ["click", "analytics"],
    "alias": ["alias", "create"],
}


class CodebaseAgent(Agent):
    name = "codebase"

    def run(self, task: Task, ctx: RunContext) -> str:
        if task.id == "analyze_codebase":
            return self._analyze(ctx)
        if task.id == "impact_analysis":
            return self._impact(ctx)
        raise ValueError(f"codebase agent cannot run {task.id}")

    # ---- 1. map the code ---------------------------------------------------
    def _analyze(self, ctx: RunContext) -> str:
        if ctx.repo_dir is None or not ctx.repo_dir.is_dir():
            raise ValueError("a brownfield run needs --repo pointing at an existing codebase")

        for path in sorted(ctx.repo_dir.rglob("*")):
            if path.is_file() and path.suffix in (".py", ".ini", ".txt", ".md") and not SKIP_DIRS & set(path.parts):
                rel = path.relative_to(ctx.repo_dir).as_posix()
                self.write(ctx, f"project/{rel}", path.read_text(encoding="utf-8"), "source")

        project = ctx.output_dir / "project"
        modules = {path.relative_to(project).as_posix(): _map_module(ast.parse(path.read_text(encoding="utf-8")))
                   for path in sorted(project.rglob("*.py"))}
        ctx.publish("code_map", modules)

        lines = ["# Codebase map", "", "Built from the code itself with Python's `ast` parser.", ""]
        for rel, info in modules.items():
            if not any(info.values()):
                continue
            lines.append(f"## `{rel}`")
            for route in info["routes"]:
                lines.append(f"- route `{route['method'].upper()} {route['path']}` -> `{route['handler']}`"
                             + (f" -> {', '.join(f'`{c}`' for c in route['calls'])}" if route["calls"] else ""))
            for table, cls in info["tables"].items():
                lines.append(f"- table `{table}` (class `{cls}`)")
            if info["classes"]:
                lines.append("- classes: " + ", ".join(f"`{c}`" for c in info["classes"]))
            if info["functions"]:
                lines.append("- functions: " + ", ".join(f"`{f}`" for f in info["functions"]))
            lines.append("")
        self.write(ctx, "docs/CODEBASE_MAP.md", "\n".join(lines), "doc")
        routes = sum(len(m["routes"]) for m in modules.values())
        return f"mapped {len(modules)} modules and {routes} routes"

    # ---- 2. what does this change touch? -----------------------------------
    def _impact(self, ctx: RunContext) -> str:
        modules = ctx.read("code_map", {})
        text = ctx.requirement.raw_text.lower()
        hints = sorted({h for key, words in KEYWORD_HINTS.items() if key in text for h in words})

        scores = {}
        for rel, info in modules.items():
            words = " ".join(info["functions"] + info["classes"]
                             + [r["path"] + " " + r["handler"] for r in info["routes"]]).lower()
            scores[rel] = sum(words.count(h) for h in hints)
        impacted = [rel for rel, score in sorted(scores.items(), key=lambda kv: -kv[1])
                    if score > 0 and "tests/" not in rel]

        # service function -> model classes it uses, so a flow can be followed down to the table
        uses = {fn: models for info in modules.values() for fn, models in info["model_use"].items()}
        tables = {cls: table for info in modules.values() for table, cls in info["tables"].items()}
        flows = []
        for info in modules.values():
            for r in info["routes"]:
                if not any(h in (r["path"] + r["handler"]).lower() for h in hints):
                    continue
                for call in r["calls"]:
                    used = uses.get(call.split(".")[-1], [])
                    data = ", ".join(f"`models.{m}` (table `{tables.get(m, '?')}`)" for m in used) or "no tables"
                    flows.append(f"`{r['method'].upper()} {r['path']}` -> `{r['handler']}` -> `{call}` -> {data}")
        tests = [rel for rel in modules if rel.rsplit("/", 1)[-1].startswith("test_")]

        ctx.publish("impact", {"files": impacted, "flows": flows, "tests": tests})
        doc = ["# Impact analysis", "", f"Requirement: {ctx.requirement.raw_text}", "",
               "## Impacted modules (most affected first)"]
        doc += [f"- `{rel}` (score {scores[rel]})" for rel in impacted]
        doc += ["", "## Impacted request flows"] + [f"- {f}" for f in flows]
        doc += ["", "## Existing tests that must keep passing (regression suite)", *[f"- `{t}`" for t in tests]]
        self.write(ctx, "docs/IMPACT_ANALYSIS.md", "\n".join(doc) + "\n", "doc")
        return f"{len(impacted)} impacted modules, {len(flows)} impacted request flows"


def _map_module(tree: ast.Module) -> dict:
    """What one Python file contains: functions, routes, tables, and which models each function uses."""
    info: dict = {"functions": [], "classes": [], "routes": [], "tables": {}, "model_use": {}}
    direct: dict[str, set[str]] = {}   # function -> models it names itself
    helpers: dict[str, set[str]] = {}  # function -> other functions of this file it calls
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            info["functions"].append(node.name)
            direct[node.name] = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
                                 and isinstance(n.value, ast.Name) and n.value.id == "models" and n.attr[0].isupper()}
            helpers[node.name] = {n.func.id for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            for deco in node.decorator_list:  # matches @app.get("/path") style routes
                if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                        and deco.func.attr in HTTP_METHODS and deco.args and isinstance(deco.args[0], ast.Constant)):
                    calls = sorted({f"services.{n.func.attr}" for n in ast.walk(node) if isinstance(n, ast.Call)
                                    and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                                    and n.func.value.id == "services"})
                    info["routes"].append({"method": deco.func.attr, "path": deco.args[0].value,
                                           "handler": node.name, "calls": calls})
        if isinstance(node, ast.ClassDef):  # SQLAlchemy model: class URL(Base): __tablename__ = "urls"
            info["classes"].append(node.name)
            for stmt in node.body:
                if (isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__tablename__"
                                                         for t in stmt.targets) and isinstance(stmt.value, ast.Constant)):
                    info["tables"][stmt.value.value] = node.name

    def models_used(fn: str, seen: set[str]) -> set[str]:
        """Models a function uses itself or through helper functions it calls (resolve_url -> _get_url)."""
        seen.add(fn)
        found = set(direct.get(fn, set()))
        for helper in helpers.get(fn, set()) & direct.keys() - seen:
            found |= models_used(helper, seen)
        return found

    for fn in direct:
        used = sorted(models_used(fn, set()))
        if used:
            info["model_use"][fn] = used
    return info
