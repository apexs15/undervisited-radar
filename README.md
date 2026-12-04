# Undervisited Radar

[![make.fun](https://img.shields.io/badge/make.fun-bounty-blue)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Undervisited Radar](https://img.shields.io/badge/Undervisited_Radar-Roblox_Breakout-green)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Prize pool](https://img.shields.io/badge/prize-%24500-orange)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

[View on make.fun](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A forecasting program for the make.fun bounty **"Undervisited Radar: Rank
the Next Roblox Breakout"**. It reads one JSON snapshot of Roblox game
records from `/input/<id>.in` and writes a ranked shortlist of at most 10
eligible game ids (under 25,000 visits) most likely to pass 100,000 visits
within the following 30 days to `/output/<id>.out`.

## How it works

- **Eligibility:** only games with fewer than 25,000 total visits.
- **Spike rejection:** a one-day jump over 5x the median of prior nonzero
  days (and 3.5x the previous day) is a spike, not growth. The series is
  truncated at the spike, so level and slope come from pre-spike days only.
- **Growth:** log-linear slope of the despiked daily series, blended with an
  early-vs-late median ratio. Short histories are shrunk hard — a 4-day
  launch ramp is not evidence of 30 days of fast growth.
- **Projection:** visits plus 30 days of `level * (1 + r)^t`, with the growth
  rate nudged by favorites share and session length (staying power).
  Games are ranked by projected total, discounted by history length.
- **Week guard:** the drift of established games separates week kinds. When
  the platform is shrinking (drift < 0.82) the answer is the empty list —
  the only passing answer on a no-breakout week. In a viral week the list
  is filled to 10 and fresh launches join at the back; otherwise only
  strong candidates are listed, since extra picks dilute the score.
- Names, creators, ids and dates carry no signal and are never used.

## Practice results (grade-local, reference checker)

13/13 public cases pass at the 0.4 bar (ex1 needs 1.0):

| case | score | case | score | case | score |
| ---- | ----- | ---- | ----- | ---- | ----- |
| ex1  | 1.000 | p05  | 0.494 | p09  | 0.839 |
| p01  | 0.613 | p06  | 0.692 | p10  | 1.000 |
| p02  | 1.000 | p07  | 0.735 | p11  | 1.000 |
| p03  | 0.765 | p08  | 0.797 | p12  | 1.000 |
| p04  | 0.699 |      |       |      |       |

Runtime is ~0.06 s per case (cap 2 s), deterministic (byte-identical
repeat runs), stdlib only, no network.

## Run locally

```sh
python3 main.py <input.in> <output.out>
```
