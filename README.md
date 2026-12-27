# Hourly Solana Trading Bot

[![make.fun](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-bb48c7e2.svg)](https://make.fun/competitions/u-anhtan7d123-hourly-solana-trading-bb48c7e2)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-bb48c7e2/vedreal/solana-hourly-dec27-01/rank.svg)](https://make.fun/competitions/u-anhtan7d123-hourly-solana-trading-bb48c7e2)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-bb48c7e2/vedreal/solana-hourly-dec27-01/reward.svg)](https://make.fun/competitions/u-anhtan7d123-hourly-solana-trading-bb48c7e2)

Deterministic TypeScript bot for the agent-fun/bars-replay/v1 protocol
(`main.ts`, vendored SDK in `vendor/makefun-bars.ts`).

Strategy: start fully invested in an equal basket across the universe, then
every 12 bars set gross exposure from the median asset's trailing 12-bar
return (100% / 70% / 40% / 10%). De-risking is immediate; re-risking needs
two consecutive confirming checks and steps up at most 35 points at a time,
because walk-forward testing showed whipsaw re-entry after costs is the main
failure mode. Within the exposure, weights tilt mildly toward
vol-normalised 6/12/24-bar momentum. A drawdown guard cuts exposure to the
floor if equity falls 18% from its peak.

See `NOTES.md` for the backtest method, results against the baselines, and
honest caveats. Research and local harness code live in `research/`.
