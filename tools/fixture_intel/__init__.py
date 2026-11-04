"""Fixture intelligence: the intake that annotates a slate and may only ever remove a leg.

Layout (plan §5.1) keeps network code and pure logic apart:

| module | job | network |
|---|---|---|
| ``sources`` | source registry v2 + §6.3 claim de-duplication | no |
| ``matrix`` | Tier A comparable matrix from data already on disk | no |
| ``search_llm`` | one structured panel call per fixture | yes |
| ``verify_fetch`` | confirm/refute the claim a veto rests on | yes |
| ``agent`` | orchestration, budgets, lock, audit log, coverage line | yes |
| ``merge`` | the single writer for ``intel`` blocks | no |

The whole feature ships inert (``contract/method_params.json`` → ``intel.enabled=false``):
with intel off, the board is byte-identical to the pre-intel engine, which is the licence
every other phase in that plan depends on.
"""
from __future__ import annotations

__all__ = ["agent", "matrix", "merge", "search_llm", "sources", "verify_fetch"]
