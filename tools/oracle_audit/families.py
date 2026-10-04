"""Shim: moved to `tools/settlement/families.py` (P10 prep, 2026-10-04).

Aliases this name to the real module, so `import families` (bare, from scripts that
put tools/oracle_audit on sys.path) and `from tools.oracle_audit import families`
both get the SAME module object as `tools.settlement.families` -- private names and
monkeypatching included. Delete with the rest of the fork.
"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools.settlement import families as _real  # noqa: E402

sys.modules[__name__] = _real
