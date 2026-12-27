# Notes: method, backtest, caveats

## Setup (from the kit)

- Universe: FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF, hourly bars.
- Capital $10,000, max weight 25% per symbol, long only, no leverage.
- Costs: 10 bps fee + 5 bps slippage per trade, plus constant-product price
  impact against pool depth (a $1,400 slice into a ~$2M-deep pool pays roughly
  7 bps of impact on top). Orders decided on bar k fill at bar k+1's open;
  sell proceeds cannot fund buys in the same reply.
- Guardrails: at least 8 trades, max drawdown at most 25%. Ranking is net
  PnL on an unseen 72-hour final window; a prize needs beating equal-weight
  buy-and-hold.
- Dev window: 136 hourly bars, a broad downtrend (assets -3% to -14% total).

## Method

Walk-forward style evaluation on four overlapping 72-bar windows starting at
bars 0/24/48/64 plus the full 136 bars, with signal history reset at each
window start (the final window starts cold, so using pre-window history would
flatter later windows). The simulator charges fee + slippage + depth impact
on every fill and on the final flatten, and limits buys to cash held before
same-bar sells. `research/research.py` holds the exploration;
`research/harness.py` drives the real `main.ts` over the wire protocol.

Families tested and rejected, with the reason:

- Cross-sectional top-N momentum with 1-6 bar rebalancing: turnover 8-26x,
  costs swamped any signal; every variant lost to buy-and-hold on average.
- EMA/RSI-style per-asset timing and volatility targeting: no better than
  the exposure approach, more turnover.
- Symmetric trend exposure (re-risk as fast as de-risk): catastrophic
  whipsaw; removing the re-entry confirmation cost about 2.5 points of
  average 72-bar return.
- Hard concentration into top-4 in uptrends: extra impact, no gain.
- Starting partially in cash (70-85%): helped in this downtrend dev window
  but mechanically loses to buy-and-hold in a rally from bar 0, which is
  exactly the scenario the prize rule punishes; rejected as regime-fitting.

Chosen parameters are round, mid-grid values (12-bar checks, 12-bar median
trend, exposure steps 100/70/40/10, +35 step-up cap, two-check re-entry
confirmation), not the argmax of any single window. Neighbouring settings
(6-bar checks, milder exposure maps, step 0.25-0.5) all stayed within about
0.5 points of average return, which is the robustness check that matters
with only 136 bars.

## Results (local simulator / protocol harness, after all costs)

72-bar windows starting at bar 0 / 24 / 48 / 64, and the full 136 bars:

| strategy | 0 | 24 | 48 | 64 | full 136 | avg 72 |
|---|---|---|---|---|---|---|
| this bot | -3.75% | +4.10% | -1.83% | -1.79% | -4.34% | -0.82% |
| buy-and-hold | -6.86% | +3.82% | -5.09% | -3.12% | -8.69% | -2.81% |
| cash | 0% | 0% | 0% | 0% | 0% | 0% |
| momentum-24 top-3 (approx.) | +0.22% | -2.00% | -3.00% | -1.92% | -2.32% | -1.67% |

This bot beat buy-and-hold in all four 72-bar windows, with 27-28 trades
per window, turnover about 2.0-2.6x, total costs $39-53 per window
(0.4-0.5% of capital), and max drawdown 1.9-3.8% (guardrail is 25%).
Cash beat everything on average in this downtrend sample but fails the
8-trade guardrail and cannot beat buy-and-hold in an uptrend final.

## Caveats, honestly

- One 136-bar dev window in one regime is weak evidence. The windows
  overlap, so "4 of 4" is not four independent trials. Parameters were
  chosen for robustness across neighbours, but some dev-window fitting is
  unavoidable and the final 72 hours can be a clean rally (where this bot
  roughly matches buy-and-hold, minus small costs, unless the trend check
  keeps it at full exposure) or choppy sideways (whipsaw risk remains,
  mitigated but not removed by the confirmation rule).
- The local harness approximates the house fill model from the SDK
  documentation; exact fill prices, rejection behaviour and the flatten
  may differ slightly in grading.
- No live trading, no secrets, no network: the bot only reads bars on
  stdin and replies with orders, deterministically (verified: two runs
  produce byte-identical replies).
