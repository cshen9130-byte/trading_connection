# Findings

These are the conclusions the signal file and the tests support. The tape is 19 sessions, 24 November through 18 December 2026. A result that only appeared on a shorter window, that depends on a baseline computed after seeing the sample, or that a search of the same size produces on shuffled labels, is left out.

## The book

The universe is six SHFE metals, all the 2701 contract: copper, aluminum, zinc, lead, nickel, tin. Each signal is one long leg and one short leg. The two legs open together at 21:00 and close together at 15:00 of that trading day. A Monday session opens on Friday night. Every weekday session in the window has a pair.

Lots follow one sizing rule. Round 1,000,000 yuan, divided by the previous close times the contract multiplier, to the nearest lot. That rule reproduces all 38 published legs. Nickel and tin are 1 tonne a lot. Copper, aluminum, zinc and lead are 5 tonnes. The usual lots are CU 2, AL 9, ZN 8 or 9, PB 13, NI 8 or 9, SN 3. The 8-versus-9 flips are the rounding boundary.

## What the published signals made

Entry is the session open and exit is the 15:00 close. Net subtracts the open fee, the close-today fee, and one tick of slippage on each of the four fills.

- Gross: 216,600 yuan.
- Net: 202,026 yuan.
- Gross positive on 16 of 19 sessions. Net positive on 15 of 19.
- The three gross losses are 25 November, long aluminum and short nickel, -10,350; 9 December, long lead and short zinc, -550; 16 December, long zinc and short copper, -9,150.

On the same 19 sessions, 20,000 random long/short pairs, sized by the same yuan rule and charged the same costs, finished with a mean net of -14,375 yuan. Fifty of those 20,000 paths finished at or above the signal. The signal beat that day's median pair on 16 of 19 sessions. Mean rank was 9.2 of 30. The three sessions below the median were 25 November, rank 20; 9 December, rank 17; 16 December, rank 23. On 18 December, long copper and short nickel, the signal was rank 1.

This comparison describes these 19 sessions. It is the record of the published pairs, not a forecast of the next one.

## Where the profit comes from

The two legs are close to the same yuan size, so a move that lifts or drops the whole complex largely cancels. The profit is the long leg's return minus the short leg's return.

On these 19 sessions the long leg beat the short leg on 16 days. Of 216,600 yuan gross, 220,360 came from that relative move and -3,760 came from the leftover mismatch in the two notionals.

On the 14 sessions with a full 5-minute path, 1 December through 18 December, the gross split was:

| Slice of the hold | Gross yuan | Share |
| --- | ---: | ---: |
| Night, 21:00 to 01:00 | 111,870 | 61% |
| Break, 01:00 to 09:00 | 5,530 | 3% |
| Day, 09:00 to 15:00 | 65,090 | 36% |

The night session and the day session carry the result. The 09:00 reopen is a small part of it.

## What the orders themselves show

Four pairs were held for exactly two sessions, with the same lots on both days:

- 7 and 8 December, long tin and short zinc
- 10 and 11 December, long lead and short copper
- 14 and 15 December, long nickel and short copper
- 17 and 18 December, long copper and short nickel

No pair was held for a third session. After the second day of the first three repeats, the next signal changed. 18 December has no following signal in the file.

The short leg stays in place longer than the long leg. Split into consecutive runs of the same metal on the same side:

| Side | Runs | Mean length | Changes across 18 handoffs |
| --- | ---: | ---: | ---: |
| Long | 14 | 1.36 days | 13 |
| Short | 10 | 1.90 days | 9 |

The long short runs are lead on 1 to 3 December, zinc on 7 to 9 December, and copper on 10 to 16 December. After dropping the copper run of 5 days and the lead run of 3 days, the remaining short runs still average 1.56 days. Against 19 days of independent random ordered pairs, the gap between the short mean and the long mean has a simulated p of 0.0027. The turnover gap has a simulated p of 0.051.

The short metal and its direction stayed the same on 9 of 18 handoffs. A random ordered pair does that on 1 of 6 handoffs. The exact pair repeated on 4 of 18 handoffs, against 1 of 30.

Retaining at least one metal, regardless of side, happened on 14 of 18 handoffs. The random baseline for that event is 60 percent, and the one-sided p is 0.094. That broader count does not clear the random baseline.

## Pair frequency

The unordered pairs that appeared most often are copper/nickel 4 times, lead/zinc 3 times, and tin/zinc 3 times. Those three pairs account for 10 of 19 sessions. Five of the 15 possible pairs never appeared. Four pairs later appeared in the opposite direction: lead/zinc, tin/zinc, copper/zinc, and copper/nickel.

This concentration does not reject a uniform draw. With 19 sessions and 15 pairs, the chi-square statistic is 18.1 and the simulated p is 0.22. The top three pairs were chosen after seeing the sample. The chance that a random tape has a top-three share of at least 10 of 19 is 0.21. The 10 of 19 count is a description of this tape.

## What the tests rule out

A random ordered pair matches 1 time in 30. None of the rules below recovers the published pair at a rate that survives the size of the search.

- Prior 21:00 gaps, the last hour into the close, and the close against settlement do not pick the two metals.
- The first factor list, including gaps, basis, the 2701/2702 curve, inventory, returns, volatility and implied volatility, tops out at 3 exact hits in 19. Those three hits are the inventory and curve rules, and they sit on a handful of copper days.
- A ridge model and a shallow forest on those factors do not name the next pair out of sample. Walk-forward, the full-factor ridge hit 0 of 13 and the forest hit 1 of 13. Leave-one-out, the forest hit 0 of 19. The in-sample forest fit of 9 of 19 is memorization of this tape.
- The second factor list, including LME daily return, SHFE versus LME, liquidity, residual return, and the proposed combined score, tops out at 2 of 19. The combined score hit 0 of 19 in either direction. The most stretched 20-day pair, traded as a reversion, hit 0 of 19.
- The close-to-open list tops out at 3 of 19, from the registered-warrant change. Across 48 rules, shuffled labels reached 3 or more hits in 60 percent of 4,000 draws. Spot-premium change, the import window with 13 percent VAT, 2701 open-interest share, the top-20 broker book, option put-call prices, the previous night, the close against session VWAP, and 5-minute lead-lag do not name the pair. A view metal plus its highest-correlation hedge also tops out at 3 of 19.

Later checks, each aimed at one stated rule, also leave the pair unnamed:

- Daily registered-warrant change: the short leg's change exceeded the long leg's on 16 of 19 days, and the mean difference was positive. On the 8 sessions with a copper leg the difference was positive every day. On the 11 sessions with no copper leg the short change was higher on 8 days, and the sign test p is 0.11. The weekly warrant change does not separate the legs. Lead was short on 4 days while lead warrants were falling, from 8,260 tonnes on 20 November to 5,456 on 17 December.
- Roll yield, 2701 over 2702 minus 1: the long leg's roll yield exceeded the short leg's on 9 of 19 days. Using the main contract against the next month, or the nearest month with at least 10,000 lots of open interest, gives 9 of 19 and 10 of 19.
- Spot premium, spot over the 2701 settlement minus 1: the long leg's premium exceeded the short leg's on 9 of 19 days. Every short leg in the sample had a positive premium. Lead, on its 4 short days, had a premium of about 2.2 to 2.7 percent.
- Correlation: the traded pair's 20-day return-correlation median was 0.610, against 0.582 for the other pairs on the same days, Mann-Whitney p 0.12. The 60-day median was 0.436, against 0.455. The traded pair's 20-day ratio |z| median was 0.71, against 0.98 for the other pairs. Copper/tin had the highest 20-day correlation in the window and was never traded.
- LME return known before 21:00: the long leg's last completed LME return exceeded the short leg's on 12 of 19 days, p 0.18. The cross-sectional slope of that LME return onto the signal day's Shanghai open-to-close return averaged -0.10, and the slope was positive on 10 of 19 days.
- Short-leg volatility and liquidity: the short leg's ATR exceeded the long leg's on 8 of 19 days. The 20-day volatility count was 10 of 19, turnover 9 of 19, and open interest 10 of 19. Aluminum was never the short leg.

The LME move from 15:00 to 20:30 Beijing was not scored. The minute series that can be fetched covers the current London day only, and the London daily close prints after the 21:00 entry.

Repeating yesterday's pair hits only on the four repeat pairs. That describes those repeats. It does not say which pair comes next after a change.

## Alignments inside a pair that was already chosen

These counts describe the side, once the two metals are known. They do not select the two metals.

| Reading at the previous close | Long leg versus short leg | Days |
| --- | --- | ---: |
| 1-day close-to-close return | Long was stronger | 15 / 19 |
| 10-day close-to-close return | Long was weaker | 14 / 19 |
| 1-day warehouse inventory change | Long inventory change was lower | 16 / 19 |
| 20-day return skew | Long skew was lower | 16 / 19 |
| 1-day registered-warrant percent change | Long warrant change was lower | 16 / 19 |
| Previous night return, sessions with a 5-minute path | Long night return was higher | 10 / 13 |

The 1-day return gap has a sign count of 15 of 19. The mean gap is +0.52 percent, and the two-sided t-test p is 0.23. The 3-day gap is positive on 12 of 19 days. The 5-day gap is positive on 7 of 19 days. These windows do not settle a momentum rule or a reversal rule.

The inventory and warrant counts concentrate on copper. Warehouse copper stock rose from 1,872 on 8 December to 33,258 on 15 December, then fell. Registered copper warrants followed the same path. On the 11 sessions with no copper leg, the long inventory change was lower on 8 days, and the long warrant percent change was lower on 8 days.

On the 8 sessions that included copper, the warrant change known before the open split with the copper side. The 5 short-copper signals followed warrant changes of +163, +50, +53, +106 and +43 percent. The 3 long-copper signals followed changes of -38, -9.6 and -24 percent. Eight copper sessions are a small sample. On the 16 December close, the day before copper flipped from short to long, copper warrants had already fallen from 33,258 to 30,056 tonnes, the copper close had risen from 90,000 to 91,500, and 2701 open interest had fallen. Daily data do not order those three moves inside that day.

The 20-day cheap-versus-rich stance does not hold on the full tape. The long leg was the cheap side of its own pair, on the 20-day z-score of the log price ratio, on 11 of 19 sessions.

## Still open

The pair-selection rule is unrecovered. The short leg is stickier than the long leg on this tape. The tests above do not identify the input that chooses the short metal, or the input that chooses its partner. The London move during the Shanghai close, from 15:00 to 20:30, is still unmeasured on these dates.
