"""Shim: moved to `tools/settlement/settlement.py` (P10 prep, 2026-10-04).

Aliases this name to the real module, so `import settlement` (bare, from scripts that
put tools/oracle_audit on sys.path) and `from tools.oracle_audit import settlement`
both get the SAME module object as `tools.settlement.settlement` -- private names and
monkeypatching included. Delete with the rest of the fork.
"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools.settlement import settlement as _real  # noqa: E402

sys.modules[__name__] = _real
