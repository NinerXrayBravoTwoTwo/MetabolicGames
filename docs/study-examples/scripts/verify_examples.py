#!/usr/bin/env python3
"""
Independent recomputation of the numbers in the two example reports.

  python3 verify_examples.py --jill-export /path/to/meter-export.csv

This script does not import generate_examples.py. It parses the raw inputs
again, applies the screening rules written independently, recomputes the
descriptive statistics from their definitions, and recomputes the regressions
with ordinary least squares in numpy. It then reads the generated Markdown
reports and checks that the reported numbers agree.

Exit status 0 if every check passes, 1 otherwise.
"""
import argparse
import csv
import io
import math
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(HERE)
DIV = 18.016
FAILS = []
CHECKS = [0]


def check(name, got, want, tol=5e-3):
    CHECKS[0] += 1
    if isinstance(want, str) or isinstance(got, str):
        ok = str(got) == str(want)
    else:
        ok = abs(got - want) <= tol
    if not ok:
        FAILS.append("%s: recomputed %r, report %r" % (name, got, want))


def read_km(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        recs = list(csv.reader(io.StringIO(f.read()), delimiter=";"))
    hi = [i for i, r in enumerate(recs) if r and r[0] == "reading_timestamp"][0]
    hdr = recs[hi]
    out = []
    for r in recs[hi + 1:]:
        if not r:
            continue
        d = dict(zip(hdr, r))
        ts = d["reading_timestamp"]
        out.append({
            "id": d["reading_id"], "ts": ts,
            "t": datetime.fromisoformat(ts).timestamp(),
            "local": datetime.fromisoformat(ts[:19]),
            "day": ts[:10], "type": d["reading_type"],
            "value": float(d["reading_value"]), "unit": d["reading_unit"],
            "source": d["source"],
        })
    return out


def mmol(r):
    if r["type"] == "glucose" and r["unit"] == "mgdl":
        return r["value"] / DIV
    return r["value"]


def independent_screen(rows, listed, timezone_rule=False):
    removed = {}
    for r in rows:
        if r["type"] == "glucose":
            mg = r["value"] if r["unit"] == "mgdl" else r["value"] * DIV
            if r["value"] == 0:
                removed[r["id"]] = "V1"
            elif mg >= 1000:
                removed[r["id"]] = "V2"
        if r["type"] == "ketone" and r["value"] == 0:
            removed[r["id"]] = "V3"
        if r["id"] in listed and r["id"] not in removed:
            removed[r["id"]] = "L1"
    # same-time repeats
    for typ in ("glucose", "ketone"):
        lst = sorted([r for r in rows if r["type"] == typ and r["id"] not in removed], key=lambda r: (r["t"], r["id"]))
        groups, cur = [], []
        for r in lst:
            if cur and r["t"] - cur[-1]["t"] <= 60 and r["value"] == cur[-1]["value"]:
                cur.append(r)
            else:
                if len(cur) > 1:
                    groups.append(cur)
                cur = [r]
        if len(cur) > 1:
            groups.append(cur)
        for g in groups:
            dev = [x for x in g if x["source"] == "device"]
            keep = dev[0] if dev else g[0]
            for x in g:
                if x["id"] != keep["id"]:
                    removed[x["id"]] = "D2" if (x["source"] != "device" and dev) else "D3"
    # shifted copies
    alive = [r for r in rows if r["id"] not in removed]
    cands = []
    for a in alive:
        for b in alive:
            if a["type"] == b["type"] and a["value"] == b["value"] and a["id"] != b["id"]:
                dl = (b["local"] - a["local"]).total_seconds()
                for h in (1, 2, 3, 4, 5):
                    if dl > 0 and abs(dl - 3600 * h) <= 1:
                        cands.append((a, b, h))
    drop = set()
    flagged = []
    for a, b, h in cands:
        other = "glucose" if a["type"] == "ketone" else "ketone"
        pa = [p for p in alive if p["type"] == other and abs(p["t"] - a["t"]) <= 600]
        pb = [p for p in alive if p["type"] == other and abs(p["t"] - b["t"]) <= 600]
        ok = any(p["value"] == q["value"] and abs((q["local"] - p["local"]).total_seconds() - 3600 * h) <= 60 for p in pa for q in pb)
        if ok:
            # Real record: keep the earlier copy from 2022-07-09 through 2022-08-01,
            # inclusive, and the later copy elsewhere.
            earlier = "2022-07-09" <= a["day"] <= "2022-08-01"
            drop.add(a["id"] if timezone_rule and not earlier else b["id"])
        else:
            flagged.append((a["id"], b["id"]))
    for i in drop:
        removed[i] = "D1"
    kept = [r for r in rows if r["id"] not in removed]
    return kept, removed, flagged


def independent_pairs(kept):
    ks = [r for r in kept if r["type"] == "ketone"]
    gs = [r for r in kept if r["type"] == "glucose"]
    c = []
    for k in ks:
        for g in gs:
            d = abs(g["t"] - k["t"])
            if d <= 600:
                c.append((d, k["t"], g["t"], k["id"], g["id"], k, g))
    c.sort(key=lambda x: x[:5])
    uk, ug, pairs = set(), set(), []
    for d, kt, gt, ki, gi, k, g in c:
        if ki in uk or gi in ug:
            continue
        uk.add(ki)
        ug.add(gi)
        G, K = mmol(g), mmol(k)
        pairs.append({"k": k, "g": g, "G": G, "K": K, "gki": G / K, "M": -10 * math.log10((G / K) / 4), "day": k["day"], "t": k["t"]})
    return pairs


def ols(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    n = len(x)
    X = np.column_stack([np.ones(n), x])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = n - 2
    s2 = resid @ resid / dof
    xtx_inv = np.linalg.inv(X.T @ X)
    se = math.sqrt(s2 * xtx_inv[1, 1])
    t = beta[1] / se
    # two-sided p from Student t via regularized incomplete beta
    p = student_two_sided(t, dof)
    r = np.corrcoef(x, y)[0, 1]
    return {"n": n, "slope": beta[1], "intercept": beta[0], "r": r, "p": p, "s": math.sqrt(s2), "sse": se}


def student_two_sided(t, dof):
    # P(|T| > t) = I_{dof/(dof+t^2)}(dof/2, 1/2)
    x = dof / (dof + t * t)
    return betainc(dof / 2.0, 0.5, x)


def betainc(a, b, x):
    # continued fraction (Lentz) for regularized incomplete beta
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(math.log(x) * a + math.log(1 - x) * b - lbeta) / a
    if x > (a + 1) / (a + b + 2):
        return 1 - betainc(b, a, 1 - x)
    f, c, d = 1.0, 1.0, 0.0
    for i in range(0, 300):
        m = i // 2
        if i == 0:
            num = 1.0
        elif i % 2 == 0:
            num = (m * (b - m) * x) / ((a + 2 * m - 1) * (a + 2 * m))
        else:
            num = -((a + m) * (a + b + m) * x) / ((a + 2 * m) * (a + 2 * m + 1))
        d = 1.0 + num * d
        d = 1e-300 if abs(d) < 1e-300 else d
        d = 1.0 / d
        c = 1.0 + num / c
        c = 1e-300 if abs(c) < 1e-300 else c
        f *= c * d
        if abs(1 - c * d) < 1e-14:
            break
    return front * (f - 1)


def gm(v):
    v = list(v)
    return math.exp(sum(math.log(x) for x in v) / len(v))


def numbers_in(report, pattern):
    m = re.search(pattern, report)
    if not m:
        FAILS.append("pattern not found: " + pattern)
        return None
    return m


def num(s):
    return float(s.replace(",", "").replace("**", ""))


def listed_ids(path):
    out = set()
    for line in open(path):
        if line.startswith("#") or line.startswith("reading_id") or not line.strip():
            continue
        out.add(line.split(",")[0])
    return out


def table_after(report, heading):
    i = report.find(heading)
    if i < 0:
        FAILS.append("heading not found: " + heading)
        return []
    lines = report[i:].splitlines()[1:]
    rows = []
    started = False
    for l in lines:
        if l.startswith("|"):
            started = True
            rows.append([c.strip() for c in l.strip().strip("|").split("|")])
        elif started:
            break
    return rows


def find_row(rows, label_part):
    for r in rows:
        if r and label_part in r[0]:
            return r
    FAILS.append("row not found: " + label_part)
    return None


def verify_report(name, report, rows_in, kept, removed, flagged, pairs, lib_checks, est, anchors, year_pairs, ref_points):
    cov = table_after(report, "## 1. Data coverage")
    r = find_row(cov, "Records in")
    if r:
        check(name + " records", len(rows_in), num(r[1]), 0)
    r = find_row(cov, "Ketone readings kept")
    if r:
        check(name + " ketones kept", sum(1 for x in kept if x["type"] == "ketone"), num(r[1]), 0)
    r = find_row(cov, "Glucose readings kept")
    if r:
        check(name + " glucose kept", sum(1 for x in kept if x["type"] == "glucose"), num(r[1]), 0)
    scr = table_after(report, "| Rule | Readings removed |")
    from collections import Counter
    cnt = Counter(removed.values())
    for label, code in [("glucose equal to 0", "V1"), ("1,000 mg/dL", "V2"), ("ketone exactly 0", "V3"),
                        ("listed by reading_id", "L1"), ("same-time repeat", "D3"), ("manual entry", "D2"), ("shifted copy", "D1")]:
        r = find_row(scr, label)
        if r:
            check(name + " removed " + code, cnt.get(code, 0), num(r[-1]), 0)
    r = find_row(scr, "Total removed")
    if r:
        check(name + " total removed", len(removed), num(r[-1]), 0)
    ks = [mmol(x) for x in kept if x["type"] == "ketone"]
    st = table_after(report, "## 3. Ketone statistics")
    r = find_row(st, "Geometric mean")
    if r:
        check(name + " ketone GM", gm(ks), num(r[1]))
    r = find_row(st, "Arithmetic mean")
    if r:
        check(name + " ketone mean", float(np.mean(ks)), num(r[1]))
    r = find_row(st, "Sample SD")
    if r:
        check(name + " ketone SD", float(np.std(ks, ddof=1)), num(r[1]))
    m = re.search(r"Trend of ketone against time[^\n]*slope (-?[\d.]+) per day \(95% CI (-?[\d.]+) to (-?[\d.]+)\), p = ([\d.e-]+)", report)
    if not m:
        FAILS.append(name + " ketone trend line not found")
    else:
        o = lib_checks["ktrend"]
        check(name + " ketone trend slope", o["slope"], num(m.group(1)), 1e-5)
        observed_p = num(m.group(4))
        expected_p = o["p"]
        if expected_p < 1e-4:
            expected_p = float("%.2e" % expected_p)
            tolerance = max(abs(expected_p) * 0.01, 1e-300)
        else:
            expected_p = round(expected_p, 4)
            tolerance = 1e-9
        check(name + " ketone trend p", expected_p, observed_p, tolerance)
    mp = table_after(report, "| Quantity | Value |")
    r = find_row(mp, "Pairs (n)")
    if r:
        check(name + " pairs", len(pairs), num(r[1]), 0)
    r = find_row(mp, "Geometric mean GKI")
    if r:
        check(name + " GM GKI", gm(p["gki"] for p in pairs), num(r[1]))
    r = find_row(mp, "Mean of per-pair M")
    if r:
        check(name + " mean M", float(np.mean([p["M"] for p in pairs])), num(r[1]))
    # identity
    g1 = gm(p["G"] for p in pairs) / gm(p["K"] for p in pairs)
    check(name + " GM identity", g1, gm(p["gki"] for p in pairs), 1e-9)
    # reference fits
    rf = table_after(report, "| Reference fit |")
    for label, key in [("Log-log", "log"), ("Linear", "lin")]:
        r = find_row(rf, label)
        if r:
            f = lib_checks[key]
            check(name + " ref n " + key, f["n"], num(r[1]), 0)
            check(name + " ref slope " + key, f["slope"], num(r[2]))
            check(name + " ref intercept " + key, f["intercept"], num(r[3]))
    # estimation accuracy
    et = table_after(report, "| Estimator |")
    for key, label in [("a_log", "(a) Pooled log-log"), ("a_lin", "(a) Pooled linear"), ("b_log", "(b) Anchored log-log"),
                       ("b_lin", "(b) Anchored linear"), ("d", "(d)"), ("c", "(c)")]:
        r = find_row(et, label)
        if not r:
            continue
        s = est[key]
        check(name + " est n " + key, s["n"], num(r[1]), 0)
        check(name + " est bias " + key, s["bias"], num(r[2]))
        check(name + " est mae " + key, s["mae"], num(r[3]))
        check(name + " est rmse " + key, s["rmse"], num(r[4]))
        if not math.isnan(s["coverage"]):
            check(name + " est coverage " + key, 100 * s["coverage"], num(r[7].replace("%", "")), 0.06)
            check(name + " est width " + key, s["width"], num(r[8]))


def tdist_quantile_approx_unused():
    pass


def prediction_interval_log(fitpts, x, level=0.95):
    """Independent log-log prediction interval: OLS on ln, back-transformed."""
    lx = np.log([p[0] for p in fitpts])
    ly = np.log([p[1] for p in fitpts])
    f = ols(lx, ly)
    n = f["n"]
    # t critical via bisection on the two-sided p
    lo, hi = 0.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if student_two_sided(mid, n - 2) > 1 - level:
            lo = mid
        else:
            hi = mid
    tcrit = (lo + hi) / 2
    mx = lx.mean()
    sxx = ((lx - mx) ** 2).sum()
    yh = f["intercept"] + f["slope"] * math.log(x)
    half = tcrit * f["s"] * math.sqrt(1 + 1 / n + (math.log(x) - mx) ** 2 / sxx)
    return math.exp(yh), math.exp(yh - half), math.exp(yh + half)


def prediction_interval_lin(fitpts, x, level=0.95):
    xs = np.array([p[0] for p in fitpts])
    ys = np.array([p[1] for p in fitpts])
    f = ols(xs, ys)
    n = f["n"]
    lo, hi = 0.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if student_two_sided(mid, n - 2) > 1 - level:
            lo = mid
        else:
            hi = mid
    tcrit = (lo + hi) / 2
    mx = xs.mean()
    sxx = ((xs - mx) ** 2).sum()
    yh = f["intercept"] + f["slope"] * x
    half = tcrit * f["s"] * math.sqrt(1 + 1 / n + (x - mx) ** 2 / sxx)
    return yh, yh - half, yh + half


def independent_estimates(year_pairs, anchors, ref_points):
    fl = ols([p[0] for p in ref_points], [p[1] for p in ref_points])
    fg = ols([math.log(p[0]) for p in ref_points], [math.log(p[1]) for p in ref_points])
    def plog(K):
        return prediction_interval_log(ref_points, K)
    def plin(K):
        return prediction_interval_lin(ref_points, K)
    off_log = sum(math.log(a["G"]) - math.log(plog(a["K"])[0]) for a in anchors) / len(anchors)
    off_lin = sum(a["G"] - plin(a["K"])[0] for a in anchors) / len(anchors)
    a0, a1 = sorted(anchors, key=lambda a: a["t"])
    span = a1["t"] - a0["t"]
    gmd = gm(a["G"] for a in anchors)
    rows = []
    for p in year_pairs:
        e = {"G": p["G"]}
        f, lo, hi = plog(p["K"])
        e["a_log"] = (f, lo, hi)
        fct = math.exp(off_log)
        e["b_log"] = (f * fct, lo * fct, hi * fct)
        f, lo, hi = plin(p["K"])
        e["a_lin"] = (f, lo, hi)
        e["b_lin"] = (f + off_lin, lo + off_lin, hi + off_lin)
        fr = (p["t"] - a0["t"]) / span
        e["c"] = a0["G"] + fr * (a1["G"] - a0["G"])
        e["d"] = gmd
        rows.append(e)
    out = {}
    for key in ("a_log", "a_lin", "b_log", "b_lin", "c", "d"):
        errs, cov, ni, widths = [], 0, 0, []
        for e in rows:
            v = e[key]
            est = v[0] if isinstance(v, tuple) else v
            errs.append(est - e["G"])
            if isinstance(v, tuple):
                ni += 1
                cov += v[1] <= e["G"] <= v[2]
                widths.append(v[2] - v[1])
        n = len(errs)
        out[key] = {"n": n, "bias": sum(errs) / n, "mae": sum(abs(x) for x in errs) / n,
                    "rmse": math.sqrt(sum(x * x for x in errs) / n), "coverage": cov / ni if ni else float("nan"), "width": sum(widths) / ni if ni else float("nan")}
    fits = {"lin": fl, "log": dict(fg, n=fg["n"])}
    return out, fits, off_log


def independent_morning(kept, pairs, end="10:00"):
    out = []
    days = sorted(set(r["day"] for r in kept))
    for d in days:
        g = [r for r in kept if r["day"] == d and r["type"] == "glucose" and r["ts"][11:16] < end]
        if not g:
            continue
        first = min(g, key=lambda r: (r["local"], r["id"]))
        out.extend(p for p in pairs if p["g"]["id"] == first["id"])
    return sorted(out, key=lambda p: (p["g"]["t"], p["g"]["id"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jill-export", required=True)
    ap.add_argument("--exclusions", default=os.path.join(OUT, "..", "..", "data", "exclusions.txt"))
    ap.add_argument("--morning-end", default="10:00")
    args = ap.parse_args()
    listed = listed_ids(args.exclusions)

    # ---- real record: one study year, both end dates included
    allrows = read_km(args.jill_export)
    start, end = "2021-10-25", "2022-10-25"
    win = [r for r in allrows if start <= r["day"] <= end]
    kept, removed, flagged = independent_screen(win, listed, timezone_rule=True)
    pairs = independent_pairs(kept)
    origin = datetime(2021, 10, 25).timestamp()
    ks = [r for r in kept if r["type"] == "ketone"]
    ktrend = ols([(k["t"] - origin) / 86400 for k in ks], [mmol(k) for k in ks])
    ref = []
    for lo, hi in [("2021-01-01", "2021-10-24"), ("2022-10-26", "2024-12-31")]:
        outside = [r for r in allrows if lo <= r["day"] <= hi]
        ok, _, _ = independent_screen(outside, listed, timezone_rule=True)
        ref.extend((p["K"], p["G"]) for p in independent_pairs(ok))
    morning = independent_morning(kept, pairs, args.morning_end)
    anchors = [morning[0], morning[-1]]
    anchor_ids = {a["g"]["id"] for a in anchors}
    yp = [p for p in pairs if p["g"]["id"] not in anchor_ids]
    est, fits, off = independent_estimates(yp, anchors, ref)
    full = [r for r in allrows if "2021-01-01" <= r["day"] <= "2024-12-31"]
    full_kept, _, _ = independent_screen(full, listed, timezone_rule=True)
    full_pairs = independent_pairs(full_kept)
    rep = open(os.path.join(OUT, "real-meter-report.md")).read()
    verify_report("real", rep, win, kept, removed, flagged, pairs, dict(ktrend=ktrend, **fits), est, anchors, yp, ref)
    # The displayed shifted-copy examples must be readings that the new rule removes.
    day0 = datetime.fromisoformat(start)
    def rel(r):
        return "day %d %s" % ((datetime.fromisoformat(r["day"]) - day0).days, r["ts"][11:23])
    d1 = {(rel(r), r["type"]) for r in win if removed.get(r["id"]) == "D1"}
    kept_keys = {(rel(r), r["type"]) for r in kept}
    ex_rows = table_after(rep, "Example of removed shifted copies:")[2:]
    expected = sorted([r for r in win if removed.get(r["id"]) == "D1"], key=lambda r: (r["t"], r["type"]))[:4]
    check("real shifted-copy examples", "; ".join(rel(r) + " " + r["type"] for r in expected),
          "; ".join(e[1] + " " + e[2] for e in ex_rows))
    for e in ex_rows:
        CHECKS[0] += 1
        m = re.search(r"at (day \d+ \d{2}:\d{2}:\d{2}\.\d{3}), recorded clock (\d+) h (earlier|later)", e[4])
        if not m:
            FAILS.append("real shifted-copy reason not understood: " + str(e))
            continue
        direction = m.group(3)
        removed_t = tuple(int(v) for v in re.findall(r"\d+", e[1]))
        kept_t = tuple(int(v) for v in re.findall(r"\d+", m.group(1)))
        actual = "later" if removed_t > kept_t else "earlier"
        if (e[1], e[2]) not in d1 or (m.group(1), e[2]) not in kept_keys or direction != actual:
            FAILS.append("real shifted-copy example mismatch: " + str(e))

    # Anchors and morning-only validation
    at = table_after(rep, "| Anchor | Ketone time")
    for label, a in zip(("Start", "End"), anchors):
        row = find_row(at, label)
        if row:
            check("real anchor " + label, rel(a["k"]) + " / " + rel(a["g"]) + " / %g / %.1f" % (a["g"]["value"] if a["g"]["unit"] == "mgdl" else a["G"], a["K"]),
                  row[1] + " / " + row[2] + " / " + row[4] + " / " + row[6])
    mh = morning[1:-1]
    mest, _, _ = independent_estimates(mh, anchors, ref)
    morning_rows = table_after(rep, "Because the study data were always taken fasting in the morning")
    for key, label in [("a_log", "(a) Pooled log-log"), ("a_lin", "(a) Pooled linear"), ("b_log", "(b) Anchored log-log"),
                       ("b_lin", "(b) Anchored linear"), ("d", "(d)"), ("c", "(c)")]:
        row = find_row(morning_rows, label)
        if row:
            v = mest[key]
            check("real morning n " + key, v["n"], num(row[1]), 0)
            check("real morning bias " + key, v["bias"], num(row[2]))
            check("real morning mae " + key, v["mae"], num(row[3]))
            check("real morning rmse " + key, v["rmse"], num(row[4]))
            if not math.isnan(v["coverage"]):
                check("real morning coverage " + key, 100 * v["coverage"], num(row[7].replace("%", "")), 0.06)
                check("real morning width " + key, v["width"], num(row[8]))

    # Both ends of each shifted-copy decision are checked against the retained data.
    kept_days = set(r["day"] for r in kept)
    check("real study days with readings", len(kept_days),
          num(find_row(table_after(rep, "## 1. Data coverage"), "Days with at least one kept reading")[1].split(" of ")[0]), 0)
    # Weekly bins and quarter bins. x is the absolute study day from day 0 00:00, recorded clock.
    origin_local = datetime.fromisoformat(start)
    def sx(r):
        return (r["local"] - origin_local).total_seconds() / 86400.0
    span = (datetime.fromisoformat(end) - origin_local).days + 1
    weeks = {}
    for k in ks:
        w = int(sx(k) // 7) + 1
        weeks.setdefault(w, []).append(k)
    week_rows = table_after(rep, "| Week | n |")[1:]
    check("real week count", len(weeks), len(week_rows), 0)
    for w, row in zip(sorted(weeks), week_rows):
        check("real week label %d" % w, "week %02d" % w, row[0])
        vals = [mmol(k) for k in weeks[w]]
        check("real week n %d" % w, len(vals), num(row[1]), 0)
        check("real week GM %d" % w, gm(vals), num(row[2]))

    def library_mergecheck(groups):
        """Split-and-merge check through LinearRegression.Pvalues (libstats mergecheck)."""
        import csv as _csv
        import subprocess
        import tempfile
        libdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libstats")
        env = dict(os.environ)
        env["PATH"] = os.path.expanduser("~/.dotnet") + os.pathsep + env.get("PATH", "")
        env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
        subprocess.run(["dotnet", "build", "-c", "Release", "--nologo", "-v", "q"], cwd=libdir, check=True,
                       env=env, stdout=subprocess.DEVNULL)
        dll = os.path.join(libdir, "bin", "Release", "net10.0", "LibStats.dll")
        def fmt(pts):
            return " ".join("%r:%r" % (float(x), float(y)) for x, y in pts)
        with tempfile.TemporaryDirectory() as td:
            req = os.path.join(td, "req.csv")
            res = os.path.join(td, "res.csv")
            with open(req, "w", newline="") as f:
                w = _csv.DictWriter(f, fieldnames=["id", "op", "curve", "level", "points", "grid", "parts"])
                w.writeheader()
                w.writerow({"id": "merge", "op": "mergecheck", "curve": "linear", "level": "0.95",
                            "points": "", "grid": "", "parts": "|".join(fmt(g) for g in groups)})
            subprocess.run(["dotnet", dll, req, res], check=True, env=env)
            with open(res, newline="") as f:
                row = next(_csv.DictReader(f))
        return float(row["slope"]), float(row["intercept"]), float(row["merge_max_abs_diff"])

    week_groups = [[(sx(k), mmol(k)) for k in weeks[w]] for w in sorted(weeks)]
    slope, intercept, mdiff = library_mergecheck(week_groups)
    direct = ols([sx(k) for k in ks], [mmol(k) for k in ks])
    check("real weekly merge slope", direct["slope"], slope, 1e-9)
    check("real weekly merge intercept", direct["intercept"], intercept, 1e-9)
    CHECKS[0] += 1
    if not (mdiff < 1e-12):
        FAILS.append("real weekly library merge differs from direct fit: %r" % mdiff)

    q = span / 4.0
    edges = [0.0, q, 2 * q, 3 * q, float(span)]
    def qnum(x):
        for i in range(4):
            if edges[i] <= x < edges[i + 1] or (i == 3 and abs(x - edges[4]) < 1e-9):
                return i + 1
        raise ValueError(x)
    quarters = {i: [] for i in range(1, 5)}
    for k in ks:
        quarters[qnum(sx(k))].append(k)
    qrows = table_after(rep, "| Quarter | Study-day interval | n |")[1:]
    check("real quarter count", 4, len(qrows), 0)
    for i, row in zip(range(1, 5), qrows):
        check("real quarter label %d" % i, str(i), row[0])
        vals = [mmol(k) for k in quarters[i]]
        check("real quarter n %d" % i, len(vals), num(row[2]), 0)
        check("real quarter GM %d" % i, gm(vals), num(row[3]))
    q_groups = [[(sx(k), mmol(k)) for k in quarters[i]] for i in range(1, 5)]
    slope, intercept, mdiff = library_mergecheck(q_groups)
    direct = ols([sx(k) for k in ks], [mmol(k) for k in ks])
    check("real quarter merge slope", direct["slope"], slope, 1e-9)
    check("real quarter merge intercept", direct["intercept"], intercept, 1e-9)
    CHECKS[0] += 1
    if not (mdiff < 1e-12):
        FAILS.append("real quarter library merge differs from direct fit: %r" % mdiff)

    # Descriptive morning and evening windows, inclusive, recorded clock.
    def hours(r):
        t = r["local"]
        return t.hour + t.minute / 60.0 + t.second / 3600.0
    tod_rows = table_after(rep, "| Analyte | Window |")[1:]
    for typ in ("ketone", "glucose"):
        rs = [r for r in kept if r["type"] == typ]
        for name, lo, hi, label in (("morning", 6, 9, "morning"), ("evening", 18, 21, "evening")):
            sel = [r for r in rs if lo <= hours(r) <= hi]
            row = next(rw for rw in tod_rows if rw[0].startswith(typ) and rw[1].startswith(label))
            vals = [mmol(r) for r in sel]
            check("real tod n %s %s" % (typ, name), len(vals), num(row[2]), 0)
            check("real tod mean %s %s" % (typ, name), float(np.mean(vals)), num(row[3]))
            check("real tod GM %s %s" % (typ, name), gm(vals), num(row[4]))
            check("real tod SD %s %s" % (typ, name), float(np.std(vals, ddof=1)), num(row[5]))

    # de-identification checks
    CHECKS[0] += 1
    if re.search(r"\b\d{4}-\d{2}-\d{2}", rep) or re.search(r"\b[0-9a-f]{32}\b", rep) or re.search(r"Jillian|England|Pacific|Eastern|Carolina|Phoenix|provisional", rep) or re.search(r"\b20[12][0-9]\b", rep) or re.search(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b", rep):
        FAILS.append("real report contains a calendar date, a reading_id or a name")

    # ---- synthetic
    srows = read_km(os.path.join(OUT, "synthetic-participant-input.csv"))
    s_kept, s_removed, s_flagged = independent_screen(srows, set())
    s_pairs = independent_pairs(s_kept)
    so = datetime(2023, 1, 1).timestamp()
    sks = [r for r in s_kept if r["type"] == "ketone"]
    s_ktrend = ols([(k["t"] - so) / 86400 for k in sks], [mmol(k) for k in sks])
    smorning = independent_morning(s_kept, s_pairs, args.morning_end)
    s_anchor = [smorning[0], smorning[-1]]
    s_ref = [(p["K"], p["G"]) for p in full_pairs]
    s_est, s_fits, s_off = independent_estimates(s_pairs, s_anchor, s_ref)
    srep = open(os.path.join(OUT, "synthetic-participant-report.md")).read()
    verify_report("synthetic", srep, srows, s_kept, s_removed, s_flagged, s_pairs, dict(ktrend=s_ktrend, **s_fits), s_est, s_anchor, s_pairs, s_ref)
    CHECKS[0] += 1
    for sec in re.split(r"\n(?=## )", srep):
        if "SYNTHETIC EXAMPLE DATA" not in sec:
            FAILS.append("synthetic report section without label: " + sec.splitlines()[0][:60])

    # M anchors
    for gki, want in [(4, 0.0), (2, 10 * math.log10(2)), (8, -10 * math.log10(2)), (0.4, 10.0)]:
        check("M anchor %s" % gki, -10 * math.log10(gki / 4), want, 1e-12)

    print("checks:", CHECKS[0], "failures:", len(FAILS))
    for f in FAILS:
        print("FAIL", f)
    print("real removed by rule:", {k: list(removed.values()).count(k) for k in sorted(set(removed.values()))})
    print("synthetic removed by rule:", {k: list(s_removed.values()).count(k) for k in sorted(set(s_removed.values()))})
    print("real anchor offset (log):", round(off, 4), "synthetic:", round(s_off, 4))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
