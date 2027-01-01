#!/usr/bin/env python3
"""
Generate the two example ketone reports that accompany docs/STUDY-SPEC.md.

  python3 generate_examples.py --jill-export /path/to/meter-export.csv

Outputs (written next to this script's parent folder, docs/study-examples/):
  synthetic-participant-report.md, synthetic-participant-input.csv,
  author-meter-report.md, and PNG charts.

All regression statistics (fits, slope tests, prediction and mean-response
intervals, standard deviations, merged regressions) are computed by
LinearRegression.Pvalues 2.4.1 through the small C# helper in libstats/.
Descriptive summaries that the library does not provide (geometric means,
medians, quantiles) are computed here from their definitions.

Only the Python standard library and Pillow (for PNG charts) are needed,
plus the .NET 10 SDK to build libstats.
"""
import argparse
import re
import csv
import io
import math
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, date, time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(HERE)
LIBSTATS = os.path.join(HERE, "libstats")

GLUCOSE_DIVISOR = 18.016          # mg/dL -> mmol/L (glucose molar mass 180.16 g/mol)
M_ANCHOR = 4.0                   # GKI anchor of Jill's metric M (a convention)
PAIR_WINDOW_S = 600              # 10 minutes
LEVEL = 0.95
SHIFTS_H = (1, 2, 3, 4, 5)        # whole-hour shifts checked for shifted copies
SHIFT_TOL_S = 1.0
NEAR_REPEAT_S = 60               # same-time repeats within this many seconds
SEED = 20270101                  # seed for the synthetic participant

# Real-data example: the participant's study year, including both end dates.
WINDOW_START = date(2021, 10, 25)
WINDOW_END = date(2022, 10, 25)
FULL_START = date(2021, 1, 1)
FULL_END = date(2024, 12, 31)
# The morning reading of a day is its first retained glucose reading before this local time.
MORNING_END = time(10, 0)
WEEK_DAYS = 7.0
# Span of the study interval: from the start of study day 0 to the end of the last study day.
STUDY_SPAN_DAYS = (WINDOW_END - WINDOW_START).days + 1


# ---------------------------------------------------------------- parsing
def parse_export(path):
    """Parse a Keto-Mojo CSV export v1.0 as quoted ';'-delimited records."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    recs = list(csv.reader(io.StringIO(text), delimiter=";", quotechar='"'))
    meta = [r[0] for r in recs if r and r[0].startswith("#")]
    hi = next(i for i, r in enumerate(recs) if r and r[0] == "reading_timestamp")
    hdr = recs[hi]
    rows = []
    for r in recs[hi + 1:]:
        if not r or all(c == "" for c in r):
            continue
        d = dict(zip(hdr, r))
        rows.append(make_reading(d))
    return meta, hdr, rows


def make_reading(d):
    ts = d["reading_timestamp"]
    t = datetime.fromisoformat(ts)
    val = float(d["reading_value"])
    unit = d["reading_unit"]
    typ = d["reading_type"]
    if typ == "glucose":
        if unit == "mgdl":
            mmol = val / GLUCOSE_DIVISOR
        elif unit == "mmoll":
            mmol = val
        else:
            mmol = float("nan")
    else:
        mmol = val if unit == "mmoll" else float("nan")
    return {
        "id": d["reading_id"],
        "ts": ts,
        "t": t,                                   # aware datetime (absolute instant)
        "local": datetime.fromisoformat(ts[:19]),  # clock time as recorded
        "day": ts[:10],
        "type": typ,
        "value": val,
        "unit": unit,
        "mmol": mmol,
        "source": d.get("source", ""),
    }


# ---------------------------------------------------------------- screening
# Real-data example: the later copy is consistent with the participant's usual
# time zone. From 2022-07-09 through 2022-08-01, inclusive, the earlier copy is
# consistent with where the participant was.
def real_shifted_choice(a, b):
    # The earlier copy (a) determines the date range to which the pair belongs.
    return "earlier" if "2022-07-09" <= a["day"] <= "2022-08-01" else "later"


def screen(rows, listed_exclusions, keep_shifted="earlier"):
    """Apply validity rules, listed exclusions and duplicate rules.

    Returns (kept_rows, removals, flags). removals is a list of dicts with
    reading, rule and reason. flags are readings kept but listed for review.
    """
    removals = []
    flags = []
    alive = {}
    for r in rows:
        alive[r["id"]] = r

    def remove(r, rule, reason):
        if r["id"] in alive:
            del alive[r["id"]]
            removals.append({"r": r, "rule": rule, "reason": reason})

    # 1. validity rules
    for r in rows:
        if r["type"] == "glucose":
            mgdl = r["value"] if r["unit"] == "mgdl" else r["value"] * GLUCOSE_DIVISOR
            if r["value"] == 0:
                remove(r, "V1 glucose = 0", "glucose 0 is never valid")
            elif mgdl >= 1000:
                remove(r, "V2 glucose >= 1000 mg/dL", "glucose at or above 1,000 mg/dL")
        elif r["type"] == "ketone" and r["value"] == 0:
            remove(r, "V3 ketone = 0", "ketone exactly 0 is excluded")
        if r["value"] < 0:
            remove(r, "V4 negative value", "negative value")

    # 2. listed individual exclusions
    for r in rows:
        if r["id"] in listed_exclusions:
            remove(r, "L1 listed exclusion", listed_exclusions[r["id"]])

    # 3. same-time repeats: same type and value within NEAR_REPEAT_S seconds
    by_type = defaultdict(list)
    for r in sorted(alive.values(), key=lambda r: (r["t"], r["id"])):
        by_type[r["type"]].append(r)
    for typ, lst in by_type.items():
        cluster = []
        def flush(cl):
            if len(cl) < 2:
                return
            devices = [c for c in cl if c["source"] == "device"]
            keep = devices[0] if devices else cl[0]
            for c in cl:
                if c["id"] == keep["id"]:
                    continue
                if c["source"] != "device" and devices:
                    remove(c, "D2 manual copy of a device reading",
                           "user-entered copy of device reading %s (%s s apart)" % (keep["id"], round(abs((c["t"] - keep["t"]).total_seconds()), 3)))
                    removals[-1]["ref"] = keep
                    removals[-1]["gap"] = abs((c["t"] - keep["t"]).total_seconds())
                else:
                    remove(c, "D3 same-time repeat",
                           "same type and value as %s, %s s apart" % (keep["id"], round(abs((c["t"] - keep["t"]).total_seconds()), 3)))
                    removals[-1]["ref"] = keep
                    removals[-1]["gap"] = abs((c["t"] - keep["t"]).total_seconds())
        for r in lst:
            if cluster and (r["t"] - cluster[-1]["t"]).total_seconds() <= NEAR_REPEAT_S and r["value"] == cluster[-1]["value"]:
                cluster.append(r)
            else:
                flush(cluster)
                cluster = [r]
        flush(cluster)

    # 4. shifted copies: same type and value, recorded clock times exactly N hours apart
    by_tv = defaultdict(list)
    for r in alive.values():
        by_tv[(r["type"], r["value"])].append(r)
    cand = []   # (earlier, later, h)
    for key, lst in by_tv.items():
        lst.sort(key=lambda r: (r["local"], r["id"]))
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                dl = (lst[j]["local"] - lst[i]["local"]).total_seconds()
                if dl > max(SHIFTS_H) * 3600 + SHIFT_TOL_S:
                    break
                for h in SHIFTS_H:
                    if abs(dl - h * 3600) <= SHIFT_TOL_S:
                        cand.append((lst[i], lst[j], h))

    def partners(r, pool):
        other = "glucose" if r["type"] == "ketone" else "ketone"
        return [p for p in pool if p["type"] == other and abs((p["t"] - r["t"]).total_seconds()) <= PAIR_WINDOW_S]

    pool = list(alive.values())
    corroborated = []
    for a, b, h in cand:
        pa, pb = partners(a, pool), partners(b, pool)
        ok = False
        for p in pa:
            for q in pb:
                dl = (q["local"] - p["local"]).total_seconds()
                if p["value"] == q["value"] and abs(dl - h * 3600) <= NEAR_REPEAT_S:
                    ok = True
        if ok:
            corroborated.append((a, b, h))
        else:
            flags.append({"a": a, "b": b, "h": h,
                          "reason": "same %s value %s h apart, but the paired %s reading does not match; kept, review"
                          % (a["type"], h, "glucose" if a["type"] == "ketone" else "ketone")})
    # resolve copies by the copy consistent with the participant's time zone
    for a, b, h in sorted(corroborated, key=lambda c: (c[0]["local"], c[1]["local"])):
        choice = keep_shifted(a, b) if callable(keep_shifted) else keep_shifted
        if choice == "earlier":
            drop, kept = b, a
        else:
            drop, kept = a, b
        if drop["id"] in alive:
            remove(drop, "D1 shifted copy (+%d h)" % h,
                   "same %s value as %s at %s, recorded clock %d h %s" % (a["type"], kept["id"], kept["ts"], h, "later" if drop is b else "earlier"))
            if removals and removals[-1]["r"]["id"] == drop["id"]:
                removals[-1]["ref"] = kept
                removals[-1]["h"] = h

    # 5. same recorded time, same type, different value: keep both, flag
    by_tt = defaultdict(list)
    for r in alive.values():
        by_tt[(r["type"], r["ts"])].append(r)
    for key, lst in by_tt.items():
        if len(lst) > 1 and len(set(x["value"] for x in lst)) > 1:
            flags.append({"a": lst[0], "b": lst[1], "h": 0,
                          "reason": "two %s readings at the same recorded time with different values (%s); both kept, review"
                          % (key[0], ", ".join(str(x["value"]) for x in lst))})

    # a flag is only meaningful if both readings are still kept
    flags = [f for f in flags if f["a"]["id"] in alive and f["b"]["id"] in alive]
    flags.sort(key=lambda f: (f["a"]["t"], f["b"]["t"]))
    kept = sorted(alive.values(), key=lambda r: (r["t"], r["type"], r["id"]))
    return kept, removals, flags


# ---------------------------------------------------------------- pairing
def pair(rows, window_s=PAIR_WINDOW_S):
    """Each ketone takes the nearest unpaired glucose within the window.

    Candidates are ordered by distance, then ketone time, glucose time and ids.
    """
    ks = [r for r in rows if r["type"] == "ketone"]
    gs = [r for r in rows if r["type"] == "glucose"]
    cand = []
    gs_sorted = sorted(gs, key=lambda g: g["t"])
    for k in ks:
        for g in gs_sorted:
            dt = (g["t"] - k["t"]).total_seconds()
            if dt > window_s:
                if g["t"] > k["t"]:
                    break
                continue
            if abs(dt) <= window_s:
                cand.append((abs(dt), k["t"], g["t"], k["id"], g["id"], k, g))
    cand.sort(key=lambda c: (c[0], c[1], c[2], c[3], c[4]))
    uk, ug, pairs = set(), set(), []
    for c in cand:
        if c[3] in uk or c[4] in ug:
            continue
        uk.add(c[3])
        ug.add(c[4])
        k, g = c[5], c[6]
        G, K = g["mmol"], k["mmol"]
        gki = G / K
        pairs.append({
            "k": k, "g": g, "gap_s": (g["t"] - k["t"]).total_seconds(),
            "G": G, "K": K, "gki": gki, "M": m_of(gki),
            "t": k["t"], "day": k["day"],
        })
    pairs.sort(key=lambda p: (p["t"], p["k"]["id"]))
    unpaired_k = [k for k in ks if k["id"] not in uk]
    unpaired_g = [g for g in gs if g["id"] not in ug]
    return pairs, unpaired_k, unpaired_g


def m_of(gki, anchor=M_ANCHOR):
    return -10.0 * math.log10(gki / anchor)


def gki_of_m(m, anchor=M_ANCHOR):
    return anchor * 10 ** (-m / 10.0)


# ---------------------------------------------------------------- library bridge
class Lib:
    def __init__(self):
        self.requests = []
        self.results = {}
        self.dll = None

    def build(self):
        env = dict(os.environ)
        env["PATH"] = os.path.expanduser("~/.dotnet") + os.pathsep + env.get("PATH", "")
        env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
        subprocess.run(["dotnet", "build", "-c", "Release", "--nologo", "-v", "q"], cwd=LIBSTATS, check=True,
                       env=env, stdout=subprocess.DEVNULL)
        self.dll = os.path.join(LIBSTATS, "bin", "Release", "net10.0", "LibStats.dll")
        self.env = env

    def add(self, id, op, points=None, curve="linear", grid=None, parts=None, level=LEVEL):
        def fmt(pts):
            return " ".join("%r:%r" % (float(x), float(y)) for x, y in pts)
        self.requests.append({
            "id": id, "op": op, "curve": curve, "level": repr(level),
            "points": fmt(points) if points else "",
            "grid": " ".join(repr(float(x)) for x in grid) if grid else "",
            "parts": "|".join(fmt(p) for p in parts) if parts else "",
        })

    def run(self):
        with tempfile.TemporaryDirectory() as td:
            req = os.path.join(td, "req.csv")
            res = os.path.join(td, "res.csv")
            with open(req, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["id", "op", "curve", "level", "points", "grid", "parts"])
                w.writeheader()
                for r in self.requests:
                    w.writerow(r)
            subprocess.run(["dotnet", self.dll, req, res], check=True, env=self.env)
            with open(res, newline="") as f:
                for row in csv.DictReader(f):
                    d = {k: (float(v) if v not in ("", None) else float("nan")) for k, v in row.items() if k not in ("id", "op")}
                    self.results.setdefault(row["id"], []).append(d)
        self.requests = []

    def one(self, id):
        return self.results[id][0]


# ---------------------------------------------------------------- descriptive helpers
def gmean(vals):
    vals = list(vals)
    if not vals:
        return float("nan")
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def quantile(vals, q):
    s = sorted(vals)
    if not s:
        return float("nan")
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def median(vals):
    return quantile(vals, 0.5)


def days_between(d0, d1):
    return (d1 - d0).days + 1


def fmt(v, n=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "undefined"
    return ("%." + str(n) + "f") % v


def fmt_p(p):
    if p is None or math.isnan(p):
        return "undefined"
    if p < 1e-4:
        return "%.2e" % p
    return "%.4f" % p


# ---------------------------------------------------------------- charts
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def chart(path, banner, title, xlabel, ylabel, series, xlim, ylim, hlines=(), vlines=(), bands=(),
           width=1100, height=560, xticks=None, xtick_labels=None, yticks=None):
    """series: list of dicts(kind='line'|'points', x, y, color, label, dy optional)."""
    img = Image.new("RGB", (width, height), "white")
    dr = ImageDraw.Draw(img)
    left, right, top, bottom = 90, width - 30, 95, height - 70
    dr.rectangle([0, 0, width, 34], fill=(255, 236, 179))
    dr.text((12, 8), banner, font=font(16, True), fill=(120, 60, 0))
    dr.text((left, 42), title, font=font(18, True), fill=(20, 20, 20))

    def X(x):
        return left + (x - xlim[0]) / (xlim[1] - xlim[0]) * (right - left)

    def Y(y):
        return bottom - (y - ylim[0]) / (ylim[1] - ylim[0]) * (bottom - top)

    if yticks is None:
        step = nice_step(ylim[1] - ylim[0])
        yticks = []
        v = math.ceil(ylim[0] / step) * step
        while v <= ylim[1] + 1e-9:
            yticks.append(v)
            v += step
    for v in yticks:
        y = Y(v)
        dr.line([left, y, right, y], fill=(225, 225, 225))
        lab = ("%g" % round(v, 6))
        dr.text((left - 10 - dr.textlength(lab, font=font(13)), y - 7), lab, font=font(13), fill=(60, 60, 60))
    if xticks is None:
        xticks = []
        step = nice_step(xlim[1] - xlim[0], 8)
        v = math.ceil(xlim[0] / step) * step
        while v <= xlim[1] + 1e-9:
            xticks.append(v)
            v += step
        xtick_labels = ["%g" % v for v in xticks]
    for v, lab in zip(xticks, xtick_labels):
        x = X(v)
        dr.line([x, bottom, x, bottom + 5], fill=(60, 60, 60))
        dr.text((x - dr.textlength(lab, font=font(13)) / 2, bottom + 8), lab, font=font(13), fill=(60, 60, 60))
    dr.line([left, top, left, bottom], fill=(60, 60, 60))
    dr.line([left, bottom, right, bottom], fill=(60, 60, 60))
    for (x0, x1, color) in bands:
        ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(ov).rectangle([X(x0), top, X(x1), bottom], fill=color)
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
        dr = ImageDraw.Draw(img)
    for (y, color, label) in hlines:
        dr.line([left, Y(y), right, Y(y)], fill=color, width=2)
        if label:
            dr.text((right - 8 - dr.textlength(label, font=font(12)), Y(y) - 16), label, font=font(12), fill=color)
    for (x, color, label) in vlines:
        dr.line([X(x), top, X(x), bottom], fill=color, width=2)
    lx = left + 10
    ly = 86
    for s in series:
        col = s["color"]
        if s["kind"] == "band":
            ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            pts = [(X(x), Y(y)) for x, y in zip(s["x"], s["hi"])] + [(X(x), Y(y)) for x, y in zip(reversed(s["x"]), reversed(s["lo"]))]
            od.polygon(pts, fill=col)
            img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
            dr = ImageDraw.Draw(img)
        elif s["kind"] == "line":
            pts = [(X(x), Y(y)) for x, y in zip(s["x"], s["y"]) if ylim[0] <= y <= ylim[1]]
            if len(pts) > 1:
                dr.line(pts, fill=col, width=s.get("width", 2))
        else:
            rr = s.get("r", 3)
            for x, y in zip(s["x"], s["y"]):
                if not (ylim[0] <= y <= ylim[1] and xlim[0] <= x <= xlim[1]):
                    continue
                if s.get("marker") == "x":
                    dr.line([X(x) - rr, Y(y) - rr, X(x) + rr, Y(y) + rr], fill=col, width=2)
                    dr.line([X(x) - rr, Y(y) + rr, X(x) + rr, Y(y) - rr], fill=col, width=2)
                elif s.get("marker") == "open":
                    dr.ellipse([X(x) - rr, Y(y) - rr, X(x) + rr, Y(y) + rr], outline=col, width=2)
                else:
                    dr.ellipse([X(x) - rr, Y(y) - rr, X(x) + rr, Y(y) + rr], fill=col)
        if s.get("label"):
            if s["kind"] == "points" and s.get("marker") == "x":
                dr.line([lx, ly - 3, lx + 6, ly + 3], fill=col, width=2)
                dr.line([lx, ly + 3, lx + 6, ly - 3], fill=col, width=2)
            elif s["kind"] == "points":
                dr.ellipse([lx, ly - 3, lx + 7, ly + 4], fill=col)
            else:
                dr.line([lx, ly, lx + 16, ly], fill=col, width=3)
            dr.text((lx + 20, ly - 7), s["label"], font=font(13), fill=(30, 30, 30))
            lx += 30 + dr.textlength(s["label"], font=font(13))
    dr.text(((left + right) / 2 - dr.textlength(xlabel, font=font(14)) / 2, height - 32), xlabel, font=font(14), fill=(20, 20, 20))
    # y label rotated
    yl = Image.new("RGBA", (bottom - top, 24), (255, 255, 255, 0))
    ImageDraw.Draw(yl).text((0, 2), ylabel, font=font(14), fill=(20, 20, 20))
    yl = yl.rotate(90, expand=True)
    img.paste(yl, (8, int(top)), yl)
    img.save(path)


def nice_step(span, target=6):
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def month_ticks(d0, d1):
    ticks, labels = [], []
    y, m = d0.year, d0.month
    while date(y, m, 1) <= d1:
        ticks.append((date(y, m, 1) - d0).days)
        labels.append("%04d-%02d" % (y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    # thin labels if many
    if len(ticks) > 14:
        labels = [l if i % 3 == 0 else "" for i, l in enumerate(labels)]
    return ticks, labels


# ---------------------------------------------------------------- synthetic participant
SYN_BANNER = "SYNTHETIC EXAMPLE DATA - generated, not a real person"


def us_dst_offset(local_naive):
    """UTC offset for US Pacific-like daylight saving: -07:00 from the second Sunday
    in March 02:00 to the first Sunday in November 02:00, else -08:00."""
    y = local_naive.year
    march = date(y, 3, 1)
    second_sun = march + timedelta(days=(6 - march.weekday()) % 7 + 7)
    nov = date(y, 11, 1)
    first_sun = nov + timedelta(days=(6 - nov.weekday()) % 7)
    start = datetime(y, 3, second_sun.day, 2)
    end = datetime(y, 11, first_sun.day, 2)
    return "-07:00" if start <= local_naive < end else "-08:00"


def synth_rows():
    rng = random.Random(SEED)
    start = date(2023, 1, 1)
    days = 365
    rows = []
    counter = [0]

    def rid():
        counter[0] += 1
        return "SYN%05d" % counter[0]

    def add(local_naive, typ, value, unit, source="device"):
        off = us_dst_offset(local_naive)
        ts = local_naive.strftime("%Y-%m-%dT%H:%M:%S.000") + off
        rows.append({"reading_timestamp": ts, "reading_type": typ, "reading_sample_type": "blood",
                     "reading_value": value, "reading_unit": unit, "source": source, "meter_type": "synthetic",
                     "reading_id": rid()})
        return rows[-1]

    truth = []  # (local datetime, K, G mmol/L) for every ketone
    for i in range(days):
        d = start + timedelta(days=i)
        frac = i / (days - 1)
        base_k = 1.1 + 0.9 * frac + 0.25 * math.sin(2 * math.pi * i / 30.0)
        n = 1 if rng.random() < 0.25 else 2
        times = [7 * 60 + rng.randint(0, 90)]
        if n == 2:
            times.append(17 * 60 + rng.randint(0, 150))
        for mins in times:
            k = max(0.2, round(base_k + rng.gauss(0, 0.35), 1))
            g = 5.3 - 0.35 * math.log(k) + rng.gauss(0, 0.38)
            g_mg = max(45, round(g * GLUCOSE_DIVISOR))
            lt = datetime(d.year, d.month, d.day, mins // 60, mins % 60)
            add(lt, "ketone", "%.1f" % k, "mmoll")
            gk = lt + timedelta(minutes=rng.randint(0, 2), seconds=rng.randint(0, 59))
            add(gk, "glucose", "%d" % g_mg, "mgdl")
            truth.append((lt, k, g_mg / GLUCOSE_DIVISOR))
    # injected problems
    add(datetime(2023, 4, 12, 3, 5), "glucose", "0", "mgdl")
    add(datetime(2023, 6, 3, 2, 40), "glucose", "1875", "mgdl")
    add(datetime(2023, 9, 21, 11, 2), "ketone", "0.0", "mmoll")
    # +3 h shifted copies of five sessions in May 2023
    sessions = [t for t in truth if t[0].month == 5][:5]
    by_local = defaultdict(list)
    for r in rows:
        by_local[r["reading_timestamp"][:16]].append(r)
    for lt, k, g in sessions:
        key = lt.strftime("%Y-%m-%dT%H:%M")
        src = [r for r in rows if r["reading_timestamp"][:16] == key and r["reading_type"] == "ketone"][0]
        gs = [r for r in rows if r["reading_type"] == "glucose" and abs((datetime.fromisoformat(r["reading_timestamp"][:19]) - lt).total_seconds()) <= 180]
        shifted = lt + timedelta(hours=3)
        add(shifted, "ketone", src["reading_value"], "mmoll")
        if gs:
            gshift = datetime.fromisoformat(gs[0]["reading_timestamp"][:19]) + timedelta(hours=3)
            add(gshift, "glucose", gs[0]["reading_value"], "mgdl")
    # manual copy of a device ketone
    dev = [r for r in rows if r["reading_type"] == "ketone" and r["reading_timestamp"].startswith("2023-03-12")][0]
    lt = datetime.fromisoformat(dev["reading_timestamp"][:19])
    add(lt, "ketone", dev["reading_value"], "mmoll", source="user_entered")
    # same-second device repeat of a glucose
    dg = [r for r in rows if r["reading_type"] == "glucose" and r["reading_timestamp"].startswith("2023-10-05")][0]
    cp = dict(dg)
    cp["reading_id"] = rid()
    rows.append(cp)
    rows.sort(key=lambda r: r["reading_timestamp"], reverse=True)
    return rows, truth


def write_synth_csv(path, rows):
    hdr = ["reading_timestamp", "reading_type", "reading_sample_type", "reading_value", "reading_unit", "source", "meter_type", "reading_id"]
    with open(path, "w", newline="") as f:
        f.write("# version: 1.0\n# created_at: synthetic\n")
        f.write(";".join('"%s"' % h for h in hdr) + "\n")
        for r in rows:
            f.write(";".join('"%s"' % r[h] for h in hdr) + "\n")


# ---------------------------------------------------------------- participant analysis
def origin_for(rows):
    first = min(r["local"] for r in rows)
    return datetime(first.year, first.month, first.day)


def tdays(r, origin):
    return (r["t"] - origin.replace(tzinfo=r["t"].tzinfo)).total_seconds() / 86400.0


def study_x(r, origin):
    """Absolute study day, including the recorded clock time. Day 0 starts at 00:00."""
    return (r["local"] - origin).total_seconds() / 86400.0


def week_number(x):
    return int(x // WEEK_DAYS) + 1


def quarter_edges(span=STUDY_SPAN_DAYS):
    q = span / 4.0
    return [0.0, q, 2 * q, 3 * q, float(span)]


def quarter_number(x, span=STUDY_SPAN_DAYS):
    edges = quarter_edges(span)
    for i in range(4):
        if edges[i] <= x < edges[i + 1] or (i == 3 and x == edges[4]):
            return i + 1
    raise ValueError("study day outside the study span: %r" % x)


def period_key(r, res_relative, origin):
    if not res_relative:
        return r["day"][:7]
    return "week %02d" % week_number(study_x(r, origin))


def clock_hours(r):
    t = r["local"]
    return t.hour + t.minute / 60.0 + t.second / 3600.0 + t.microsecond / 3.6e9


def in_clock_window(r, start_h, end_h):
    """Inclusive clock-time window, in hours."""
    h = clock_hours(r)
    return start_h <= h <= end_h


def in_period(r, m, res):
    if res.get("relative"):
        return period_key(r, True, res["origin"]) == m
    return r["day"].startswith(m)


def morning_pairs(kept, pairs, morning_end=MORNING_END):
    '''The first retained glucose reading of each day before morning_end (local),
    where that reading is paired with a ketone. Fasting status comes from the
    study protocol; the export is not checked for a fasting marker.'''
    first = {}
    for r in sorted((r for r in kept if r["type"] == "glucose"), key=lambda r: (r["local"], r["id"])):
        if r["local"].time() < morning_end and r["day"] not in first:
            first[r["day"]] = r
    by_g = {p["g"]["id"]: p for p in pairs}
    return [by_g[first[d]["id"]] for d in sorted(first) if first[d]["id"] in by_g]


def morning_anchors(kept, pairs, morning_end=MORNING_END):
    candidates = morning_pairs(kept, pairs, morning_end)
    if len(candidates) < 2:
        raise ValueError("fewer than two paired morning glucose readings")
    candidates.sort(key=lambda p: (p["g"]["t"], p["g"]["id"]))
    return [candidates[0], candidates[-1]]


def anchor_definition(morning_end):
    return ("Anchors are the morning glucose readings nearest each end of the study period. "
            "Morning ends at %s local time (parameter morning_end): for each day, the morning reading is "
            "the first retained glucose reading from 00:00 up to, but not including, %s. "
            "The study readings were taken fasting in the morning. Only morning readings paired with a ketone "
            "are used here, because the anchored estimators need a paired ketone."
            % (morning_end.strftime("%H:%M"), morning_end.strftime("%H:%M")))


def analyse(lib, tag, kept, origin, period_start, period_end, relative=False):
    """Ketone statistics for one participant. Adds library requests; call lib.run() after."""
    ks = [r for r in kept if r["type"] == "ketone"]
    gs = [r for r in kept if r["type"] == "glucose"]
    pairs, uk, ug = pair(kept)
    res = {"ketones": ks, "glucoses": gs, "pairs": pairs, "unpaired_k": uk, "unpaired_g": ug}
    lib.add(tag + "|kdesc", "describe", [(0, k["mmol"]) for k in ks])
    lib.add(tag + "|ktrend", "fit", [(tdays(k, origin), k["mmol"]) for k in ks])
    lib.add(tag + "|kltrend", "fit", [(tdays(k, origin), math.log(k["mmol"])) for k in ks])
    # monthly or study-period regressions of ketone on time, merged
    months = defaultdict(list)
    for k in ks:
        months[period_key(k, relative, origin)].append((study_x(k, origin) if relative else tdays(k, origin), k["mmol"]))
    parts = [months[m] for m in sorted(months)]
    lib.add(tag + "|kmerge", "mergecheck", parts=parts)
    res["months"] = sorted(months)
    res["relative"] = relative
    if relative:
        quarters = defaultdict(list)
        for k in ks:
            quarters[quarter_number(study_x(k, origin))].append((study_x(k, origin), k["mmol"]))
        res["quarters"] = sorted(quarters)
        lib.add(tag + "|qmerge", "mergecheck", parts=[quarters[q] for q in res["quarters"]])
        for q in res["quarters"]:
            lib.add("%s|quarter|%d" % (tag, q), "fit", quarters[q])
    res["origin"] = origin
    # daily geometric means of ketones
    byday = defaultdict(list)
    for k in ks:
        byday[k["day"]].append(k["mmol"])
    res["daily_k"] = {d: (len(v), gmean(v)) for d, v in sorted(byday.items())}
    # daily summaries of pairs
    pday = defaultdict(list)
    for p in pairs:
        pday[p["day"]].append(p)
    daily = {}
    for d, ps in sorted(pday.items()):
        gm_g = gmean(p["G"] for p in ps)
        gm_k = gmean(p["K"] for p in ps)
        gm_gki = gmean(p["gki"] for p in ps)
        daily[d] = {"n": len(ps), "gm_g": gm_g, "gm_k": gm_k, "gm_gki": gm_gki,
                    "mean_M": sum(p["M"] for p in ps) / len(ps)}
    res["daily_pairs"] = daily
    if pairs:
        lib.add(tag + "|mtrend", "fit", [(tdays(p["k"], origin), p["M"]) for p in pairs])
    days_with = set(r["day"] for r in kept)
    res["days_with"] = len(days_with)
    res["period_days"] = days_between(period_start, period_end)
    return res


def reference_fit(lib, tag, pairs):
    """Pooled regression of glucose on ketone over measured pairs (linear and log-log)."""
    lib.add(tag + "|lin", "fit", [(p["K"], p["G"]) for p in pairs])
    lib.add(tag + "|log", "fit", [(p["K"], p["G"]) for p in pairs], curve="power")


def predict(lib, req_id, fit_points, grid, curve):
    """Ask the library for fitted values and intervals of a fit at grid points."""
    lib.add(req_id, "predict", points=fit_points, curve=curve, grid=sorted(set(round(k, 6) for k in grid)))


def pred_lookup(lib, req_id):
    return {round(d["x"], 6): d for d in lib.results[req_id]}


# ---------------------------------------------------------------- estimation
def estimate_year(lib, tag, year_pairs, anchors, ref_points, year_start, year_end):
    """Estimate glucose at each measured pair of the emulated study year.

    year_pairs: measured pairs in the year (the truth, hidden from the estimators)
    anchors:    the two pairs kept as the participant's end-of-period glucose values
    ref_points: list of (K, G) measured pairs of the reference data
    """
    ks = [p["K"] for p in year_pairs]
    lib.add(tag + "|reflin", "fit", ref_points)
    lib.add(tag + "|reflog", "fit", ref_points, curve="power")
    predict(lib, tag + "|reflin|pred", ref_points, ks + [a["K"] for a in anchors], "linear")
    predict(lib, tag + "|reflog|pred", ref_points, ks + [a["K"] for a in anchors], "power")
    return None


def estimation_results(lib, tag, year_pairs, anchors, year_start, year_end):
    lin = lib.one(tag + "|reflin")
    log = lib.one(tag + "|reflog")
    plin = pred_lookup(lib, tag + "|reflin|pred")
    plog = pred_lookup(lib, tag + "|reflog|pred")
    # (b) offsets
    off_log = sum(math.log(a["G"]) - math.log(plog[round(a["K"], 6)]["fit"]) for a in anchors) / len(anchors)
    off_lin = sum(a["G"] - plin[round(a["K"], 6)]["fit"] for a in anchors) / len(anchors)
    anchor_resid_log = [math.log(a["G"]) - math.log(plog[round(a["K"], 6)]["fit"]) for a in anchors]
    # (c) baseline: straight line in time between the anchors
    a0, a1 = sorted(anchors, key=lambda a: a["t"])
    span = (a1["t"] - a0["t"]).total_seconds()
    gm_anchor = gmean(a["G"] for a in anchors)
    out = []
    for p in year_pairs:
        k = round(p["K"], 6)
        e = {"p": p}
        # (a) pooled
        e["a_log"] = (plog[k]["fit"], plog[k]["pi_low"], plog[k]["pi_high"])
        e["a_lin"] = (plin[k]["fit"], plin[k]["pi_low"], plin[k]["pi_high"])
        # (b) anchored, log-log
        f = math.exp(off_log)
        e["b_log"] = (plog[k]["fit"] * f, plog[k]["pi_low"] * f, plog[k]["pi_high"] * f)
        e["b_lin"] = (plin[k]["fit"] + off_lin, plin[k]["pi_low"] + off_lin, plin[k]["pi_high"] + off_lin)
        # (c) time line
        fr = (p["t"] - a0["t"]).total_seconds() / span if span else 0.0
        e["c"] = a0["G"] + fr * (a1["G"] - a0["G"])
        # (d) constant geometric mean of anchors
        e["d"] = gm_anchor
        out.append(e)
    return {"rows": out, "lin": lin, "log": log, "off_log": off_log, "off_lin": off_lin,
            "anchor_resid_log": anchor_resid_log, "gm_anchor": gm_anchor}


def score(rows, key):
    """Error summary of an estimator against measured glucose (mmol/L)."""
    errs, logerrs, cover, width = [], [], 0, []
    n_int = 0
    for e in rows:
        G = e["p"]["G"]
        v = e[key]
        if isinstance(v, tuple):
            est, lo, hi = v
            if not (math.isnan(lo) or math.isnan(hi)):
                n_int += 1
                if lo <= G <= hi:
                    cover += 1
                width.append(hi - lo)
        else:
            est = v
        errs.append(est - G)
        logerrs.append(math.log(est / G) if est > 0 else float("nan"))
    n = len(errs)
    return {
        "n": n,
        "bias": sum(errs) / n,
        "mae": sum(abs(x) for x in errs) / n,
        "rmse": math.sqrt(sum(x * x for x in errs) / n),
        "median_abs": median([abs(x) for x in errs]),
        "geo_ratio": math.exp(sum(logerrs) / n),
        "coverage": (cover / n_int) if n_int else float("nan"),
        "mean_width": (sum(width) / len(width)) if width else float("nan"),
    }


def derived(est_G, K):
    gki = est_G / K
    return gki, m_of(gki)


# ---------------------------------------------------------------- pipeline driver
def load_listed(path):
    out = {}
    with open(path, newline="") as f:
        for line in f:
            if line.startswith("#") or line.startswith("reading_id") or not line.strip():
                continue
            parts = next(csv.reader([line]))
            reason = parts[-1]
            # keep the blinded example free of names
            reason = reason.split("; excluded on review")[0]
            out[parts[0]] = reason
    return out


def in_window(r, start, end):
    d = date.fromisoformat(r["day"])
    return start <= d <= end


def rule_counts(removals):
    c = Counter()
    for x in removals:
        rule = x["rule"]
        if rule.startswith("D1"):
            rule = "D1 shifted copy (whole-hour)"
        c[rule] += 1
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jill-export", required=True)
    ap.add_argument("--exclusions", default=os.path.join(OUT, "..", "..", "data", "exclusions.txt"))
    ap.add_argument("--morning-end", default=MORNING_END.strftime("%H:%M"),
                    help="end of the morning window, local time HH:MM, exclusive (default 10:00)")
    args = ap.parse_args()
    morning_end = datetime.strptime(args.morning_end, "%H:%M").time()
    lib = Lib()
    lib.build()
    listed = load_listed(args.exclusions)

    # ---------- author's data
    meta, hdr, allrows = parse_export(args.jill_export)
    win = [r for r in allrows if in_window(r, WINDOW_START, WINDOW_END)]
    kept, removals, flags = screen(win, listed, keep_shifted=real_shifted_choice)
    origin = datetime(WINDOW_START.year, WINDOW_START.month, WINDOW_START.day)
    A = analyse(lib, "A", kept, origin, WINDOW_START, WINDOW_END, relative=True)

    # reference data: the same record's cleaned pairs within 2021-2024 but outside
    # the study year. Before and after the study year are screened separately.
    ref_pairs = []
    for lo, hi in [(FULL_START, WINDOW_START - timedelta(days=1)), (WINDOW_END + timedelta(days=1), FULL_END)]:
        outside = [r for r in allrows if in_window(r, lo, hi)]
        outside_kept, _, _ = screen(outside, listed, keep_shifted=real_shifted_choice)
        ref_pairs.extend(pair(outside_kept)[0])
    y_pairs = A["pairs"]
    y_start, y_end = WINDOW_START, WINDOW_END
    anchors = morning_anchors(kept, y_pairs, morning_end)
    ref_points = [(p["K"], p["G"]) for p in ref_pairs]
    estimate_year(lib, "AY", y_pairs, anchors, ref_points, y_start, y_end)
    # synthetic participant's reference: the author's cleaned pairs over 2021-2024
    full = [r for r in allrows if in_window(r, FULL_START, FULL_END)]
    full_kept, _, _ = screen(full, listed, keep_shifted=real_shifted_choice)
    ref_pairs_all = pair(full_kept)[0]

    # ---------- synthetic participant
    srows_raw, truth = synth_rows()
    synth_csv = os.path.join(OUT, "synthetic-participant-input.csv")
    write_synth_csv(synth_csv, srows_raw)
    _, _, srows = parse_export(synth_csv)
    s_kept, s_removals, s_flags = screen(srows, {})
    s_origin = datetime(2023, 1, 1)
    S = analyse(lib, "S", s_kept, s_origin, date(2023, 1, 1), date(2023, 12, 31))
    # study view: keep only the paired morning glucose readings nearest the ends of the year
    s_pairs = S["pairs"]
    s_anchor = morning_anchors(s_kept, s_pairs, morning_end)
    # reference for the synthetic participant: the author's cleaned pairs, 2021-2024
    s_ref_points = [(p["K"], p["G"]) for p in ref_pairs_all]
    estimate_year(lib, "SY", s_pairs, s_anchor, s_ref_points, date(2023, 1, 1), date(2023, 12, 31))

    monthly_rows(lib, "A", A, origin)
    tod = {}
    for typ, rows_t in (("ketone", A["ketones"]), ("glucose", A["glucoses"])):
        for name, lo, hi in (("morning", 6.0, 9.0), ("evening", 18.0, 21.0)):
            sel = [r for r in rows_t if in_clock_window(r, lo, hi)]
            tod[(typ, name)] = sel
            lib.add("A|tod|%s|%s" % (typ, name), "describe", [(0, r["mmol"]) for r in sel])
    monthly_rows(lib, "S", S, s_origin)
    lib.run()

    est_A = estimation_results(lib, "AY", y_pairs, anchors, y_start, y_end)
    est_S = estimation_results(lib, "SY", s_pairs, s_anchor, date(2023, 1, 1), date(2023, 12, 31))

    ctx = dict(meta=meta, win=win, kept=kept, removals=removals, flags=flags, A=A, listed=listed,
               ref_pairs=ref_pairs, y_pairs=y_pairs, anchors=anchors, est_A=est_A,
               srows=srows, s_kept=s_kept, s_removals=s_removals, s_flags=s_flags, S=S,
               s_anchor=s_anchor, est_S=est_S, lib=lib, truth=truth, morning_end=morning_end)
    import pickle
    with open(os.path.join(tempfile.gettempdir(), "mg_examples_ctx.pkl"), "wb") as f:
        pickle.dump(ctx, f)
    ctx["tod"] = tod
    summarize(ctx)
    write_reports(ctx)


def summarize(c):
    print("author window rows", len(c["win"]), "kept", len(c["kept"]))
    print("removals", dict(rule_counts(c["removals"])))
    for x in sorted(c["removals"], key=lambda x: x["r"]["t"]):
        if not x["rule"].startswith("D1") and not x["rule"].startswith("D3"):
            print("  ", x["rule"], x["r"]["ts"], x["r"]["type"], x["r"]["value"], x["r"]["source"], x["reason"])
    print("flags")
    for f in c["flags"]:
        print("  ", f["h"], f["a"]["ts"], f["a"]["type"], f["a"]["value"], "|", f["b"]["ts"], f["b"]["value"], f["reason"])
    A = c["A"]
    print("pairs", len(A["pairs"]), "unpaired K", len(A["unpaired_k"]), "unpaired G", len(A["unpaired_g"]), "days with", A["days_with"])
    lib = c["lib"]
    for k in ["A|kdesc", "A|ktrend", "A|kltrend", "A|kmerge", "A|mtrend", "AY|reflin", "AY|reflog", "S|kdesc", "S|ktrend", "S|kltrend", "S|kmerge", "SY|reflin", "SY|reflog"]:
        if k in lib.results:
            print(k, {kk: round(vv, 5) for kk, vv in lib.one(k).items() if not math.isnan(vv)})
    print("anchors", [(a["k"]["ts"], a["G"] * GLUCOSE_DIVISOR, a["K"]) for a in c["anchors"]])
    for key in ["a_log", "a_lin", "b_log", "b_lin", "c", "d"]:
        print("AY", key, {k: round(v, 4) for k, v in score(c["est_A"]["rows"], key).items()})
    print("offsets", c["est_A"]["off_log"], c["est_A"]["off_lin"], c["est_A"]["anchor_resid_log"])
    print("synthetic rows", len(c["srows"]), "kept", len(c["s_kept"]), dict(rule_counts(c["s_removals"])))
    for x in c["s_removals"]:
        print("  ", x["rule"], x["r"]["ts"], x["r"]["type"], x["r"]["value"], x["r"]["source"])
    for f in c["s_flags"]:
        print("  flag", f["a"]["ts"], f["reason"])
    S = c["S"]
    print("synthetic pairs", len(S["pairs"]), "unpaired K", len(S["unpaired_k"]), "unpaired G", len(S["unpaired_g"]))
    print("s anchors", [(a["k"]["ts"], round(a["G"] * GLUCOSE_DIVISOR), a["K"]) for a in c["s_anchor"]])
    for key in ["a_log", "a_lin", "b_log", "b_lin", "c", "d"]:
        print("SY", key, {k: round(v, 4) for k, v in score(c["est_S"]["rows"], key).items()})
    print("s offsets", c["est_S"]["off_log"], c["est_S"]["anchor_resid_log"])




# ---------------------------------------------------------------- report helpers
def mgdl(mmol):
    return mmol * GLUCOSE_DIVISOR


def val_str(r):
    if r["type"] == "glucose":
        return "%g mg/dL" % r["value"] if r["unit"] == "mgdl" else "%g mmol/L" % r["value"]
    return "%g mmol/L" % r["value"]


def coverage_table(kept, start, end):
    rows = []
    years = sorted(set(str(y) for y in range(start.year, end.year + 1)))
    for y in years:
        ks = [r for r in kept if r["type"] == "ketone" and r["day"].startswith(y)]
        gs = [r for r in kept if r["type"] == "glucose" and r["day"].startswith(y)]
        days = set(r["day"] for r in kept if r["day"].startswith(y))
        rows.append((y, len(ks), len(gs), len(days)))
    return rows


def monthly_rows(lib, tag, res, origin):
    out = []
    for m in res["months"]:
        pts = [((study_x(k, origin) if res.get("relative") else tdays(k, origin)), k["mmol"]) for k in res["ketones"] if in_period(k, m, res)]
        lib.add("%s|month|%s" % (tag, m), "fit", pts)
        lib.add("%s|monthdesc|%s" % (tag, m), "describe", [(0, y) for x, y in pts])
        out.append(m)
    return out


def screening_lines(rows_in, removals, flags, kept):
    L = []
    counts = rule_counts(removals)
    L.append("| Rule | Readings removed |")
    L.append("|---|---:|")
    order = ["V1 glucose = 0", "V2 glucose >= 1000 mg/dL", "V3 ketone = 0", "V4 negative value", "L1 listed exclusion",
             "D3 same-time repeat", "D2 manual copy of a device reading", "D1 shifted copy (whole-hour)"]
    names = {
        "V1 glucose = 0": "Validity: glucose equal to 0",
        "V2 glucose >= 1000 mg/dL": "Validity: glucose at or above 1,000 mg/dL",
        "V3 ketone = 0": "Validity: ketone exactly 0",
        "V4 negative value": "Validity: negative value",
        "L1 listed exclusion": "Individual exclusion listed by reading_id",
        "D3 same-time repeat": "Duplicate: same-time repeat (same type and value within 60 s)",
        "D2 manual copy of a device reading": "Duplicate: manual entry copying a device reading",
        "D1 shifted copy (whole-hour)": "Duplicate: whole-hour shifted copy, corroborated by the paired reading",
    }
    for rule in order:
        L.append("| %s | %d |" % (names[rule], counts.get(rule, 0)))
    L.append("| **Total removed** | **%d** |" % len(removals))
    L.append("| Readings kept | %d of %d |" % (len(kept), len(rows_in)))
    return L


def removal_list(removals, include_shifted_summary=True):
    L = ["| reading_id | recorded timestamp | type | value | source | rule | reason |", "|---|---|---|---|---|---|---|"]
    shifted = [x for x in removals if x["rule"].startswith("D1")]
    for x in sorted([x for x in removals if not x["rule"].startswith("D1")], key=lambda x: (x["r"]["t"], x["r"]["id"])):
        r = x["r"]
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (r["id"], r["ts"], r["type"], val_str(r), r["source"], x["rule"], x["reason"]))
    if shifted and not include_shifted_summary:
        for x in sorted(shifted, key=lambda x: (x["r"]["t"], x["r"]["id"])):
            r = x["r"]
            L.append("| %s | %s | %s | %s | %s | %s | %s |" % (r["id"], r["ts"], r["type"], val_str(r), r["source"], x["rule"], x["reason"]))
    return L, shifted


def shifted_by_month(shifted):
    c = Counter(x["r"]["day"][:7] for x in shifted)
    L = ["| Month of removed copy | Glucose | Ketone | Total |", "|---|---:|---:|---:|"]
    for m in sorted(c):
        g = sum(1 for x in shifted if x["r"]["day"].startswith(m) and x["r"]["type"] == "glucose")
        k = sum(1 for x in shifted if x["r"]["day"].startswith(m) and x["r"]["type"] == "ketone")
        L.append("| %s | %d | %d | %d |" % (m, g, k, g + k))
    g = sum(1 for x in shifted if x["r"]["type"] == "glucose")
    k = sum(1 for x in shifted if x["r"]["type"] == "ketone")
    L.append("| **Total** | **%d** | **%d** | **%d** |" % (g, k, g + k))
    return L


def flag_list(flags):
    if not flags:
        return ["No readings were flagged for review."]
    L = ["| reading_id A | recorded A | reading_id B | recorded B | type | values | note |", "|---|---|---|---|---|---|---|"]
    for f in flags:
        a, b = f["a"], f["b"]
        L.append("| %s | %s | %s | %s | %s | %s, %s | %s |" % (a["id"], a["ts"], b["id"], b["ts"], a["type"], val_str(a), val_str(b), f["reason"].replace("; kept, review", "").replace("; both kept, review", "")))
    return L


def trend_line(d, per_year=True):
    s = d["slope"]
    txt = "slope %s per day (95%% CI %s to %s), p = %s" % (fmt(s, 5), fmt(d["slope_ci_low"], 5), fmt(d["slope_ci_high"], 5), fmt_p(d["p_value"]))
    if per_year:
        txt += "; slope × 365 = %s per year" % fmt(s * 365, 3)
    return txt


# ---------------------------------------------------------------- reports
REAL_LABEL = "Real meter data from one Keto-CTA participant; identity withheld for a blinded comparison, and disclosed by the author on request."
SYN_LABEL = "SYNTHETIC EXAMPLE DATA"


def ketone_section(lib, tag, res, start, end):
    L = []
    kd = lib.one(tag + "|kdesc")
    ks = [k["mmol"] for k in res["ketones"]]
    L.append("| Statistic | Value |")
    L.append("|---|---:|")
    L.append("| Ketone readings (n) | %d |" % kd["n"])
    L.append("| Geometric mean (mmol/L) | %s |" % fmt(gmean(ks), 3))
    L.append("| Arithmetic mean (mmol/L) | %s |" % fmt(kd["mean_y"], 3))
    L.append("| Sample SD (n − 1) (mmol/L) | %s |" % fmt(kd["sd_y"], 3))
    L.append("| Minimum, 25th percentile, median, 75th percentile, maximum (mmol/L) | %s, %s, %s, %s, %s |" % tuple(fmt(v, 2) for v in (min(ks), quantile(ks, .25), median(ks), quantile(ks, .75), max(ks))))
    L.append("")
    tr = lib.one(tag + "|ktrend")
    lt = lib.one(tag + "|kltrend")
    L.append("Trend of ketone against time (x = days from %s 00:00, recorded clock; y = ketone, mmol/L): %s." % (start.isoformat(), trend_line(tr)))
    L.append("")
    pct = (math.exp(lt["slope"] * 365) - 1) * 100
    L.append("Trend of ln(ketone) against time: slope %s per day (95%% CI %s to %s), p = %s, about %s%% per year." % (fmt(lt["slope"], 6), fmt(lt["slope_ci_low"], 6), fmt(lt["slope_ci_high"], 6), fmt_p(lt["p_value"]), fmt(pct, 1)))
    L.append("")
    mc = lib.one(tag + "|kmerge")
    L.append("Check of the additive property: the %d %s ketone-on-time regressions, merged with `Regression.Merge`, agree with the regression over all ketone readings (largest relative difference in the sums, slope and intercept: %s)." % (len(res["months"]), "weekly" if res.get("relative") else "monthly", "%.1e" % mc["merge_max_abs_diff"]))
    L.append("")
    L.append("| %s | n | Geometric mean ketone (mmol/L) | Slope (mmol/L per day) | Slope p-value |" % ("Week" if res.get("relative") else "Month"))
    L.append("|---|---:|---:|---:|---:|")
    for m in res["months"]:
        f = lib.one("%s|month|%s" % (tag, m))
        vals = [k["mmol"] for k in res["ketones"] if in_period(k, m, res)]
        L.append("| %s | %d | %s | %s | %s |" % (m, len(vals), fmt(gmean(vals), 3), fmt(f["slope"], 4), fmt_p(f["p_value"])))
    return L


def measured_pairs_section(lib, tag, res):
    L = []
    ps = res["pairs"]
    L.append("| Quantity | Value |")
    L.append("|---|---:|")
    L.append("| Pairs (n) | %d |" % len(ps))
    L.append("| Unpaired ketone readings | %d |" % len(res["unpaired_k"]))
    L.append("| Unpaired glucose readings | %d |" % len(res["unpaired_g"]))
    if ps:
        L.append("| Geometric mean glucose of pairs (mg/dL; mmol/L) | %s; %s |" % (fmt(mgdl(gmean(p["G"] for p in ps)), 1), fmt(gmean(p["G"] for p in ps), 3)))
        L.append("| Geometric mean ketone of pairs (mmol/L) | %s |" % fmt(gmean(p["K"] for p in ps), 3))
        L.append("| Geometric mean GKI | %s |" % fmt(gmean(p["gki"] for p in ps), 3))
        mm = sum(p["M"] for p in ps) / len(ps)
        L.append("| Mean of per-pair M (anchor %g) | %s |" % (M_ANCHOR, fmt(mm, 3)))
        L.append("| Pairs with M ≥ 0 (GKI ≤ %g) | %d of %d (%s%%) |" % (M_ANCHOR, sum(1 for p in ps if p["M"] >= 0), len(ps), fmt(100 * sum(1 for p in ps if p["M"] >= 0) / len(ps), 1)))
        gaps = [abs(p["gap_s"]) for p in ps]
        L.append("| Pairing gap, median and maximum (seconds) | %s; %s |" % (fmt(median(gaps), 0), fmt(max(gaps), 0)))
        L.append("")
        chk = gmean(p["G"] for p in ps) / gmean(p["K"] for p in ps)
        L.append("Identity check: GM(glucose) / GM(ketone) = %s, and GM(GKI) = %s. The mean of per-pair M, %s, equals M computed from GM(GKI), %s." % (fmt(chk, 4), fmt(gmean(p["gki"] for p in ps), 4), fmt(mm, 4), fmt(m_of(gmean(p["gki"] for p in ps)), 4)))
        if tag + "|mtrend" in lib.results:
            mt = lib.one(tag + "|mtrend")
            L.append("")
            L.append("Trend of per-pair M against time: %s." % trend_line(mt))
    return L


def estimation_table(est, label_year):
    L = ["| Estimator | n | Bias (mmol/L) | Mean absolute error (mmol/L) | RMSE (mmol/L) | Median absolute error (mmol/L) | Geometric mean of estimate / measured | 95% interval coverage | Mean interval width (mmol/L) |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    names = [
        ("a_log", "(a) Pooled log-log reference fit"),
        ("a_lin", "(a) Pooled linear reference fit"),
        ("b_log", "(b) Anchored log-log fit"),
        ("b_lin", "(b) Anchored linear fit"),
        ("d", "(d) Constant: geometric mean of the two anchor glucose values"),
        ("c", "(c) Baseline only: straight line in time between the anchors"),
    ]
    for key, name in names:
        s = score(est["rows"], key)
        cov = "no interval" if math.isnan(s["coverage"]) else "%s%%" % fmt(100 * s["coverage"], 1)
        wid = "—" if math.isnan(s["mean_width"]) else fmt(s["mean_width"], 3)
        L.append("| %s | %d | %s | %s | %s | %s | %s | %s | %s |" % (name, s["n"], fmt(s["bias"], 3), fmt(s["mae"], 3), fmt(s["rmse"], 3), fmt(s["median_abs"], 3), fmt(s["geo_ratio"], 3), cov, wid))
    return L


def derived_summary(est, key="b_log"):
    rows = est["rows"]
    estM = [m_of(e[key][0] / e["p"]["K"]) for e in rows]
    measM = [e["p"]["M"] for e in rows]
    estG = [e[key][0] for e in rows]
    measG = [e["p"]["G"] for e in rows]
    estK = [e["p"]["K"] for e in rows]
    # interval for M from glucose prediction interval (M decreases with G)
    cov = 0
    for e in rows:
        lo, hi = e[key][1], e[key][2]
        if lo <= e["p"]["G"] <= hi:
            cov += 1
    return {
        "n": len(rows),
        "gm_est_g": gmean(estG), "gm_meas_g": gmean(measG),
        "gm_k": gmean(estK),
        "gm_est_gki": gmean(estG) / gmean(estK), "gm_meas_gki": gmean(measG) / gmean(estK),
        "mean_est_M": sum(estM) / len(estM), "mean_meas_M": sum(measM) / len(measM),
        "mae_M": sum(abs(a - b) for a, b in zip(estM, measM)) / len(rows),
        "coverage": cov / len(rows),
    }


def daynum(day, d0):
    return (date.fromisoformat(day) - d0).days


def make_charts(prefix, banner, res, est, start, end, anchors, title_who, day_offset=None):
    d0 = start
    span = (end - d0).days
    ticks, labels = month_ticks(start, end)
    # 1. ketone readings and daily geometric means
    ks = res["ketones"]
    xs = [daynum(k["day"], d0) + (k["local"].hour * 60 + k["local"].minute) / 1440 for k in ks]
    dk = res["daily_k"]
    ymax = max(k["mmol"] for k in ks)
    chart(os.path.join(OUT, prefix + "-ketones.png"), banner,
          "Ketone readings and daily geometric means, " + title_who,
          "Month", "Ketone (mmol/L)",
          [{"kind": "points", "x": xs, "y": [k["mmol"] for k in ks], "color": (150, 180, 220), "label": "ketone readings", "r": 2},
           {"kind": "line", "x": [daynum(d, d0) for d in dk], "y": [v[1] for v in dk.values()], "color": (20, 70, 140), "label": "daily geometric mean"}],
          (-3, span + 3), (0, ymax * 1.08), xticks=ticks, xtick_labels=labels)
    # 2. measured glucose and estimates (b)
    xlabel = "Month"
    if day_offset is not None:
        ticks = list(range(0, span + 1, 30))
        labels = [str(t + day_offset) for t in ticks]
        xlabel = "Study-relative day"
    rows = est["rows"]
    px = [daynum(e["p"]["day"], d0) for e in rows]
    meas = [mgdl(e["p"]["G"]) for e in rows]
    b = [mgdl(e["b_log"][0]) for e in rows]
    lo = [mgdl(e["b_log"][1]) for e in rows]
    hi = [mgdl(e["b_log"][2]) for e in rows]
    allv = meas + hi
    chart(os.path.join(OUT, prefix + "-glucose-estimates.png"), banner,
          "ESTIMATED glucose (b) with 95% prediction interval vs measured glucose, " + title_who,
          xlabel, "Glucose (mg/dL)",
          [{"kind": "band", "x": px, "lo": lo, "hi": hi, "color": (255, 170, 60, 60), "label": "95% prediction interval (b)"},
           {"kind": "points", "x": px, "y": meas, "color": (40, 40, 40), "label": "measured glucose (hidden from estimators)", "r": 2},
           {"kind": "line", "x": px, "y": b, "color": (200, 90, 0), "label": "ESTIMATED glucose (b)", "width": 2},
           {"kind": "points", "x": [daynum(a["day"], d0) for a in anchors], "y": [mgdl(a["G"]) for a in anchors], "color": (0, 130, 60), "label": "anchor glucose (measured)", "marker": "open", "r": 7}],
          (-3, span + 3), (min(meas + lo) * 0.9, max(allv) * 1.03), xticks=ticks, xtick_labels=labels)


def est_intro_common():
    return [
        "All values in this section that come from an estimator are **estimates**. They are not measurements and must not be pooled with measured values.",
        "",
        "Estimators compared (defined in the specification, section on estimating glucose):",
        "",
        "- **(a) Pooled reference fit**: glucose regressed on ketone over measured pairs of a reference data set, applied to this participant's ketones. Two forms: linear (G = a + b·K) and log-log (ln G = a + b·ln K, the library's power fit).",
        "- **(b) Anchored fit**: the pooled fit shifted so that it agrees, on average, with this participant's two anchor glucose values. On the log scale the shift is a factor exp(δ), where δ is the mean of ln(measured) − ln(fitted) at the two anchors; on the linear scale it is an additive offset.",
        "- **(d) Constant**: every ketone is given the geometric mean of the two anchor glucose values.",
        "- **(c) Baseline only**: glucose drawn as a straight line in time between the two anchors. This is interpolation, which the design rejects; it is shown only for comparison.",
        "",
        "Intervals are the library's 95% prediction intervals for a single new glucose reading at the given ketone. For (b) they are shifted by the same factor or offset as the estimate. They do **not** include the uncertainty of the anchor offset itself, which rests on only two readings (see the specification).",
    ]


def anchor_lines(anchors, est):
    L = ["| Anchor | Ketone time (pair time) | Glucose time | Gap (s) | Glucose (mg/dL) | Glucose (mmol/L) | Ketone (mmol/L) |",
         "|---|---|---|---:|---:|---:|---:|"]
    for name, a in zip(("Start", "End"), sorted(anchors, key=lambda a: a["t"])):
        L.append("| %s | %s | %s | %d | %s | %s | %s |" % (name, a["k"]["ts"], a["g"]["ts"], round(a["gap_s"]), fmt(mgdl(a["G"]), 0), fmt(a["G"], 3), fmt(a["K"], 1)))
    L.append("")
    r = est["anchor_resid_log"]
    L.append("Anchor residuals on the log scale, ln(measured glucose) − ln(pooled log-log fit): %s and %s. Their mean is the offset δ = %s, a factor of %s applied to the fitted glucose." % (fmt(r[0], 4), fmt(r[1], 4), fmt(est["off_log"], 4), fmt(math.exp(est["off_log"]), 4)))
    return L


def fit_lines(est, ref_desc):
    lg, ln = est["log"], est["lin"]
    return [
        "Reference data: %s." % ref_desc,
        "",
        "| Reference fit | n pairs | Slope | Intercept | r | Slope p-value | Residual SE |",
        "|---|---:|---:|---:|---:|---:|---:|",
        "| Log-log: ln G = a + b·ln K | %d | %s | %s | %s | %s | %s |" % (lg["n"], fmt(lg["slope"], 4), fmt(lg["intercept"], 4), fmt(lg["r"], 4), fmt_p(lg["p_value"]), fmt(lg["resid_se"], 4)),
        "| Linear: G = a + b·K | %d | %s | %s | %s | %s | %s |" % (ln["n"], fmt(ln["slope"], 4), fmt(ln["intercept"], 4), fmt(ln["r"], 4), fmt_p(ln["p_value"]), fmt(ln["resid_se"], 4)),
    ]


def derived_lines(est):
    L = ["| Summary over the year | ESTIMATED (b, anchored log-log) | Measured (hidden from the estimators) |", "|---|---:|---:|"]
    d = derived_summary(est)
    L.append("| n pairs | %d | %d |" % (d["n"], d["n"]))
    L.append("| Geometric mean glucose (mg/dL) | %s | %s |" % (fmt(mgdl(d["gm_est_g"]), 1), fmt(mgdl(d["gm_meas_g"]), 1)))
    L.append("| Geometric mean ketone (mmol/L), measured | %s | %s |" % (fmt(d["gm_k"], 3), fmt(d["gm_k"], 3)))
    L.append("| Geometric mean GKI = GM(G) / GM(K) | %s | %s |" % (fmt(d["gm_est_gki"], 3), fmt(d["gm_meas_gki"], 3)))
    L.append("| Mean of per-pair M | %s | %s |" % (fmt(d["mean_est_M"], 3), fmt(d["mean_meas_M"], 3)))
    L.append("| Mean absolute error of per-pair M | %s | — |" % fmt(d["mae_M"], 3))
    return L


def rules_lines(real=False):
    return [
        "Screening rules applied, in this order (specification, section on screening):",
        "",
        "1. **Validity.** Glucose equal to 0 is invalid; glucose at or above 1,000 mg/dL is invalid; ketone exactly 0 is excluded; negative values are invalid.",
        "2. **Listed exclusions.** Individual readings listed by `reading_id` with a reason.",
        "3. **Same-time repeats (D3, D2).** Readings of the same type and value within 60 s of each other form a group. The first device reading is kept. A user-entered member of the group is a manual copy of the device reading (D2); other members are same-time repeats (D3).",
        "4. **Shifted copies (D1).** Two readings of the same type and value whose recorded clock times are exactly N hours apart (N = 1 to 5, within 1 s) are a candidate pair. The candidate is a shifted copy only if it is corroborated: the other analyte, paired within 10 minutes, also has the same value at the same shift (within 60 s). The copy consistent with the participant's time zone is kept. Candidates that are not corroborated are kept and flagged for review.",
        "5. **Review flags.** Two readings of the same type at the same recorded time with different values are kept and flagged.",
        "",
        ("Keep the copy consistent with the participant's known time zone at the time; when unknown, keep the earlier copy and flag it. In this record the later copy is kept, except during a period when the participant was in another time zone; there the earlier copy is kept."
         if real else
         "Keep the copy consistent with the participant's known time zone at the time; when unknown, keep the earlier copy and flag it. The synthetic data were generated with the original readings first and the added copies three hours later, so the earlier (original) copy is consistent with the synthetic participant's time zone and is kept."),
    ]


def write_reports(c):
    lib = c["lib"]
    write_synthetic(c)
    write_real(c)


def write_synthetic(c):
    lib, S = c["lib"], c["S"]
    B = "> **%s.** Every value in this report was generated by a script. It does not describe any real person." % SYN_LABEL
    L = ["# Example ketone report: synthetic participant", "", B, "",
         "This report illustrates the per-participant ketone report proposed in [STUDY-SPEC.md](../../STUDY-SPEC.md). It was generated by `scripts/generate_examples.py` from the synthetic input file [synthetic-participant-input.csv](synthetic-participant-input.csv), random seed %d." % SEED,
         "",
         "The synthetic participant has ketone and glucose readings about once or twice a day through 2023. To imitate the study situation, the estimation section uses only two of the glucose readings, the paired morning glucose readings nearest the start and the end of the year. The other glucose readings are hidden from the estimators and used afterwards to score them.",
         ""]
    # coverage
    L += ["## 1. Data coverage", "", B, ""]
    ks = [r for r in c["srows"] if r["type"] == "ketone"]
    gs = [r for r in c["srows"] if r["type"] == "glucose"]
    L += ["| Item | Value |", "|---|---:|",
          "| Records in the input file | %d |" % len(c["srows"]),
          "| First recorded timestamp | %s |" % min(r["ts"] for r in c["srows"]),
          "| Last recorded timestamp | %s |" % max(r["ts"] for r in c["srows"]),
          "| Ketone readings kept | %d |" % len(S["ketones"]),
          "| Glucose readings kept | %d |" % len(S["glucoses"]),
          "| Days with at least one kept reading | %d of %d |" % (S["days_with"], S["period_days"]),
          ""]
    # screening
    L += ["## 2. Screening", "", B, ""] + rules_lines() + [""]
    L += screening_lines(c["srows"], c["s_removals"], c["s_flags"], c["s_kept"]) + [""]
    rl, shifted = removal_list(c["s_removals"], include_shifted_summary=False)
    L += ["Readings removed:", ""] + rl + [""]
    L += ["Flagged for review:", ""] + flag_list(c["s_flags"]) + [""]
    # ketones
    L += ["## 3. Ketone statistics", "", B, ""] + ketone_section(lib, "S", S, date(2023, 1, 1), date(2023, 12, 31)) + [""]
    L += ["![%s: ketone readings and daily geometric means](synthetic-ketones.png)" % SYN_LABEL, ""]
    # measured pairs, available because the synthetic file has full glucose
    L += ["## 4. Measured pairs (available here only because the synthetic file has full glucose)", "", B, "",
          "Pairing: each ketone is paired with the nearest glucose not already paired, within 10 minutes; the pair takes the ketone time.", ""]
    L += measured_pairs_section(lib, "S", S) + [""]
    # estimation
    est = c["est_S"]
    L += ["## 5. ESTIMATED glucose, GKI and M", "", B, ""] + est_intro_common() + [""]
    L += ["### 5.1 Anchors", "", anchor_definition(c["morning_end"]), ""] + anchor_lines(c["s_anchor"], est) + [""]
    L += ["### 5.2 Reference fit", ""] + fit_lines(est, "measured pairs from the companion real meter record over 2021–2024, after screening. This stands in for a pooled fit across participants or periods with real pairs") + [""]
    L += ["### 5.3 Accuracy against the hidden measured glucose", ""] + estimation_table(est, "2023") + [""]
    L += ["### 5.4 Year summary from estimates", ""] + derived_lines(est) + [""]
    L += ["![%s: estimated and measured glucose](synthetic-glucose-estimates.png)" % SYN_LABEL, ""]
    L += ["## 5.5 Labels", "", B, "",
          "Every glucose, GKI or M value in section 5, other than the two anchors and the hidden measured values used for scoring, is an estimate. In a study report the hidden values would not exist, and only the estimates with their intervals would be shown.", ""]
    L += [B, ""]
    with open(os.path.join(OUT, "synthetic-participant-report.md"), "w") as f:
        f.write("\n".join(L))
    make_charts("synthetic", SYN_LABEL, S, est, date(2023, 1, 1), date(2023, 12, 31), c["s_anchor"], "synthetic participant")


def time_of_day_lines(c):
    lib = c["lib"]
    B = "> **%s**" % REAL_LABEL
    L = ["## 3a. Time of day: morning and evening windows", "", B, "",
         "Descriptive comparison using the windows of Soto-Mota et al.: morning 06:00 to 09:00 and evening 18:00 to 21:00, recorded local clock time, both ends included. No test of the difference is reported. The means and sample standard deviations are from LinearRegression.Pvalues.",
         "",
         "| Analyte | Window | n | Arithmetic mean | Geometric mean | Sample SD |",
         "|---|---|---:|---:|---:|---:|"]
    summary = {}
    for typ in ("ketone", "glucose"):
        for name in ("morning", "evening"):
            sel = c["tod"][(typ, name)]
            d = lib.one("A|tod|%s|%s" % (typ, name))
            vals = [r["mmol"] for r in sel]
            gm = gmean(vals) if vals else float("nan")
            summary[(typ, name)] = (len(sel), d["mean_y"], gm, d["sd_y"])
            L.append("| %s (mmol/L) | %s | %d | %s | %s | %s |" % (
                typ, "morning 06:00-09:00" if name == "morning" else "evening 18:00-21:00",
                len(sel), fmt(d["mean_y"], 3), fmt(gm, 3), fmt(d["sd_y"], 3)))
    L.append("")
    for typ in ("ketone", "glucose"):
        m = summary[(typ, "morning")]
        e = summary[(typ, "evening")]
        L.append("%s: evening arithmetic mean minus morning arithmetic mean = %s mmol/L; evening / morning = %s (%s%%)." % (
            typ.capitalize(), fmt(e[1] - m[1], 3), fmt(e[1] / m[1], 3), fmt((e[1] / m[1] - 1) * 100, 1)))
        L.append("")
    L += ["These are descriptive summaries of one participant's study year. They are not a mixed-effects contrast, and they are not compared with the paper's population estimates by a statistical test.", ""]
    return L


def write_real(c):
    lib, A = c["lib"], c["A"]
    win = c["win"]
    dz = Deid(win, c["removals"], day0=WINDOW_START)
    B = "> **%s**" % REAL_LABEL
    L = ["# Example ketone report: real meter data", "", B, "",
         "The study team can compare this report with their own analysis of this participant's record, as a blinded check on the method. The author will disclose whose record it is on request.",
         "",
         "This report illustrates the per-participant ketone report proposed in [STUDY-SPEC.md](../../STUDY-SPEC.md), using a Keto-Mojo CSV export (version 1.0) restricted to this participant's one study year: day 0 through day %d, both included. It was generated by `scripts/generate_examples.py`." % (WINDOW_END - WINDOW_START).days,
         "",
         "**De-identification.** Calendar dates are replaced by study-relative days: day 0 is the first day of this participant's study, and later days are counted from it. Times of day are kept, because pairing and the duplicate checks depend on them. UTC offsets are omitted, because the dates on which the offset changes for daylight saving would reveal information about the calendar dates. Calendar years are omitted, and periods are counted from day 0, because only one participant started on any given day, so a start date identifies a participant. Reading identifiers are replaced by labels (R0001, R0002, …) assigned in time order within this report only. Notes, tags, meter serial numbers, device identifiers and time-zone names are omitted. These rules follow the specification's de-identification note.",
         ""]
    L += ["## 1. Data coverage", "", B, ""]
    first = min(win, key=lambda r: r["t"])
    last = max(win, key=lambda r: r["t"])
    L += ["| Item | Value |", "|---|---:|",
          "| Records in the export within the study year | %d |" % len(win),
          "| First recorded reading | %s |" % dz.ts(first),
          "| Last recorded reading | %s |" % dz.ts(last),
          "| Ketone readings kept | %d |" % len(A["ketones"]),
          "| Glucose readings kept | %d |" % len(A["glucoses"]),
          "| Days with at least one kept reading | %d of %d |" % (A["days_with"], A["period_days"]),
          ""]
    edges = quarter_edges()
    L += ["| Quarter | Study-day interval | Ketone readings kept | Glucose readings kept | Days with readings |",
          "|---|---|---:|---:|---:|"]
    origin_cov = datetime(WINDOW_START.year, WINDOW_START.month, WINDOW_START.day)
    for q in range(4):
        lo, hi = edges[q], edges[q + 1]
        rs = [r for r in c["kept"] if quarter_number(study_x(r, origin_cov)) == q + 1]
        close = "]" if q == 3 else ")"
        L.append("| %d | [%s, %s%s | %d | %d | %d |" % (
            q + 1, fmt(lo, 1), fmt(hi, 1), close,
            sum(r["type"] == "ketone" for r in rs),
            sum(r["type"] == "glucose" for r in rs),
            len(set(r["day"] for r in rs))))
    L.append("")
    L += ["Quarters divide this participant's study span into four equal parts. The span is %s days, from the start of day 0 to the end of day %d, so each quarter is %s days and the edges are not at midnight. Intervals are half-open, except that the last quarter includes its end." % (fmt(STUDY_SPAN_DAYS, 0), (WINDOW_END - WINDOW_START).days, fmt(STUDY_SPAN_DAYS / 4.0, 1)), ""]
    L += ["## 2. Screening", "", B, ""] + rules_lines(real=True) + [""]
    L += screening_lines(win, c["removals"], c["flags"], c["kept"]) + [""]
    shifted = [x for x in c["removals"] if x["rule"].startswith("D1")]
    L += ["Readings removed, other than shifted copies:", ""] + deid_removal_list(c["removals"], dz) + [""]
    L += ["Shifted copies removed during the study year. Every removed shifted copy in this record was shifted by +3 h.", ""] + deid_shifted_by_year(shifted) + [""]
    ex = sorted(shifted, key=lambda x: x["r"]["t"])[:4]
    L += ["Example of removed shifted copies:", "", "| Reading | Recorded time | Type | Value | Reason |", "|---|---|---|---|---|"]
    for x in ex:
        r = x["r"]
        L.append("| %s | %s | %s | %s | %s |" % (dz.id(r), dz.ts(r), r["type"], val_str(r), dz.reason(x)))
    L.append("")
    L += ["Flagged for review (kept):", ""] + deid_flag_list(c["flags"], dz) + [""]
    ks_lines = ketone_section(lib, "A", A, WINDOW_START, WINDOW_END)
    ks_lines = [l.replace("days from %s 00:00, recorded clock" % WINDOW_START.isoformat(), "days from day 0 00:00, recorded clock") for l in ks_lines]
    ks_lines = [re.sub(r"^\| days (\d{3})–(\d{3}) \|", lambda m: "| days %d–%d |" % (int(m.group(1)), int(m.group(2))), l) for l in ks_lines]
    L += ["## 3. Ketone statistics", "", B, ""] + ks_lines + [""]
    L += ["Weeks are numbered from 1. Week w covers the half-open interval of absolute study days [7(w − 1), 7w), except that the last week ends at the end of the study span. The x value of every regression is the absolute study day, including the recorded clock time, so merging the weekly regressions reproduces the regression over all readings.", ""]
    qc = lib.one("A|qmerge")
    L += ["Quarter regressions of ketone on absolute study day, with the same x as the weekly regressions:", ""]
    L += ["| Quarter | Study-day interval | n | Geometric mean ketone (mmol/L) | Slope (mmol/L per day) | Slope p-value |",
          "|---|---|---:|---:|---:|---:|"]
    edges = quarter_edges()
    origin_q = datetime(WINDOW_START.year, WINDOW_START.month, WINDOW_START.day)
    for q in A["quarters"]:
        f = lib.one("A|quarter|%d" % q)
        vals = [k["mmol"] for k in A["ketones"] if quarter_number(study_x(k, origin_q)) == q]
        close = "]" if q == 4 else ")"
        L.append("| %d | [%s, %s%s | %d | %s | %s | %s |" % (q, fmt(edges[q - 1], 1), fmt(edges[q], 1), close, len(vals), fmt(gmean(vals), 3), fmt(f["slope"], 4), fmt_p(f["p_value"])))
    L.append("")
    L += ["Check of the additive property for quarters: the %d quarter regressions, merged with `Regression.Merge`, agree with the regression over all ketone readings (largest relative difference in the sums, slope and intercept: %s). A quarter edge can fall inside a week, so quarters are fitted from the readings in each quarter rather than by merging whole weeks." % (len(A["quarters"]), "%.1e" % qc["merge_max_abs_diff"]), ""]
    L += ["![Ketone readings and daily geometric means, real meter data](real-meter-ketones.png)", ""]
    L += time_of_day_lines(c) + [""]
    L += ["## 4. Measured pairs", "", B, "",
          "This record has glucose readings throughout, so GKI and M can be computed from measured pairs. Pairing: each ketone is paired with the nearest glucose not already paired, within 10 minutes; the pair takes the ketone time.", ""]
    L += measured_pairs_section(lib, "A", A) + [""]
    est = c["est_A"]
    L += ["## 5. ESTIMATED glucose, GKI and M: worked validation on the study year", "", B, "",
          "To imitate the study situation, all glucose readings in the study year were hidden from the estimators except the two paired morning glucose readings nearest the start and the end of the study year. The estimators see only the study year's ketones and those two anchors. The hidden measured glucose readings are then used to score the estimates.", "",
          "The reference fit uses this same record's measured pairs from before and after the study year, within the four calendar years of the original data collection period, and none from the study year. In the study, the reference fit would come from participants or periods that have real pairs; using other periods of the same participant is a stand-in, and it is optimistic if a person's own other periods resemble the hidden year more than other participants do.", ""]
    L += est_intro_common() + [""]
    al = anchor_lines(c["anchors"], est)
    for a in c["anchors"]:
        al = [l.replace(a["k"]["ts"], dz.ts(a["k"])).replace(a["g"]["ts"], dz.ts(a["g"])) for l in al]
    L += ["### 5.1 Anchors", "", anchor_definition(c["morning_end"]), ""] + al + ["",
          "Both anchors pass the screening rules and are retained. Their residuals differ considerably, and the anchored estimators use the average of the two residuals.", ""]
    L += ["### 5.2 Reference fit", ""] + fit_lines(est, "measured pairs of this record before and after the study year, after screening") + [""]
    anchor_ids = {a["g"]["id"] for a in c["anchors"]}
    held_out = dict(est, rows=[e for e in est["rows"] if e["p"]["g"]["id"] not in anchor_ids])
    L += ["### 5.3 Accuracy against the hidden measured glucose", ""] + estimation_table(held_out, "study year") + [""]
    L += ["Errors are in mmol/L. Bias is the mean of estimate − measured. Coverage is the share of hidden measured glucose readings that fall inside the estimator's 95% prediction interval. The scores cover all paired glucose readings in the study year except the two anchors.", ""]
    anchor_ids = {a["g"]["id"] for a in c["anchors"]}
    morning_ids = {p["g"]["id"] for p in morning_pairs(c["kept"], c["y_pairs"], c["morning_end"])}
    morning_est = dict(est, rows=[e for e in est["rows"] if e["p"]["g"]["id"] in morning_ids and e["p"]["g"]["id"] not in anchor_ids])
    L += ["Because the study data were always taken fasting in the morning, the same estimates are also scored on the hidden daily morning glucose readings only, excluding the two anchors:", ""]
    L += estimation_table(morning_est, "study year") + [""]
    L += ["### 5.4 Year summary from estimates", ""] + derived_lines(held_out) + [""]
    L += ["![Estimated and measured glucose, real meter data, study year](real-meter-glucose-estimates.png)", ""]
    L += [B, ""]
    with open(os.path.join(OUT, "real-meter-report.md"), "w") as f:
        f.write("\n".join(L))
    banner = "Real meter data from one Keto-CTA participant; identity withheld (blinded comparison)"
    # glucose chart for the study year with study-relative days
    make_charts("real-meter", banner, A, est, WINDOW_START, WINDOW_END, c["anchors"], "study year", day_offset=0)
    # ketone chart over the study year, study-relative days
    d0 = WINDOW_START
    span = (WINDOW_END - d0).days
    ks = A["ketones"]
    xs = [daynum(k["day"], d0) + (k["local"].hour * 60 + k["local"].minute) / 1440 for k in ks]
    dk = A["daily_k"]
    ticks = list(range(0, span + 1, 30))
    chart(os.path.join(OUT, "real-meter-ketones.png"), banner,
          "Ketone readings and daily geometric means, study year", "Study-relative day", "Ketone (mmol/L)",
          [{"kind": "points", "x": xs, "y": [k["mmol"] for k in ks], "color": (150, 180, 220), "label": "ketone readings", "r": 2},
           {"kind": "line", "x": [daynum(d, d0) for d in dk], "y": [v[1] for v in dk.values()], "color": (20, 70, 140), "label": "daily geometric mean"}],
          (-3, span + 3), (0, max(k["mmol"] for k in ks) * 1.08), xticks=ticks, xtick_labels=[str(t) for t in ticks])


# ---------------------------------------------------------------- de-identified display (real-meter example)
class Deid:
    """Display rules for a participant report meant for sharing.

    Calendar dates become study-relative days (day 0 = the first day of the
    participant's study). Times of day are kept; UTC offsets are omitted.
    reading_ids are replaced by labels assigned in time order within this report.
    """

    def __init__(self, rows, removals, day0=None):
        self.day0 = day0 if day0 is not None else date.fromisoformat(min(r["day"] for r in rows))
        order = sorted(rows, key=lambda r: (r["t"], r["type"], r["id"]))
        self.label = {r["id"]: "R%04d" % (i + 1) for i, r in enumerate(order)}

    def day(self, d):
        if isinstance(d, str):
            d = date.fromisoformat(d[:10])
        return (d - self.day0).days

    def ts(self, r):
        # the UTC offset is omitted: together with the year, daylight-saving
        # changes of offset would reveal the calendar date
        return "day %d %s" % (self.day(r["day"]), r["ts"][11:23])

    def id(self, r):
        return self.label.get(r["id"], "?")

    def reason(self, x):
        rule = x["rule"]
        ref = x.get("ref")
        if rule.startswith("D1") and ref is not None:
            return "same %s value as %s at %s, recorded clock %d h %s" % (x["r"]["type"], self.id(ref), self.ts(ref), x.get("h", 3), "later" if x["r"]["local"] > ref["local"] else "earlier")
        if rule.startswith("D2") and ref is not None:
            return "user-entered copy of device reading %s (%s s apart)" % (self.id(ref), round(x.get("gap", 0), 3))
        if rule.startswith("D3") and ref is not None:
            return "same type and value as %s, %s s apart" % (self.id(ref), round(x.get("gap", 0), 3))
        return x["reason"]


def deid_removal_list(removals, dz, shifted_too=False):
    L = ["| Reading | Recorded time | Type | Value | Source | Rule | Reason |", "|---|---|---|---|---|---|---|"]
    for x in sorted(removals, key=lambda x: (x["r"]["t"], x["r"]["type"])):
        if x["rule"].startswith("D1") and not shifted_too:
            continue
        r = x["r"]
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (dz.id(r), dz.ts(r), r["type"], val_str(r), r["source"], x["rule"], dz.reason(x)))
    return L


def deid_flag_list(flags, dz):
    if not flags:
        return ["No readings were flagged for review."]
    L = ["| Reading A | Recorded A | Reading B | Recorded B | Type | Values | Note |", "|---|---|---|---|---|---|---|"]
    for f in flags:
        a, b = f["a"], f["b"]
        L.append("| %s | %s | %s | %s | %s | %s, %s | %s |" % (dz.id(a), dz.ts(a), dz.id(b), dz.ts(b), a["type"], val_str(a), val_str(b), f["reason"].replace("; kept, review", "").replace("; both kept, review", "")))
    return L


def deid_shifted_by_year(shifted):
    g = sum(1 for x in shifted if x["r"]["type"] == "glucose")
    k = sum(1 for x in shifted if x["r"]["type"] == "ketone")
    return ["| Glucose | Ketone | Total |", "|---:|---:|---:|", "| %d | %d | %d |" % (g, k, g + k)]


if __name__ == "__main__":
    main()
