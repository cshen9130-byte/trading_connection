# Hypothesis checks H1-H22

Tape: 19 sessions, 24 November through 18 December 2026. Features use the previous session. A hypothesis that needs announcement clock times, the order book, strategy logs, or a longer signal file is marked untestable.

## What changes the earlier reading

The short-leg mean run is still longer than the long-leg mean run: 1.90 days against 1.36. Against independent random pairs the mean gap has p = 0.0029. The median run is 1 day on both sides. The log-rank p is 0.17. After dropping the copper short run of 5 days and the lead short run of 3 days, the mean gap on the remaining days is 0.15. The stickiness sits in a few longer short runs.

A date-block bootstrap of the observed tape does not keep the mean gap away from zero at short blocks. With block length 2, the 5th percentile of the gap is -0.10, and 19 percent of resamples have a gap at or below zero. With block length 5, the 5th percentile is 0.08.

## Verdicts

| ID | Verdict | Result |
| --- | --- | --- |
| H1 | Not supported | Short-run length versus warrant, premium, turnover and open interest has Spearman correlations between -0.31 and 0.22 on 10 short runs. The longest short run is copper, the high-turnover leg. Every leg is a 2701 future, so a stock-style borrow constraint does not apply. |
| H2 | Supported | Both medians are 1. Long runs: ten of 14 last 1 day. Short runs: six of 10 last 1 day. Log-rank p = 0.17. |
| H3 | Not supported | On the 9 handoffs where the short metal stayed, its warrant sign also stayed. The same metal's warrant sign was unchanged on 14 of 18 handoffs, and any metal's warrant sign was unchanged on 74 of 108 day pairs. Daily signals cannot be shortened by 5-minute data. |
| H4 | Split | Short continuation was 5 of 9 after a down market day and 4 of 9 otherwise. The long leg's prior 5-day return was negative on 15 of 19 days; the equal-weight market was negative on 14 of 19. After beta adjustment the long 5-day return was negative on 10 of 19. |
| H5 | Untestable | No rule log and no discretionary exit record. |
| H6 | Not supported | Preserving each metal's appearance count, the chance of a top-three share of at least 10 of 19 is 0.23. The uniform-pair chance is 0.21. |
| H7 | Not supported | Repeat days had a median absolute 20-day z of 0.25, against 0.73 on other days. Reverse days had median 0.73, Mann-Whitney p = 0.44. |
| H8 | Not supported | Pair frequency and median 20-day correlation have Spearman 0.24. Copper/tin had the highest correlation, 0.92, and never traded. All six metals are one sector. |
| H9 | Not supported | The four reverse reappearances came 7, 4, 13 and 2 sessions after the previous appearance. Consecutive repeats are 1 session apart. |
| H10 | Partly open | Warrant files have dates and no clock time. On the previous-session alignment, copper warrant change splits the copper side on 8 of 8 sessions. One session earlier, shorts followed an increase on 4 of 5 and longs followed a decrease on 2 of 3. |
| H11 | Not supported | From 20 November to 17 December, copper warrants ranged from 1,872 to 33,258, a max/min ratio of 17.8. The other five metals had ratios from 1.08 to 1.74. All six contracts are 2701. |
| H12 | Not supported | The copper sign split does not appear on the other metals. The cached inventory series equals the registered-warrant series on every overlapping date. |
| H13 | Daily test shows no lead | Over about 24 copper warrant days, the correlation of warrant change with the next day's copper return is -0.12. Intraday order cannot be recovered. |
| H14 | Split | Beta adjustment lowers the prior 1-day long-minus-short count from 15 of 19 to 13 of 19. The prior 5-day count stays 7 of 19. The long leg's own 5-day decline is mostly the market. |
| H15 | Partly supported | The prior 1-day and 5-day long-minus-short gaps correlate 0.52. After a linear control for the 5-day gap and the market, the residual 1-day gap is positive on 10 of 19 days. The raw 1-day mean gap already had t-test p = 0.23. |
| H16 | Not supported | Long premium above short premium: 9 of 19. Long premium change above short: 9 of 19, t-test p = 0.79. |
| H17 | Untestable | No bid-ask or impact-cost series. |
| H18 | Not supported | On the 9 days a short run ended, short open interest fell on 5 days. On the 9 days it continued, open interest also fell on 5 days. Mann-Whitney p = 0.46. |
| H19 | Supported as a caution | The random-pair p stays 0.0029. The observed mean gap is not stable under a 2-day or 3-day block bootstrap. |
| H20 | Partly supported | In a six-test family, the mean-gap p stays 0.017 after Bonferroni. Pair concentration, basis and ATR do not. The 1-day sign count and the copper warrant split survive FDR and miss Bonferroni. |
| H21 | Untestable | The signal file still ends on 18 December. Inside this tape the mean gap is 0.29 on the first 9 days and 1.33 on the last 10. |
| H22 | Untestable | Five pairs never appeared. Copper/tin is one of them. |

## Family used for H20

| Test | Raw p | FDR | Bonferroni |
| --- | ---: | ---: | ---: |
| Short mean run minus long mean run | 0.0029 | 0.017 | 0.017 |
| Pair chi-square | 0.22 | 0.33 | 1.00 |
| Long prior 1-day return above short, sign count | 0.0096 | 0.029 | 0.058 |
| Copper warrant sign split | 0.018 | 0.036 | 0.11 |
| Long spot premium above short | 0.68 | 0.68 | 1.00 |
| Short ATR above long | 0.65 | 0.68 | 1.00 |

The 1-day return result uses the sign count. The two-sided t-test on the same gap has p = 0.23.
