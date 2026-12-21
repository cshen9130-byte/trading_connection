# Close-to-open factors against the 19 pairs

Each factor is measured at the previous session, using figures that were public before the 21:00 open. The rule longs the metal with the lowest reading and shorts the highest, and the reverse. A random ordered pair matches 1 time in 30. Nineteen signals run from 24 November to 18 December 2026.

## Result

The best exact match is 3 of 19, from two warrant rules:

- Long the metal whose registered warrants fell the most yesterday, short the metal whose warrants rose the most. Hits: 24 November ZN/PB, 26 November ZN/SN, 16 December ZN/CU.
- The same rule on the 5-day warrant change. Hits: 10 December PB/CU, 11 December PB/CU, 16 December ZN/CU.

Forty-eight extreme rules were scored. On 4,000 shuffles of the 19 labels, the best rule reached 3 or more hits in 60 percent of the draws. A 3-of-19 match is the usual result of this search.

The view-plus-hedge rule matched at most 3 of 19: short the metal whose spot premium rose the most, and long the metal with the highest 40-day correlation to it. Hits: 24 November, 30 November, 3 December. That count also sits inside the shuffled-label range.

## What was scored

| Factor | Coverage | Best exact | Inside the traded pair |
| --- | --- | --- | --- |
| Spot premium level, and its change from the prior session | 19 | 0 / 19 | 10 / 19 |
| Import window: SHFE close versus LME times Bank of China USD/CNY times 1.13, and the change in that window | 19 | 2 / 19 | 10 / 19 |
| Spot versus the same import parity | 19 | 2 / 19 | 10 / 19 |
| Registered warrants: level, 1-day change, percent change, 5-day change | 19 | 3 / 19 | Percent change: long leg lower on 16 / 19 |
| 2701 share of 2701 plus 2702 open interest, and the 1-day and 5-day change in 2701 open interest | 19 | 1 / 19 | 13 / 19 on the 5-day open-interest change |
| Top-20 broker net, net change, and top-5 long share, on the 2701 contract | 19 | 2 / 19 | 10 / 19 |
| 25-delta put price versus 25-delta call price, and at-the-money put versus call | 19 | 1 / 19 | 13 / 19 |
| Previous night return, and that return minus the six-metal average | 13 | 1 / 13 | Long leg stronger on 10 / 13 |
| 15:00 close versus the session volume-weighted price | 13 | 1 / 13 | 7 / 13 |
| 5-minute lead of the other five, day session and night session | 14 and 13 | 2 / 14 | 9 / 14 |
| LME move from 15:00 to 20:30 Beijing | none | unscored | unscored |

The 5-minute cache starts at 10:55 on 30 November, so the session-path factors cover the later signals only.

The London minute series that is reachable covers the current London day only. The London daily close prints after 21:00 Beijing, so it was left out of the decision window.

## Warrants and the copper leg

SHFE publishes registered warrants and the day's change. A separate cancelled-warrant total is not on that report. The change is the published delivery figure used here.

Copper warrants went from 1,872 tonnes on 8 December to 33,258 on 15 December, then fell 9.6 percent and 24.2 percent. The book was short copper from 10 to 16 December and long copper on 17 and 18 December. On those eight copper sessions, the long leg's warrant percent change was below the short leg's on all eight. On the eleven sessions with no copper leg, the same comparison held on 8.

The warrant-change ranking named the long metal on 9 of 19 days and the short metal on 8 of 19. From 10 to 16 December the short side of that ranking was copper on every day, and the published short was copper on every day. The long side matched only on 16 December.

## Files

- `analyze_guess3.py`
- `output/guess3_panel.csv`
- `output/guess3_tests.csv`
- `output/guess3_hedge.csv`
- `output/guess3_search.json`
