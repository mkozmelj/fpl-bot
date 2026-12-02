"""The backtest (spec 43, "Backtest"; ticket 48): `python -m fplbot backtest`.

An owner and contributor tool, never part of the running bot. It downloads vaastav's
per-Gameweek history and the football-data.co.uk season CSVs into a git-ignored local cache
(``files``), parses one season at a time (``season``), walks it forward so a Gameweek's
prediction sees only what was public before its deadline (``walk``), scores the Core model,
the Baseline, ``ep_next`` and the last-5 average (``evaluate``), reports the captain and bench
settings around their defaults (``advice_grid``) and writes a Markdown report (``report``).
"""
