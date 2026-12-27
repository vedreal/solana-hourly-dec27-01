// Hourly Solana trading bot: asymmetric trend-exposure basket.
//
// Idea, chosen for a short (72h) long-only final window against an equal-weight
// buy-and-hold baseline, with 10bps fee + 5bps slippage + pool price impact:
//   1. Start fully invested in an equal basket, so a rally from bar 0 is not missed
//      and the bot begins exactly where the baseline begins.
//   2. Every 12 bars, read the median asset's trailing 12-bar log return (the median,
//      not the mean, so one meme coin cannot flip the regime). Map it to a gross
//      exposure: strong up 100%, mild 70%, weak 40%, downtrend 10%.
//   3. De-risk immediately and in full; re-risk only after two consecutive checks
//      agree and then by at most +35 points per check. Walk-forward tests on the
//      dev window showed whipsaw re-entry, not slow exits, is what destroys this
//      kind of bot after costs, so the asymmetry is the core of the strategy.
//   4. Within the exposure, tilt mildly toward vol-normalised 6/12/24-bar momentum
//      (stronger tilt only in a confirmed uptrend). Hard top-N rotation was tested
//      and rejected: turnover and impact ate the edge.
//   5. A drawdown guard cuts exposure to the 10% floor if equity falls 18% from its peak,
//      keeping the 25% max-drawdown guardrail comfortably out of reach.
// Orders decided on a bar fill at the next open; a sell's proceeds cannot fund a
// buy in the same reply, so after each rebalance the target is re-issued once on
// the following bar to complete the buys. Deterministic: no clock, no randomness.

import { runBars, type OrderInput } from './vendor/makefun-bars.ts';

const CHECK_EVERY = 12;         // bars between regime checks (6 was tested: whipsaw)
const FIRST_CHECK_AGE = 12;     // first check once a full 12-bar trend exists
const BAND = 0.10;              // ignore exposure changes smaller than this
const STEP_UP = 0.35;           // max exposure increase per check
const CONFIRM_UP = 1;           // extra consecutive up-checks before re-risking
const DD_CUT = 0.18;            // equity drawdown that forces exposure to FLOOR
const FLOOR = 0.10;
const TILT = 0.1;               // momentum tilt strength, normal regime
const TILT_STRONG = 0.6;        // momentum tilt in a confirmed uptrend
const STRONG_MED12 = 0.01;      // median 12-bar return that counts as confirmed
const MAX_SLIP_BPS = 500;       // wide: hourly moves + impact, rejection is worse
const DUST_USD = 15;            // skip orders smaller than this

const closes = new Map<string, number[]>();
let target: Map<string, number> | null = null; // symbol -> target weight of equity
let reissue = 0;                                // bars left to re-issue target
let upStreak = 0;
let peakEquity = 0n;
let started = false;

function median(xs: number[]): number {
  const s = [...xs].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function logReturn(symbol: string, lookback: number): number | null {
  const c = closes.get(symbol);
  if (!c || c.length <= lookback) return null;
  const a = c[c.length - 1 - lookback];
  const b = c[c.length - 1];
  return a > 0 && b > 0 ? Math.log(b / a) : null;
}

function hourlyVol(symbol: string): number {
  const c = closes.get(symbol) ?? [];
  const rets: number[] = [];
  for (let i = Math.max(1, c.length - 24); i < c.length; i++) {
    if (c[i - 1] > 0 && c[i] > 0) rets.push(Math.log(c[i] / c[i - 1]));
  }
  if (rets.length < 3) return 0.008;
  const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
  const sd = Math.sqrt(rets.reduce((a, b) => a + (b - mean) ** 2, 0) / rets.length);
  return Math.max(sd, 0.004);
}

/** Median trailing-12-bar return across the universe (shorter history early on). */
function medianTrend(symbols: string[], age: number): number {
  const lb = Math.min(12, Math.max(1, age));
  const vals: number[] = [];
  for (const s of symbols) {
    const r = logReturn(s, lb);
    if (r !== null) vals.push(r);
  }
  return vals.length ? median(vals) : 0;
}

function exposureFor(med12: number): number {
  if (med12 > 0.005) return 1.0;
  if (med12 > 0) return 0.7;
  if (med12 > -0.01) return 0.4;
  return FLOOR;
}

function weightsFor(symbols: string[], exposure: number, med12: number): Map<string, number> {
  const tilt = exposure >= 0.99 && med12 > STRONG_MED12 ? TILT_STRONG : TILT;
  const raw = new Map<string, number>();
  let total = 0;
  for (const s of symbols) {
    let score = 0;
    for (const lb of [6, 12, 24]) score += (logReturn(s, lb) ?? 0) / Math.sqrt(lb);
    score = score / 3 / hourlyVol(s);
    const w = Math.exp(tilt * score);
    raw.set(s, w);
    total += w;
  }
  const out = new Map<string, number>();
  for (const s of symbols) out.set(s, Math.min((exposure * (raw.get(s) ?? 0)) / total, 0.25));
  return out;
}

await runBars({
  onBatch(state, batch) {
    const symbols = [...state.symbols.keys()].sort();
    for (const bar of batch.bars) {
      const info = state.symbols.get(bar.symbol);
      if (!info) continue;
      const price = Number(BigInt(bar.c)) / 10 ** info.price_scale;
      if (!closes.has(bar.symbol)) closes.set(bar.symbol, []);
      closes.get(bar.symbol)!.push(price);
    }
    if (state.warmingUp) return [];
    const age = state.seq - state.warmupBars;
    if (state.equity > peakEquity) peakEquity = state.equity;

    const ordersFor = (weights: Map<string, number>): OrderInput[] => {
      const orders: OrderInput[] = [];
      const equity = Number(state.equity);
      const dust = BigInt(DUST_USD) * 10n ** BigInt(state.hello.capital.quote_scale);
      const minNotional = BigInt(state.hello.fees.min_notional_quote_units);
      // Sells first: they are never blocked by cash.
      for (const s of symbols) {
        const pos = state.positions.get(s);
        if (!pos || pos.qty === 0n) continue;
        const cur = state.value(s, pos.qty);
        const tgt = BigInt(Math.floor((weights.get(s) ?? 0) * equity));
        if (cur > tgt + dust) {
          const sellValue = cur - tgt;
          const qty = sellValue >= cur ? pos.qty : (pos.qty * sellValue) / cur;
          if (qty > 0n) orders.push({ side: 'sell', symbol: s, qty, max_slippage_bps: MAX_SLIP_BPS });
        }
      }
      // Buys, limited to cash on hand (sell proceeds land next bar) and weight cap.
      let cashLeft = state.cash;
      for (const s of symbols) {
        const pos = state.positions.get(s);
        const cur = pos ? state.value(s, pos.qty) : 0n;
        const tgt = BigInt(Math.floor((weights.get(s) ?? 0) * equity));
        if (tgt <= cur + dust) continue;
        let amt = tgt - cur;
        const room = state.weightRoom(s);
        if (amt > room) amt = room;
        if (amt > cashLeft) amt = cashLeft;
        if (amt < minNotional || amt <= dust) continue;
        orders.push({ side: 'buy', symbol: s, notional_quote_units: amt, max_slippage_bps: MAX_SLIP_BPS });
        cashLeft -= amt;
      }
      return orders.slice(0, state.hello.caps.max_orders_per_bar);
    };

    // Bar 0 of the scored window: equal basket, fully invested like the baseline.
    if (!started) {
      started = true;
      target = new Map(symbols.map((s) => [s, 1 / symbols.length]));
      reissue = 1;
      return ordersFor(target);
    }
    // Complete a rebalance whose buys had to wait for sell proceeds (or a fill
    // the market refused) before considering any new decision.
    if (reissue > 0 && target) {
      reissue -= 1;
      return ordersFor(target);
    }

    // Drawdown guard, checked hourly.
    const curExposure = target ? [...target.values()].reduce((a, b) => a + b, 0) : 0;
    if (peakEquity > 0n && curExposure > FLOOR + BAND) {
      const dd = 1 - Number(state.equity) / Number(peakEquity);
      if (dd > DD_CUT) {
        target = weightsFor(symbols, FLOOR, medianTrend(symbols, age));
        upStreak = 0;
        reissue = 1;
        return ordersFor(target);
      }
    }

    if (age < FIRST_CHECK_AGE || age % CHECK_EVERY !== 0) return [];
    const med12 = medianTrend(symbols, age);
    let exposure = exposureFor(med12);
    // Epsilon comparisons: target weights sum to 0.149999... or 0.150000...2,
    // and a bare `>` would read that float noise as a re-risk signal.
    if (exposure > curExposure + 0.01) {
      upStreak += 1;
      if (upStreak <= CONFIRM_UP) return [];
      exposure = Math.min(exposure, curExposure + STEP_UP);
    } else {
      upStreak = 0;
    }
    if (Math.abs(exposure - curExposure) < BAND) {
      // At full exposure in a strong trend, still allow a momentum rotation.
      if (exposure >= 0.99 && med12 > STRONG_MED12 && target) {
        const w = weightsFor(symbols, exposure, med12);
        const maxShift = Math.max(...symbols.map((s) => Math.abs((w.get(s) ?? 0) - (target!.get(s) ?? 0))));
        if (maxShift > 0.08) {
          target = w;
          reissue = 1;
          return ordersFor(target);
        }
      }
      return [];
    }
    target = weightsFor(symbols, exposure, med12);
    reissue = 1;
    return ordersFor(target);
  },
});
