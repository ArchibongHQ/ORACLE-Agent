"""Package entry shim (audit NEW-2): `python -m tools.oracle_engine` runs the
independent runner without the runpy RuntimeWarning caused by the eager
`__init__` import. No logic lives here."""
import sys

from .oracle_indep_run import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
