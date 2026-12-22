#!/usr/bin/env python3
"""Draws docs/assets/flow.svg from docs/assets/flow-data.csv.

The CSV holds one line per card or queue item with dates only (created, outcome,
resolved). No keys, titles or client names. It is written by
docs/assets/collect_numbers.py. Run: python3 docs/assets/make_flow.py

Two cuts, both stated in the README caption:
  - the axis starts on START, when work on the project actually began (the
    cards created before that were a parked backlog);
  - the days in AWAY (engineer travelling, nothing ran) are removed from the
    axis and marked with a visible break.
"""
import csv
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
rows = list(csv.DictReader(open(HERE / "flow-data.csv")))
d = lambda s: date.fromisoformat(s)
START = date(2026, 8, 14)
AWAY = {date(2026, 9, n) for n in (5, 6, 7, 8)}
start = START
end = max([d(r["created"]) for r in rows] + [d(r["resolved"]) for r in rows if r["resolved"]])
days = [t for t in (start + timedelta(n) for n in range((end - start).days + 1)) if t not in AWAY]
# discarded work leaves the scope on the day it is discarded
scope = [sum(1 for r in rows if d(r["created"]) <= t and not (r["outcome"] == "discarded" and d(r["resolved"]) <= t)) for t in days]
done = [sum(1 for r in rows if r["outcome"] == "done" and d(r["resolved"]) <= t) for t in days]

W, H, L, R, T, B = 860, 380, 52, 20, 44, 40
top = (max(scope) // 100 + 1) * 100
x = lambda i: L + (W - L - R) * i / (len(days) - 1)
y = lambda v: H - B - (H - T - B) * v / top
def area(vals, fill):
    pts = [f"{x(0):.1f},{y(0):.1f}"]
    for i, v in enumerate(vals):  # step chart
        if i: pts.append(f"{x(i):.1f},{y(vals[i-1]):.1f}")
        pts.append(f"{x(i):.1f},{y(v):.1f}")
    pts.append(f"{x(len(vals)-1):.1f},{y(0):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'

o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="system-ui,sans-serif" font-size="12">',
     f'<rect width="{W}" height="{H}" fill="#ffffff"/>']
for v in range(0, top + 1, 100):
    o.append(f'<line x1="{L}" x2="{W-R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#e5e7eb"/>')
    o.append(f'<text x="{L-8}" y="{y(v)+4:.1f}" text-anchor="end" fill="#6b7280">{v}</text>')
o.append(area(scope, "#f59e0b"))
o.append(area(done, "#2f855a"))
GAP = 40  # least distance between two date labels
labelled = None
for i, t in enumerate(days):
    if (t.day in (1, 16) or i == 0) and (labelled is None or x(i) - labelled >= GAP):
        labelled = x(i)
        o.append(f'<text x="{x(i):.1f}" y="{H-B+18}" text-anchor="middle" fill="#6b7280">{t.strftime("%b %-d")}</text>')
o.append(f'<text x="{L}" y="20" font-size="14" font-weight="600" fill="#111827">Work in scope vs. done, one engineer, one product</text>')
o.append(f'<rect x="{L}" y="28" width="10" height="10" fill="#f59e0b"/><text x="{L+15}" y="37" fill="#374151">open</text>')
o.append(f'<rect x="{L+60}" y="28" width="10" height="10" fill="#2f855a"/><text x="{L+75}" y="37" fill="#374151">done</text>')
brk = days.index(max(AWAY) + timedelta(1))
xb = (x(brk - 1) + x(brk)) / 2
o.append(f'<line x1="{xb:.1f}" x2="{xb:.1f}" y1="{T}" y2="{H-B}" stroke="#ffffff" stroke-width="5"/>')
o.append(f'<line x1="{xb:.1f}" x2="{xb:.1f}" y1="{T}" y2="{H-B}" stroke="#111827" stroke-dasharray="4 3"/>')
o.append(f'<text x="{xb+6:.1f}" y="{T+12}" fill="#111827">{len(AWAY)} days away, removed</text>')
# wholly inside the green: below the lowest point of the done line over the label
LABEL_W = 70  # a little more than "NNN done" takes at this size
under = min(v for i, v in enumerate(done) if x(i + 1) >= W - R - 6 - LABEL_W)
o.append(f'<text x="{W-R-6}" y="{y(under)+18:.1f}" text-anchor="end" fill="#ffffff" font-weight="600">{done[-1]} done</text>')
o.append("</svg>")
(HERE / "flow.svg").write_text("\n".join(o))
before = sum(1 for r in rows if r["outcome"] == "done" and d(r["resolved"]) < START)
print(f"{start}..{end} days_on_axis={len(days)} scope={scope[-1]} done={done[-1]} done_before_start={before}")
