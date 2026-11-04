# Sharp plan step 3 - shadow run on the frozen 10-28 slate (analyst off)

Command: `python .tmp/shadow3.py` (run_pipeline on `.tmp/frozen/2026-10-28`, flags toggled per row). Gated = legs that pass `passes()`.

| Flag | Gated legs | Slips that shrink (baseline -> flag) | Any slip empty? |
|---|---|---|---|
| baseline | 906 | none | no |
| HFPTS_SRC_GROUPS=on | 621 | BTTS 8->5, Goals 8->3, Halves 30->13, Results 18->3, Morning 20->18, Elite 5->4; Cores: Goals 3->0, Results 6->0 | no (two Core codes empty) |
| HFPTS_RANK_SHRUNK=on | 906 | BTTS 8->7, Halves 30->29, Morning 20->19 | no |
| HFPTS_EDGE_REJECT=0.15 | 863 (-43) | BTTS 8->7, Corners 21->20 | no |
| all three | 594 | as SRC_GROUPS plus Corners 21->20, BTTS 8->6, Results 18->2 | no (two Core codes empty) |

Read: SRC_GROUPS is the heavy one (-31% of gated legs) because most legs lean on the two last-5 rows plus the form-goals model; turning it on starves Goals, Halves and Results. EDGE_REJECT at 15 points is cheap (43 legs). RANK_SHRUNK barely moves the board. All flags default off; owner decides any flip.
