#!/usr/bin/env python3
"""Undervisited Radar v2: rank the games likeliest to pass 100k visits in
the 30 days after the snapshot. Reads one snapshot from /input/<id>.in,
writes {"ranked": [...]} to /output/<id>.out (argv[1]/argv[2] override for
local tests). Stdlib only, deterministic, no network, ~0.1 s per case.

Method: only games under 25,000 visits are eligible. A one-day jump over
5x the median of prior nonzero days (and 3.5x the previous day) is a spike,
not growth, so the series is cut there; no breakout in the 12 practice
weeks ever had one, while 240 non-breakouts did. Growth is the log-linear
slope of the despiked series blended with an early/late median ratio,
shrunk for short histories and capped by history length. The projection
compounds that rate for 30 days off the recent level, nudged a little by
favorites share and session length (staying power). Established-game drift
names the week: under 0.82 nothing breaks out, so the answer is empty;
over 1.10 it is viral and the list fills to 10. v2 changes: outside viral
weeks the list is capped at 5 (picks past rank 3 in quiet weeks never hit
in practice and only dilute the score), and a veto drops any pick with
favorites under 3% and sessions under 10 minutes unless its projected
margin tops 3x. Fresh launches (3 or fewer nonzero days) can only join the
back of a viral list, with last-day level >= 700 and favorites >= 6%.
Names, creators, ids and dates carry no signal and are never used.
"""

import json
import math
import os
import statistics
import sys

CAP = 25000          # eligibility: visits under this
TARGET = 100000      # breakout threshold
DAYS = 30            # forecast horizon
NEED = 1.3           # projected total / TARGET to list a game
FILL = 0.85          # lower bar used only to fill a viral-week list to 10
SHRINK = 0.9         # global slope shrinkage; growth rarely persists fully
RMAX = 0.28          # hard cap on the daily growth rate in the projection
DRIFT_EMPTY = 0.82   # established-game drift below this => no-breakout week
DRIFT_VIRAL = 1.10   # established-game drift above this => viral week
SHORT = 5            # non-viral list cap
LVL_LAUNCH = 700     # last-day level a launch needs to join a viral list
FAV_LAUNCH = 0.06    # favorites share a launch needs as well
VETO_FAV = 0.03      # veto: favorites below this ...
VETO_SESS = 10.0     # ... and sessions below this ...
VETO_MARGIN = 3.0    # ... unless the projected margin clears this


def _med(xs):
    return statistics.median(xs) if xs else 0.0


def _slope(xs, ys):
    """Least-squares slope of log daily visits on day index."""
    if len(xs) < 2:
        return 0.0
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def _spike(d):
    """Index of the first spike day, or None.

    A spike jumps over 5x the median of the prior nonzero days and over
    3.5x the previous day. Steady growers rise gradually and never trip it.
    """
    for i in range(3, len(d)):
        if d[i - 1] <= 0:
            continue
        prior = [v for v in d[:i] if v > 0]
        if len(prior) < 3:
            continue
        pm = _med(prior)
        if pm > 0 and d[i] > 5.0 * pm and d[i] > 3.5 * d[i - 1]:
            return i
    return None


def _features(g):
    """Level, growth rate, quality signals for one game, or None.

    Returns a dict; "launch" is True when 3 or fewer days have visits, so
    no slope can be estimated and only the last-day level is carried.
    """
    raw = g.get("daily_visits") or []
    d = [float(v) for v in raw]
    nz = [i for i, v in enumerate(d) if v > 0]
    if not nz:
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
    if len(nz) <= 3:
        return {"id": g.get("id"), "launch": True, "level": d[nz[-1]],
                "visits": visits, "fav": fav, "sess": sess, "nz": len(nz)}
    cut = _spike(d)
    dd = d[:cut] if cut is not None else list(d)
    if len(dd) < 3:
        dd = list(d)
    xs = [i for i, v in enumerate(dd) if v > 0]
    ys = [math.log(dd[i]) for i in xs]
    r = _slope(xs, ys)
    early = _med(dd[:5])
    late = _med(dd[-5:])
    if early > 0 and late > 0 and len(dd) >= 6:
        r = 0.5 * (r + (math.log(late) - math.log(early)) / max(1, len(dd) - 5))
    return {"id": g.get("id"), "launch": False, "level": _med(dd[-4:]),
            "r": r, "visits": visits, "fav": fav, "sess": sess,
            "nz": len(nz), "spiked": cut is not None}


def _total(a):
    """Projected total visits 30 days out for a non-launch game."""
    nzf = 0.5 + 0.5 * min(a["nz"], 14) / 14.0
    rcap = min(RMAX, 0.06 + 0.014 * a["nz"])
    r = max(-0.02, min(rcap, a["r"] * SHRINK * nzf))
    q = max(-0.15, min(0.15, (a["fav"] - 0.05) * 1.5))
    q += max(-0.10, min(0.10, (a["sess"] - 13.0) * 0.008))
    r = max(-0.02, min(rcap, r * (1.0 + q)))
    tot = float(a["visits"])
    v = a["level"]
    for _ in range(DAYS):
        v *= (1.0 + r)
        tot += v
    return tot


def _drift(games):
    """Drift of established games: mean daily visits of the last 3 days
    over the first 3 days. Uses games with >=25,000 visits, a full nonzero
    history and no spike day; falls back to all games when there are none.

    Practice weeks: no-breakout 0.70-0.78, quiet/normal 0.84-0.95,
    viral 1.21-1.25 -- clean separation on all three sides.
    """
    n = 0
    for g in games:
        n = max(n, len(g.get("daily_visits") or []))
    if n == 0:
        return 1.0
    est = []
    for g in games:
        d = g.get("daily_visits") or []
        if (g.get("visits") or 0) >= CAP and len(d) == n \
                and all(v > 0 for v in d) \
                and _spike([float(v) for v in d]) is None:
            est.append(g)
    pool = est if est else games
    tot = [0.0] * n
    for g in pool:
        for k, v in enumerate(g.get("daily_visits") or []):
            tot[k] += float(v)
    first = sum(tot[:3]) / 3.0
    last = sum(tot[-3:]) / 3.0
    return last / first if first > 0 else 1.0


def _vetoed(a):
    """Low staying power on both signals and no overwhelming projection."""
    return a["fav"] < VETO_FAV and a["sess"] < VETO_SESS \
        and a["margin"] < VETO_MARGIN


def rank(snap):
    """Ranked game ids, at most 10, likeliest first."""
    games = snap.get("games") or []
    drift = _drift(games)
    if drift < DRIFT_EMPTY:
        return []
    viral = drift > DRIFT_VIRAL
    scored = []
    launches = []
    for g in games:
        if (g.get("visits") or 0) >= CAP:
            continue
        a = _features(g)
        if a is None or a.get("id") is None:
            continue
        if a["launch"]:
            launches.append(a)
            continue
        a["margin"] = _total(a) / TARGET
        # Rank by projected margin discounted by history length: a 4-day
        # ramp must not outrank a month-long steady grower.
        a["key"] = a["margin"] * (0.55 + 0.45 * min(a["nz"], 14) / 14.0)
        scored.append(a)
    scored.sort(key=lambda a: (-a["key"], str(a["id"])))
    cap = 10 if viral else SHORT
    picks = [a for a in scored if a["margin"] >= NEED and not _vetoed(a)][:cap]
    if viral:
        extra = [a for a in scored
                 if a not in picks and a["margin"] >= FILL and not _vetoed(a)]
        picks = picks + extra[:10 - len(picks)]
        launches.sort(key=lambda a: (-a["level"], str(a["id"])))
        for a in launches:
            if len(picks) >= 10:
                break
            if a["level"] >= LVL_LAUNCH and a["fav"] >= FAV_LAUNCH:
                picks.append(a)
    return [a["id"] for a in picks]


def _paths():
    """(input path, output path): argv overrides, else /input + /output."""
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    try:
        names = sorted(n for n in os.listdir("/input") if n.endswith(".in"))
    except OSError:
        names = []
    if not names:
        return None, None
    cid = names[0][:-3]
    return os.path.join("/input", names[0]), os.path.join("/output", cid + ".out")


def main():
    in_path, out_path = _paths()
    ranked = []
    if in_path is not None:
        try:
            with open(in_path, "r", encoding="utf-8") as fh:
                snap = json.load(fh)
        except (OSError, ValueError):
            snap = {"games": []}
        try:
            ranked = rank(snap)
        except Exception:
            ranked = []
    if out_path is not None:
        d = os.path.dirname(out_path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": ranked}) + "\n")


if __name__ == "__main__":
    main()
