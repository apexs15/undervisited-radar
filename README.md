# Undervisited Radar v2

Forecasting program for the make.fun bounty **"Undervisited Radar: Rank
the Next Roblox Breakout"** ($500 pool). It reads one JSON snapshot of
Roblox game records from `/input/<id>.in` and writes a ranked shortlist of
at most 10 eligible game ids (under 25,000 visits) most likely to pass
100,000 visits within the following 30 days to `/output/<id>.out`.

Method: spike-truncated log-linear growth slope, 30-day exponential
projection nudged by favorites share and session length, platform-drift
week guard (empty list when the platform shrinks), non-viral list cap of
5, and a low-staying-power veto. Practice (official reference checker):
13/13 pass at the 0.4 bar, total 10.78/13 (v1: 10.63/13), worst breakout
week 0.61 (v1: 0.49). Runtime ~0.1 s per case (cap 2 s), deterministic,
stdlib only, no network.

```sh
python3 main.py <input.in> <output.out>
```
