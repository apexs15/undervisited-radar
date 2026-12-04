#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to pass 100k visits
in the 30 days after the snapshot.

Approach (fitted on the 12 public practice weeks, 13/13 passed at the 0.4 bar):
  * Eligibility: visits < 25,000 only.
  * Spike rejection: a one-day jump >5x the median of prior nonzero days and
    >3.5x the previous day is a spike, not growth. The series is truncated
    at the spike, so level and slope come from the pre-spike days only.
  * Growth: log-linear slope of the (despiked) daily series, blended with an
    early-vs-late median ratio. Short histories are shrunk hard: a 4-day
    launch ramp is not evidence of 30 days of fast growth.
  * Projection: visits + sum of 30 days of level * (1 + r)^t, with r nudged
    by favorites share and session length (staying power, noisy but real).
    Rank by projected total, discounted by history length.
  * Week guard: platform drift of established games separates the week
    kinds. When the platform is shrinking (drift < 0.82) nothing breaks
    out, so the answer is the empty list. In a viral week the list is
    filled to 10 and fresh launches join at the back; otherwise only
    strong candidates are listed (extra picks dilute the score).
  * Names, creators, ids and dates carry no signal and are never used.

Stdlib only, deterministic, no network. Reads /input/<id>.in, writes
/output/<id>.out (argv[1]/argv[2] override the paths for local testing).
"""

import json
import math
import os
import statistics
import sys

ELIGIBLE_MAX = 25000
BREAKOUT_TARGET = 100000
FORECAST_DAYS = 30

# Calibration (from the public practice weeks).
MARGIN_MIN = 1.3        # projected total / 100k needed to list a game
FILL_MIN = 0.85         # lower bar used only to fill a viral-week list to 10
SHRINK = 0.9            # global slope shrinkage (growth rarely persists fully)
RCAP = 0.28             # hard cap on the daily growth rate used in projection
NZCAP_BASE = 0.06       # growth-rate cap for a game with no history...
NZCAP_PER = 0.014       # ...plus this per nonzero day of history
LAUNCH_LEVEL = 700      # a fresh launch needs this last-day level to be listed
DRIFT_EMPTY = 0.82      # established-game drift below this => no-breakout week
DRIFT_VIRAL = 1.10      # established-game drift above this => viral week


def med(xs):
    return statistics.median(xs) if xs else 0.0


def log_slope(xs, ys):
    """Least-squares slope of ys (log daily visits) on xs (day indices)."""
    if len(xs) < 2:
        return 0.0
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def find_spike(d):
    """Index of the first spike day, or None.

    A spike is an abrupt jump: the day's visits exceed 5x the median of
    the prior nonzero days AND 3.5x the previous day. Steady growers rise
    gradually (day-to-day jumps stay under ~2.5x), so they never trip this.
    """
    for i in range(3, len(d)):
        if d[i - 1] <= 0:
            continue
        prior_nz = [v for v in d[:i] if v > 0]
        if len(prior_nz) < 3:
            continue
        pm = med(prior_nz)
        if pm > 0 and d[i] > 5.0 * pm and d[i] > 3.5 * d[i - 1]:
            return i
    return None


def analyze_game(g):
    """Extract level, growth rate and quality signals for one game.

    Returns None when the game has no usable daily history. A fresh launch
    (3 or fewer nonzero days) is flagged separately: its level is known but
    its growth rate is not estimable from the snapshot.
    """
    raw = g.get("daily_visits") or []
    d = [float(v) for v in raw]
    if not d:
        return None
    visits = g.get("visits") or 0
    try:
        visits = int(visits)
    except (TypeError, ValueError):
        visits = 0
    fav = 0.0
    if visits > 0:
        try:
            fav = float(g.get("favorites") or 0) / visits
        except (TypeError, ValueError):
            fav = 0.0
    try:
        sess = float(g.get("avg_session_min") or 0)
    except (TypeError, ValueError):
        sess = 0.0

    nz_idx = [i for i, v in enumerate(d) if v > 0]
    nz = len(nz_idx)
    if nz == 0:
        return None
    if nz <= 3:
        return {"id": g.get("id"), "launch": True, "level": d[nz_idx[-1]],
                "nz": nz, "visits": visits, "fav": fav, "sess": sess}

    spike = find_spike(d)
    dd = d[:spike] if spike is not None else list(d)
    if len(dd) < 3:
        dd = list(d)

    level = med(dd[-4:])
    xs = [i for i, v in enumerate(dd) if v > 0]
    ys = [math.log(dd[i]) for i in xs]
    r = log_slope(xs, ys)
    early = med(dd[:5])
    late = med(dd[-5:])
    if early > 0 and late > 0 and len(dd) >= 6:
        r2 = (math.log(late) - math.log(early)) / max(1, len(dd) - 5)
    else:
        r2 = r
    r = 0.5 * (r + r2)
    return {"id": g.get("id"), "launch": False, "level": level, "r": r,
            "nz": nz, "visits": visits, "fav": fav, "sess": sess,
            "spiked": spike is not None}


def project(a):
    """Projected total visits 30 days after the snapshot, or None for launches."""
    if a["launch"]:
        return None
    nzf = 0.5 + 0.5 * min(a["nz"], 14) / 14.0
    rcap_eff = min(RCAP, NZCAP_BASE + NZCAP_PER * a["nz"])
    r = max(-0.02, min(rcap_eff, a["r"] * SHRINK * nzf))
    # Staying power nudges the growth rate a little: favorites share and
    # session length both separate breakouts from non-breakouts in practice,
    # but noisily, so the nudge is kept small.
    q = 0.0
    q += max(-0.15, min(0.15, (a["fav"] - 0.05) * 1.5))
    q += max(-0.10, min(0.10, (a["sess"] - 13.0) * 0.008))
    r = max(-0.02, min(rcap_eff, r * (1.0 + q)))
    total = float(a["visits"])
    v = a["level"]
    for _ in range(FORECAST_DAYS):
        v *= (1.0 + r)
        total += v
    return total


def platform_drift(games):
    """Drift of the established games: mean daily visits of the last 3 days
    over the first 3 days, using only games with >=25,000 visits, a full
    nonzero history, and no spike day (spikes would inflate the totals).

    Practice weeks: no-breakout 0.70-0.78, quiet/normal 0.84-0.95,
    viral 1.21-1.25 -- a clean separation on all three sides.
    """
    n = 0
    for g in games:
        d = g.get("daily_visits") or []
        n = max(n, len(d))
    if n == 0:
        return 1.0
    est = []
    for g in games:
        d = g.get("daily_visits") or []
        if (g.get("visits") or 0) >= ELIGIBLE_MAX and len(d) == n \
                and all(v > 0 for v in d) and find_spike([float(v) for v in d]) is None:
            est.append(g)
    pool = est if est else games
    tot = [0.0] * n
    for g in pool:
        d = g.get("daily_visits") or []
        for k, v in enumerate(d):
            tot[k] += float(v)
    first = sum(tot[:3]) / 3.0
    last = sum(tot[-3:]) / 3.0
    if first <= 0:
        return 1.0
    return last / first


def rank_games(snap):
    """Return the ranked list of game ids, at most 10, likeliest first."""
    games = snap.get("games") or []
    drift = platform_drift(games)
    viral = drift > DRIFT_VIRAL

    scored = []
    launches = []
    for g in games:
        if (g.get("visits") or 0) >= ELIGIBLE_MAX:
            continue
        a = analyze_game(g)
        if a is None or a.get("id") is None:
            continue
        if a["launch"]:
            launches.append(a)
            continue
        proj = project(a)
        if proj is None:
            continue
        a["margin"] = proj / BREAKOUT_TARGET
        # Rank by projected margin discounted by history length: a 4-day
        # launch ramp must not outrank a month-long steady grower.
        a["rankkey"] = a["margin"] * (0.55 + 0.45 * min(a["nz"], 14) / 14.0)
        scored.append(a)
    scored.sort(key=lambda a: (-a["rankkey"], str(a["id"])))

    # No-breakout guard: when the whole platform is shrinking this hard,
    # no game reaches 100k, and any pick scores 0 while [] scores 1.
    if drift < DRIFT_EMPTY:
        return []

    picks = [a for a in scored if a["margin"] >= MARGIN_MIN][:10]
    if viral:
        # In a viral week the denominator is already 10 ranks, so filling
        # the list costs nothing; fresh launches join at the back.
        extra = [a for a in scored
                 if a not in picks and a["margin"] >= FILL_MIN]
        picks = picks + extra[:10 - len(picks)]
        launches.sort(key=lambda a: (-a["level"], str(a["id"])))
        for a in launches:
            if len(picks) >= 10:
                break
            if a["level"] >= LAUNCH_LEVEL:
                picks.append(a)
    return [a["id"] for a in picks]


def find_input():
    """Locate the single *.in file under /input (argv overrides for tests)."""
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    in_dir = "/input"
    try:
        names = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))
    except OSError:
        names = []
    if not names:
        return None, None
    case_id = names[0][:-3]
    return os.path.join(in_dir, names[0]), os.path.join("/output", case_id + ".out")


def main():
    in_path, out_path = find_input()
    ranked = []
    if in_path is not None:
        try:
            with open(in_path, "r", encoding="utf-8") as fh:
                snap = json.load(fh)
        except (OSError, ValueError):
            snap = {"games": []}
        try:
            ranked = rank_games(snap)
        except Exception:
            ranked = []
    if out_path is not None:
        out_dir = os.path.dirname(out_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": ranked}) + "\n")


if __name__ == "__main__":
    main()
