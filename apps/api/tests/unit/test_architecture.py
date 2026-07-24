"""The layering rule enforced mechanically, not just asserted in prose.

`docs/DESIGN.md` and `reasoning/decisions/0002` both claim that `domain/`,
`services/` and `ports/` import no framework and no driver. That claim is only
worth anything if something checks it on every push — otherwise it decays the
first time someone reaches for a quick fix under deadline pressure. This is
that check, and it is a unit test rather than a linter plugin because it needs
no new dependency and stays fast enough to run on every keystroke.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

FORBIDDEN_PREFIXES = ("fastapi", "starlette", "asyncpg", "redis", "arq", "sqlalchemy", "uvicorn")

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "alma_api"


def _forbidden_imports(source: str, forbidden_prefixes: tuple[str, ...]) -> set[str]:
    tree = ast.parse(source)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names if a.name.startswith(forbidden_prefixes))
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith(forbidden_prefixes)
        ):
            found.add(node.module)
    return found


def test_detector_flags_a_forbidden_import_and_ignores_everything_else() -> None:
    """Checked against the detector itself before trusting it against the real
    tree — a scanner nobody has verified can flag anything is not a guardrail.
    """
    assert _forbidden_imports("import fastapi\n", FORBIDDEN_PREFIXES) == {"fastapi"}
    assert _forbidden_imports("from asyncpg import Pool\n", FORBIDDEN_PREFIXES) == {"asyncpg"}
    assert (
        _forbidden_imports("from alma_api.domain.enums import LeadState\n", FORBIDDEN_PREFIXES)
        == set()
    )


@pytest.mark.parametrize("package", ["domain", "services", "ports"])
def test_business_layers_import_no_framework_and_no_driver(package: str) -> None:
    """domain -> services -> domain, with infra plugging into ports from
    outside (docs/DESIGN.md section 4). This is the constraint that keeps the
    unit suite running in well under a second with zero I/O.
    """
    violations = {
        str(path.relative_to(SRC_ROOT)): found
        for path in (SRC_ROOT / package).rglob("*.py")
        if (found := _forbidden_imports(path.read_text(), FORBIDDEN_PREFIXES))
    }

    assert not violations, f"forbidden imports in {package}/: {violations}"
