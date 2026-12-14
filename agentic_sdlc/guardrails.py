"""
Guardrails: the rules that keep autonomous agents safe.

Every file an agent writes goes through `safe_write`, and every piece of
generated code is scanned by `scan_code` before the release gate. These are
deliberately simple and explicit so a reviewer can audit them quickly.
"""

from __future__ import annotations

import re
from pathlib import Path


class GuardrailViolation(Exception):
    """Raised when an agent tries something the policy forbids."""


# Patterns we never want in generated code without a human looking first.
FORBIDDEN_CODE_PATTERNS: dict[str, str] = {
    r"\beval\(": "dynamic eval()",
    r"\bexec\(": "dynamic exec()",
    r"os\.system\(": "shell command via os.system",
    r"shell\s*=\s*True": "subprocess with shell=True",
    r"(?i)(api[_-]?key|secret|password)\s*=\s*['\"][^'\"]{8,}['\"]": "hard-coded secret",
    r"DROP\s+TABLE": "destructive SQL (DROP TABLE)",
}

MAX_FILE_BYTES = 200_000      # no runaway generation
MAX_FILES_PER_RUN = 60


def safe_write(output_dir: Path, rel_path: str, content: str, written: set[str]) -> Path:
    """Write a file, but only inside the run's output folder."""
    target = (output_dir / rel_path).resolve()
    root = output_dir.resolve()
    if root != target and root not in target.parents:
        raise GuardrailViolation(f"write outside sandbox blocked: {rel_path}")
    if len(content.encode()) > MAX_FILE_BYTES:
        raise GuardrailViolation(f"file too large: {rel_path}")
    written.add(rel_path)
    if len(written) > MAX_FILES_PER_RUN:
        raise GuardrailViolation("too many files generated in one run")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def scan_code(root: Path) -> list[str]:
    """Return a list of findings like 'app/x.py: dynamic eval()'."""
    findings: list[str] = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern, label in FORBIDDEN_CODE_PATTERNS.items():
            if re.search(pattern, text):
                findings.append(f"{path.relative_to(root)}: {label}")
    return findings
