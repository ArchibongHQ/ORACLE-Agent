# Under-market probe evidence (2026-10-18)

Produced by the Under-market audit (see ORACLE_METHOD.md section 23.15). To reproduce the backtest:

    gunzip -k under_rows.csv.gz
    py -3 tools/under_env_backtest.py --csv docs/evidence/under_probe_2026-10-18/under_rows.csv --split-day 16

- `under_rows.csv.gz`: every graded Under 3.5/4.5 candidate 10-11..10-18 (day, market_id, fair, odds, outcome, family totals).
- `options_results.csv`, `options_out.txt`, `options2_out.txt`: the ranked rule options (baseline, A2, B2, L) on the train/test split.
- `today_1018_under_picks.csv`: the 43 graded 10-18 live Under legs vs scorelines.
- `analysis_tables.txt`, `calibration_tables.txt`: calibration and feature tables behind the diagnosis.

Honest limit: 8 days of data. Re-run after 150 or more new settled Under legs and re-check every threshold.
