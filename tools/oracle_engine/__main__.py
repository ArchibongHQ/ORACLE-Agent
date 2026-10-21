"""Package entry shim (audit NEW-2): `python -m tools.oracle_engine` runs the
independent runner without the runpy RuntimeWarning caused by the eager
`__init__` import. No logic lives here.

[2026-10-04 P8] A first argument of ``run`` dispatches to the one-engine
orchestrator (``run.main``); anything else keeps the legacy
``oracle_indep_run.main`` behaviour exactly."""
import sys

if __name__ == "__main__":
    argv = sys.argv[1:]
    if argv and argv[0] == "run":
        from .run import main as run_main

        raise SystemExit(run_main(argv[1:]))
    if argv and argv[0] == "evidence":
        from .evidence_engine import main as evidence_main

        raise SystemExit(evidence_main(argv[1:]))
    from .oracle_indep_run import main

    raise SystemExit(main(argv))
