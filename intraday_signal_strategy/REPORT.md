# Intraday base-metal pair

Sixteen signals, 24 November through 15 December 2026, on the SHFE January 2027 contracts. The question is what the book is doing, what those trades made, and whether the next pair is something a price model can call.

## Result

The book is one long leg and one short leg inside copper, aluminum, zinc, lead, nickel and tin, held from the night open to the 15:00 close. Lots are not a separate signal: rounding a **1,000,000 yuan** target on the previous close to the nearest lot reproduces **32 of 32** legs. The 15 closed sessions made **199,251 yuan** net of today's fees and one tick of slippage per fill, on about 225,448 yuan of margin, with 87% of sessions positive. The three largest sessions are 53% of that net.

A price model does not name the next pair. Leave-one-out, the rank logit has **0 exact hits in 16**. Walk-forward selection among the pre-committed rules is **1 of 10**. A random pair would land about 0.3 of those 10. The only regularity in the orders themselves is that the book sometimes stands pat: the full pair was unchanged on 3 of 15 handoffs, and the short leg alone on 7 of 15. Treating that as a guess for the next session is a base rate, not a fit to prices.

## What the strategy is

It is a one-session cross-sectional pair inside the SHFE base-metal complex. The universe is copper, aluminum, zinc, lead, nickel and tin, all the 2701 contract. Each signal is one long leg and one short leg. They are opened together at 21:00, which is the start of that trading day, and closed together at 14:55 the same trading day. The hold is the night session plus the next morning, about eighteen hours, including the eight-hour break from 01:00 to 09:00. A Monday date opens on Friday night. Nothing in the file is a flat day: every weekday session in the window has a pair.

The two legs are sized to about the same yuan exposure, not the same number of lots. Contract size differs (nickel and tin are 1 tonne, the others are 5), and so does the price. Fitting a single yuan target to the 32 legs, the best match is **1,000,000 yuan per leg** using the previous session's close. That target reproduces **32 of 32** legs. A fixed lot table, using each metal's most common lot, reproduces 28 of 32. Observed notional on that price runs from 866,970 to 1,057,050 yuan, median 961,755. The 8-versus-9 lot flips on zinc and nickel are the rounding boundary, not a second signal.

Modal lots when a metal is used: CU 2, AL 9, ZN 8, PB 13, NI 9, SN 3.

## The tape

| Session | Open (21:00) | Close | Long | Short |
|---|---|---|---|---|
| 2026-11-24 | 11-23 21:00 | 11-24 14:55 | ZN 8 | PB 13 |
| 2026-11-25 | 11-24 21:00 | 11-25 14:55 | AL 9 | NI 9 |
| 2026-11-26 | 11-25 21:00 | 11-26 14:55 | ZN 9 | SN 3 |
| 2026-11-27 | 11-26 21:00 | 11-27 14:55 | CU 2 | ZN 9 |
| 2026-11-30 | 11-27 21:00 | 11-30 14:55 | ZN 8 | NI 8 |
| 2026-12-01 | 11-30 21:00 | 12-01 14:55 | SN 3 | PB 13 |
| 2026-12-02 | 12-01 21:00 | 12-02 14:55 | AL 9 | PB 13 |
| 2026-12-03 | 12-02 21:00 | 12-03 14:55 | ZN 8 | PB 13 |
| 2026-12-04 | 12-03 21:00 | 12-04 14:55 | NI 8 | SN 3 |
| 2026-12-07 | 12-04 21:00 | 12-07 14:55 | SN 3 | ZN 8 |
| 2026-12-08 | 12-07 21:00 | 12-08 14:55 | SN 3 | ZN 8 |
| 2026-12-09 | 12-08 21:00 | 12-09 14:55 | PB 13 | ZN 8 |
| 2026-12-10 | 12-09 21:00 | 12-10 14:55 | PB 13 | CU 2 |
| 2026-12-11 | 12-10 21:00 | 12-11 14:55 | PB 13 | CU 2 |
| 2026-12-14 | 12-11 21:00 | 12-14 14:55 | NI 9 | CU 2 |
| 2026-12-15 | 12-14 21:00 | 12-15 14:55 | NI 9 | CU 2 |

The file repeats this list. Dates agree across copies. Across the 15 handoffs from one session to the next, the full pair was unchanged 3 times, the long leg 4 times, and the short leg 7 times. The unchanged pairs are tin/zinc on 7–8 December, lead/copper on 10–11 December, and nickel/copper on 14–15 December. A fresh random ordered pair would keep the short leg only about 2.5 times in 15 (one-sided p 0.007). That count is carried by three short streaks, lead, zinc and the current copper short, so it is a description of this fortnight rather than a stable transition probability.

How often each metal is a leg, out of 16 sessions:

| Metal | Sessions long | Sessions short |
|---|---:|---:|
| CU copper | 1 | 4 |
| AL aluminum | 2 | 0 |
| ZN zinc | 4 | 4 |
| PB lead | 3 | 4 |
| NI nickel | 3 | 2 |
| SN tin | 3 | 2 |

## Backtest of the published signals

Entry is the daily open and exit is the daily close of that session. On these contracts the daily open is the night-session open and the daily close is the 15:00 print, which is the hold the signal describes. Where a 5-minute file still has the night, the first night bar (timestamped 21:05 by Sina) differs from the daily open by a median of **2.0 ticks** (max 30, 60 product-sessions). That gap is slippage-sized. Replacing the daily open with that night print, on the sessions where both legs have it, changes gross PnL by **2,770 yuan**.

Costs, both subtracted in the net column: the current SHFE schedule (open fee plus 平今, because the close is the same trading day), and one tick of adverse slippage on every fill, four fills per pair. The fee snapshot is 2026-12-15 10:47:42. Margin is today's exchange rate on each leg, summed, with no inter-commodity offset. Fees in yuan move a little with the price on the rate-based products; the formula matches the table's per-lot fee within 0.09 yuan at the snapshot price.

Closed sessions: **15**. The latest signal is still open and is not in these totals.

- Gross PnL **211,280 yuan**.
- Fees **1,499**, one-tick slippage **10,530**.
- Net **199,251 yuan**, 87% of sessions positive, median session 10,826.
- Average session net 13,283 on about 225,448 yuan of margin (5.75% of margin per session). Gross notional of the two legs averages 1,941,222 yuan.
- Max drawdown of cumulative net -11,092 yuan. The three best sessions contribute 53% of net. An annualized Sharpe on 15 sessions prints as 14.7. That is what a short run of mostly green days does to the formula. It is not an expected return.

Open session 2026-12-15: long NI 9 from 115420, short CU 2 from 90800. Marked at 2026-12-15 10:50:00 to 115090 / 89380. Unrealized gross 11,230, net of the same fee and slippage assumptions 10,657. This mark uses the first 5-minute night print as the entry because today's daily bar is not closed.

Per session, closed trades:

| Session | Pair | Gross | Fee | Slippage | Net | On margin |
|---|---|---:|---:|---:|---:|---:|
| 2026-11-24 | ZN 8 / PB 13 | 6,375 | 68 | 1,050 | 5,257 | 2.46% |
| 2026-11-25 | AL 9 / NI 9 | -10,350 | 112 | 630 | -11,092 | -4.81% |
| 2026-11-26 | ZN 9 / SN 3 | 6,540 | 49 | 510 | 5,981 | 2.54% |
| 2026-11-27 | CU 2 / ZN 9 | 24,550 | 170 | 650 | 23,730 | 10.93% |
| 2026-11-30 | ZN 8 / NI 8 | 7,040 | 76 | 560 | 6,404 | 2.91% |
| 2026-12-01 | SN 3 / PB 13 | 14,590 | 62 | 710 | 13,818 | 5.75% |
| 2026-12-02 | AL 9 / PB 13 | 12,025 | 99 | 1,100 | 10,826 | 5.01% |
| 2026-12-03 | ZN 8 / PB 13 | 2,300 | 68 | 1,050 | 1,182 | 0.54% |
| 2026-12-04 | NI 8 / SN 3 | 44,020 | 70 | 220 | 43,730 | 17.41% |
| 2026-12-07 | SN 3 / ZN 8 | 21,330 | 46 | 460 | 20,824 | 8.89% |
| 2026-12-08 | SN 3 / ZN 8 | 38,260 | 46 | 460 | 37,754 | 16.07% |
| 2026-12-09 | PB 13 / ZN 8 | -550 | 68 | 1,050 | -1,668 | -0.78% |
| 2026-12-10 | PB 13 / CU 2 | 10,500 | 185 | 850 | 9,465 | 4.43% |
| 2026-12-11 | PB 13 / CU 2 | 14,350 | 184 | 850 | 13,316 | 6.18% |
| 2026-12-14 | NI 9 / CU 2 | 20,300 | 196 | 380 | 19,724 | 8.71% |

## Does a price rule generate these signals?

A random ordered pair hits 1 in 30. A random long leg hits 1 in 6. Sixteen sessions can support a simple rule. They cannot support a model with a free pair for every day.

Information timing: the signal for session T is decided before 21:00, after the previous session has closed at 15:00. Every feature below is taken from that previous close. Session T's open is not an input.

### Direction, given the pair they actually traded

This is the easier question. Ignore which two metals were chosen. Ask only whether the long leg was the weaker of those two on the prior score. A coin flip is 50%.

| Prior score | Long was weaker | Long was stronger | One-sided p of the larger side |
|---|---:|---:|---:|
| cc_1 | 4 / 16 | 12 / 16 | 0.038 |
| oc_1 | 5 / 16 | 11 / 16 | 0.105 |
| settle_1 | 7 / 16 | 9 / 16 | 0.402 |
| cc_5 | 10 / 16 | 6 / 16 | 0.227 |
| cc_10 | 13 / 16 | 3 / 16 | 0.011 |
| rich_20 | 7 / 16 | 9 / 16 | 0.402 |
| on_1 | 7 / 15 | 8 / 15 | 0.500 |

The two largest gaps, before any penalty for looking at seven scores: on the 10-day close-to-close return the long leg was the weaker of the two on 13 of 16 days, and on the 1-day return the long leg was the stronger of the two on 12 of 16. The same 10-day reversal written as an extreme-pair rule (long the worst of the six, short the best) is `rev_cc_10` in the table below. Mean ranks stay near 3.5, which is what a randomly chosen leg scores. The tilt, if it is one, sits inside a pair that was not the cross-sectional tail. It does not name the two metals.

Ranks of the chosen legs, 1 = highest prior score of the six, 6 = lowest. A reversal book longs a high rank number and shorts a low one. The average of a random leg is 3.5.

| Prior score | Mean rank of the long | Mean rank of the short |
|---|---:|---:|
| cc_1 | 3.19 | 4.25 |
| cc_10 | 3.75 | 2.75 |
| cc_5 | 3.44 | 3.06 |
| oc_1 | 3.38 | 4.06 |
| rich_20 | 3.06 | 2.75 |
| settle_1 | 3.75 | 3.81 |

### Pre-committed rules

These rules were written down as the plausible mechanical versions of this book: one-day and multi-day momentum or reversal on the close, the settlement and the session move; a 20-day rich/cheap score against the other five; the single most stretched pairwise log-ratio; and three path rules (repeat yesterday, flip yesterday, keep the pair only if it made money). The path rules need a previous signal, so they are scored on 15 sessions. The price rules are scored on all 16.

| Rule | Exact pairs | Exact rate | Long leg | Same two metals, either way | Exact-match p |
|---|---:|---:|---:|---:|---:|
| persist | 3 / 15 | 20.0% | 4 / 15 | 3 / 15 | 0.012 |
| stick_if_win | 3 / 15 | 20.0% | 3 / 15 | 3 / 15 | 0.012 |
| mom_pairz_20 | 1 / 16 | 6.2% | 6 / 16 | 1 / 16 | 0.419 |
| mom_rich_20 | 1 / 16 | 6.2% | 4 / 16 | 2 / 16 | 0.419 |
| rev_settle_1 | 1 / 16 | 6.2% | 4 / 16 | 1 / 16 | 0.419 |
| rev_rich_20 | 1 / 16 | 6.2% | 1 / 16 | 2 / 16 | 0.419 |
| mom_cc_1 | 0 / 16 | 0.0% | 3 / 16 | 0 / 16 | 1.000 |
| mom_oc_1 | 0 / 16 | 0.0% | 3 / 16 | 0 / 16 | 1.000 |
| mom_settle_5 | 0 / 16 | 0.0% | 3 / 16 | 0 / 16 | 1.000 |
| rev_cc_1 | 0 / 16 | 0.0% | 3 / 16 | 0 / 16 | 1.000 |
| rev_oc_1 | 0 / 16 | 0.0% | 3 / 16 | 0 / 16 | 1.000 |
| flip | 0 / 15 | 0.0% | 2 / 15 | 3 / 15 | 1.000 |
| mom_settle_1 | 0 / 16 | 0.0% | 2 / 16 | 1 / 16 | 1.000 |
| mom_cc_5 | 0 / 16 | 0.0% | 1 / 16 | 0 / 16 | 1.000 |
| rev_cc_5 | 0 / 16 | 0.0% | 1 / 16 | 0 / 16 | 1.000 |
| mom_cc_10 | 0 / 16 | 0.0% | 0 / 16 | 0 / 16 | 1.000 |
| rev_cc_10 | 0 / 16 | 0.0% | 0 / 16 | 0 / 16 | 1.000 |
| rev_pairz_20 | 0 / 16 | 0.0% | 0 / 16 | 1 / 16 | 1.000 |
| rev_settle_5 | 0 / 16 | 0.0% | 0 / 16 | 0 / 16 | 1.000 |

Best on the tape: **persist**, 3 of 15 exact. One-sided binomial p against a 1-in-30 baseline is 0.0125. There are 19 pre-committed rules, so a Bonferroni cut is 0.237. That correction is the right scale for 'we searched this list and kept the winner.'

### Walk-forward, which is the number that matters for a forecast

From session 7 onward, the rule used to predict that session is the pre-committed rule with the most exact hits on the earlier sessions only. Tie break is the long-leg hits, then the rule name. This produces **1 of 10** (10.0%, binomial p 0.288) and 4 long-leg hits. In-sample fit of the winner is not this number. A rule that only works on the days used to crown it does not show up here.

| Session | Rule chosen from the past | Predicted | Actual | Hit |
|---|---|---|---|---|
| 2026-12-02 | mom_rich_20 | NI / CU | AL / PB | no |
| 2026-12-03 | mom_rich_20 | NI / CU | ZN / PB | no |
| 2026-12-04 | mom_rich_20 | NI / AL | NI / SN | no |
| 2026-12-07 | mom_rich_20 | ZN / SN | SN / ZN | no |
| 2026-12-08 | rev_settle_1 | SN / CU | SN / ZN | no |
| 2026-12-09 | rev_settle_1 | AL / SN | PB / ZN | no |
| 2026-12-10 | rev_settle_1 | NI / SN | PB / CU | no |
| 2026-12-11 | mom_pairz_20 | PB / AL | PB / CU | no |
| 2026-12-14 | persist | PB / CU | NI / CU | no |
| 2026-12-15 | persist | NI / CU | NI / CU | yes |

### Rank logit

The model is a Bradley-Terry ranking. Each metal has a utility linear in its cross-sectional z-scores, features cc_1, cc_5, cc_10, oc_1, rich_20, L2 penalty 1 fixed in advance. The probability of an ordered pair is proportional to exp(utility of the long minus utility of the short). The mode is always an extreme pair of that utility. Coefficients below are the full-sample fit. A positive coefficient means a higher score raises the chance of being the long leg, which is momentum in that feature. A negative coefficient is reversal.

| Feature | Coefficient | Reading |
|---|---:|---|
| cc_1 | 0.37 | momentum |
| cc_5 | -0.07 | near zero |
| cc_10 | -0.35 | reversal |
| oc_1 | -0.17 | reversal |
| rich_20 | 0.15 | momentum |

Those two signs match the within-pair counts: positive on the 1-day return, negative on the 10-day return. The model sees the same tilt. Leave-one-out still does not name the pair, because a tilt inside the chosen pair is not a rule for which pair gets chosen.

Leave-one-out, refitting without that session: **0 exact hits in 16** (0.0%), long leg 2 of 16, unordered pair 0 of 16. Chance would put about 0.53 exact hits in 16 tries.

Adding prior open-interest change and a 20-day volume ratio, same penalty, leave-one-out exact hits **1 of 16**. Positioning does not improve the price model on this tape.

### Wider search

A larger grid (36 rules: other lookbacks, the overnight gap, 5-day minus 1-day, other rich/cheap windows, other pair z-score windows) is a search, not a second pre-committed test. Its best in-sample exact count is **2 of 16** on `mom_settle_20` (p 0.0979 before any penalty for the size of the grid). That winner is not used for the forecast. With a grid this wide, the in-sample maximum is expected to move up even when nothing is there.

## Does the one-day reversal make money before this tape?

Pair selection on these 16 labels is weak, so this is not 'the strategy's historical edge.' It is the economic record of the simplest pre-specified cousin: long yesterday's worst close-to-close return and short yesterday's best (`rev_cc_1`), sized to the same yuan target, from the first liquid 2701 session with 20 days of history through the day before the tape. Prior open interest had to be at least 10,000 lots on both legs. That window is 2026-08-19 to 2026-11-23, **32 sessions**.

- Net **72,621 yuan**, gross 92,860, fees 3,709, slippage 16,530.
- Win rate 56%, average session 2,269, max drawdown -53,620, Sharpe 1.90.
- Average return on summed single-leg margin 0.786% per session.

The window is thin because the filter is on the two legs the rule actually picks. Lead and tin 2701 open interest was a few hundred lots through the summer and only cleared 10,000 in mid-October, zinc in September, nickel in August. Sessions by month: 2026-08 1, 2026-09 1, 2026-10 14, 2026-11 16. A drawdown of -53,620 against a gain of 72,621 on 32 sessions is not an established edge.

The label-count winner is `persist`, which repeats the previous order. It is not a price rule, so there is no pre-tape backtest of it. The one-day reversal above is the pre-specified price cousin.

## The next signal

No price model in this study has a leave-one-out or walk-forward record that names the pair. What follows is the output of the rules anyway, so the cross-section and the repeat-guess are on the page, and the hit rates above are the part to use.

The daily file is complete through 2026-12-14. The snapshot treats 2026-12-15 as a finished session using the latest 5-minute trade at 2026-12-15 10:50:00, and the night print as that session's open. The signal this prices is **2026-12-16**, which opens at 21:00 on 2026-12-15 after the cash close. Until 15:00 the scores can still move. Fitting the pre-committed list on all 16 labels selects `persist` (3 exact in-sample). Its output for 2026-12-16 is long NI 9 (nickel) / short CU 2 (copper), sized at 1,000,000 yuan a leg on the snapshot price (NI 115090, CU 89380).

Walk-forward, that selection procedure hit 1 of 10 published sessions. Its call on the latest published session, made without that session's label: 2026-12-15: persist called long NI / short CU (hit). Actual was long NI 9 / short CU 2.

Cross-section at the snapshot. These are the inputs. A reversal rule longs the low score and shorts the high score. On the historical tape, doing that with these columns did not recover the pairs.

| Metal | Close-to-close into the snapshot | Session open-to-last | 5-day close-to-close | 20-day rich/cheap |
|---|---:|---:|---:|---:|
| CU | -1.8% | -1.6% | -5.1% | -0.60 |
| AL | 1.0% | 1.4% | -4.9% | -1.44 |
| ZN | 0.3% | 0.4% | -2.7% | +0.38 |
| PB | -1.0% | -1.0% | -0.5% | +1.53 |
| NI | -0.5% | -0.3% | -1.1% | +0.85 |
| SN | -1.7% | -2.1% | -5.0% | +0.66 |

Rank-logit mode on the same snapshot, full-sample coefficients: **long AL / short PB**. Leave-one-out on the historical tape is the accuracy to attach to this, not the sharpness of the probabilities. The fitted distribution is over-confident at this sample size. Top five pairs by that distribution:

| Rank | Pair | Fitted probability |
|---:|---|---:|
| 1 | long AL / short PB | 9.2% |
| 2 | long AL / short CU | 8.9% |
| 3 | long AL / short SN | 7.9% |
| 4 | long AL / short NI | 5.8% |
| 5 | long AL / short ZN | 5.2% |

Lots on the repeat-guess use the fitted yuan target and the snapshot price. A move into the 15:00 close can change a leg by one lot when the price sits on a rounding boundary. Re-run this script after the close. It replaces the proxy with the daily bar and, once that bar exists, folds the session into the closed backtest.

## Limits

Sixteen decisions by one book can confirm a simple sizing rule, which this tape does, and can reject a loud price rule, which this tape also does. They cannot separate a weak tilt from noise. Inventory, smelter news, or a single-name headline would produce pairs that are not the previous day's extremes, and none of those inputs are in the file. The backtest charges today's fee schedule and one tick per fill. It does not charge a missed night auction or a day when 2701 is the wrong month. The open position's mark uses the first 5-minute night print, which sits about two ticks off the daily open on the sessions where both exist.

## How to re-run

```
python analyze_strategy.py
```

Cached bars and the fee table are in `data/`. Tables and figures are in `output/`. This file is rewritten each run.

Stack: pandas, numpy, scipy, matplotlib, akshare. Prices are Sina daily and 5-minute bars. Fees are `futures_fees_info`. The trading calendar is `signal_rules.py` in the parent project, the same one the executor uses.
