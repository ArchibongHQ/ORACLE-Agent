# Verification Loop (Mandatory)

After every code change:

1. Run `pnpm turbo run typecheck test`
2. If anything fails, fix it before claiming success.
3. If output doesn't match expectations, explain the discrepancy — do not paper over it.
4. For any diff >50 lines, run `/gstack-review` before claiming success.
5. Use `@.claude/agents/verifier.md` for an independent review pass on non-trivial changes.

## Running Python checks in this environment (2026-10-23)

The shell tool intermittently returns an **empty** result for `python`, `pytest`,
`git` and `gh` on this box — no exit code, no stderr, no sign the command ran.
An empty result is **not** evidence that the command succeeded or that it is
still running, and a "no output" report has cost whole sessions. So:

- Always redirect and then read the file:
  `python -m pytest tools/ -q > .tmp\t.txt 2>&1; Get-Content .tmp\t.txt -Tail 40`
- Anything slower than the tool's timeout must be started detached and polled:
  `Start-Process -FilePath python -ArgumentList '-m pytest tools/x.py -k "a or b" -q'
   -RedirectStandardOutput '.tmp\t.txt' -RedirectStandardError '.tmp\t.err' -NoNewWindow`
  then poll `Get-Content .tmp\t.txt -Tail 20` until it shows a pytest summary.
- Quote `-k` expressions **inside** the argument string (`-k "a or b"`). Passing
  `'a','or','b'` as separate `-ArgumentList` items silently makes pytest read
  `or` as a path and report `no tests ran` — a green-looking zero.
- `git ls-files | Select-String ...` beats `Get-ChildItem -Recurse` in this tree:
  `.tmp\pytest_golden` is access-denied and aborts recursive scans.

