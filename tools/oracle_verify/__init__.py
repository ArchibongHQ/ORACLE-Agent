"""ORACLE verification engine (spec: docs/method/ORACLE_METHOD.md §11).

An independent re-implementation of the ORACLE method from the written spec
and `contract/method_params.json` alone. It shares no code with
`tools/oracle_engine` (owner decision D20): its value is that it is a second,
separately written reading of the same method.
"""

# The METHOD_VERSION this code implements (§11.4 version guard). Bump it only together
# with a re-implementation against the new spec; it is compared with both the engine's
# stamp and `contract/method_params.json`.
VERIFIER_METHOD_VERSION = "2026-10-15.1"
