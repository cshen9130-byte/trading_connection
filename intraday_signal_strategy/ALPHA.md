# Where the profit comes from

The book is trying to get paid for one metal outperforming another over a single session, with the two legs sized to the same yuan so a move in the whole base-metal complex drops out. On the fifteen closed sessions that is exactly what happened. Of **211,280 yuan** gross, **214,340** came from the relative move and **-3,060** came from the small mismatch in the two notionals. The long legs contributed 97,205 and the short legs 114,075. Both sides of the hedge were part of the profit. The common up-and-down was not.

## The trade it is built to be

Six SHFE metals, contract 2701: copper, aluminum, zinc, lead, nickel, tin. One long, one short. Open together at 21:00, flat by 14:55. Each leg is the nearest lot count to 1,000,000 yuan on the previous close, so the two sides are about the same size. The average absolute mismatch in this tape was 68,000 yuan, against a million a side.

A position like that has a simple payoff. If copper and lead both rally 2%, the long and the short cancel and the book is roughly flat. If lead rallies 2% and copper rallies 0.5%, the long lead leg keeps the 1.5% gap between them. The whole profit is that gap. There is no second source.

Across these fifteen sessions the long leg beat the short leg by **1.48% per session** on average. Thirteen of the fifteen relative moves were in their favor (one-sided binomial p 0.004 against a coin flip). The t-statistic on the fifteen relative returns is 3.74. That number describes this fortnight of their calls. It is a short record, and it is not a rule we can run without their pair list. It is still the entire profit.

## Why a wrong call tends to lose less than a right call makes

The two losing sessions were the ones where the two metals barely separated, or separated only a little.

| Session | What happened | Long leg | Short leg | Pair |
|---|---|---:|---:|---:|
| 25 Nov, long aluminum / short nickel | Both fell. Aluminum fell 2.83%, nickel 1.59%. | -27,000 | +16,650 | -10,350 |
| 9 Dec, long lead / short zinc | Both moved less than 0.2%. Smallest relative move of all 15 possible pairs that day. | -1,950 | +1,400 | -550 |

On 25 November the hedge did the job the user described. An outright long aluminum book would have lost 27,000. The short nickel leg handed 16,650 of that back, because nickel fell too. The book was left with the 1.2% by which aluminum fell *more* than nickel. The hedge removed the shared decline. It did not cap the relative loss. Had they been short tin on 4 December and tin had rallied the way it actually fell, the relative loss would have been as large as that day's gain.

Winning sessions averaged **17,091 yuan**. Losing sessions averaged **-5,450**. The absolute relative move was 1.81% on winning days and 0.64% on losing days. So in this sample they were wrong on the quieter days and right on the days the link slipped by more. That is why the losers look small. It is a property of which days they missed, plus the hedge deleting the common move. It is not a payoff that is large when right and automatically small when wrong on the same size of departure.

## The departure is real. It is not the 09:00 gap, and it is not a broken correlation.

Two different things can be meant by a gap.

The clock gap inside the hold is 01:00 to 09:00, when the night session has shut and the day session has not opened. They are in the position the whole time, so if one metal reopened far from the other, that gap would be theirs. On the ten sessions with a full 5-minute path (1 December through 14 December):

| Slice of the hold | Gross yuan | Share |
|---|---:|---:|
| Night, 21:00¨C01:00 | 104,400 | 58% |
| Gap, 01:00¨C09:00 | 3,510 | 2% |
| Day, 09:00¨C15:00 | 71,985 | 40% |

The morning gap never carried a day. Its largest print was +3,830, on 7 December. The night and the day session were an order of magnitude larger, in both directions. 4 December is the clean example. They were short tin. Tin was 324,800 at the 21:00 entry and still 323,660 at 09:00. The gap was nothing. Tin then sold off to 304,960 by 15:00, and that day-session divergence was +40,500 of the pair. 7 December is the other shape: tin rallied from 307,620 to 320,600 during the night (+33,140 for the pair) and the day session gave 15,800 of it back. Both were continuous trading, not a reopen jump.

The other reading of "gap" is the gap *between the two metals*. That one is the strategy. Every yuan of profit is the long leg's return minus the short leg's return.

It is not, in this tape, a bet that the pair's correlation has just broken. The chosen pairs still moved together: 20-day return correlation averaged **0.58**, ranging from 0.15 (aluminum/nickel on 25 November, the losing day) to 0.76. The pair whose correlation had fallen the most versus its own 60-day history was never the pair they held, on any of the fifteen days. The metal that had diverged the most from the other four was inside their pair on 3 of 15 days. A random pair would have contained that metal on about 5 of 15. They were not picking the broken link, and they were not picking the outlier versus the complex.

Their own pair's relative move ranked 7th of 15 possible pairs on a typical day (median). They did not capture the biggest departure on the board. They captured an ordinary-sized departure, and they had the sign.

## The direction that actually paid

Conditional on the two metals they had already chosen, the stance was usually to own the one that had cheapened. On a 20-day z-score of the log price ratio, the long leg was the cheap leg on **11 of 15** days (p 0.06 against a coin flip). Ten of those eleven then snapped back and paid. The eleventh was 25 November: aluminum was already the cheap one versus nickel, it cheapened further, and that was the -10,350.

So the economic picture inside the pair is a one-session reversion. The leg that has lagged its partner is the long, the leg that has run ahead is the short, and the hold is long enough for part of that gap to close while both markets are open. The night session collected more of it than the day session. The 09:00 reopen collected almost none.

That stance does not tell us which two metals they will pick. The same cheap-versus-rich rule, applied to the most stretched pair in the whole complex, still does not reproduce the orders. The pair is chosen somewhere else. Once it is chosen, the profit in this sample is the cheap leg catching up.

## What has to stay true for it to keep making money

The hedge will keep deleting the complex's own move for as long as the two legs are sized to the same yuan and stay positively correlated. That part does not need a forecast. The profit on top of the hedge is the sign of the relative move. In this fortnight the sign was right 13 times out of 15, and right on the days the relative move was large (tin on 4, 7 and 8 December, copper against lead and nickel on 11 and 14 December). If the sign is only a coin flip, those same large days become the losses, because nothing in the hedge caps a relative move. The small-loss days are the days the two metals do not separate.

`analyze_alpha.py` rebuilds `output/alpha_trades.csv`, `output/alpha_segments.csv`, `output/alpha_spread_vs_hedge.png` and `output/alpha_segments.png` from the cached bars.
