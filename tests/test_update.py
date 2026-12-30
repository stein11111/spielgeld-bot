import sys, datetime as dt
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent)); import update as u

def days(a, n):
    d = dt.date.fromisoformat(a); out = []
    while len(out) < n:
        if d.weekday() < 5: out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out

def test_ruhig():
    r = u.calm({"2026-12-29": 90, "2026-12-30": 100, "2027-01-04": 110}); assert r["value"] == 110 and len(r["trades"]) == 1
def test_vor_start(): assert u.calm({"2026-12-29": 90})["value"] == 100 and u.bold({}, {})["value"] == 100
def test_signal_nur_wochenende():
    d = days("2026-01-01", 300); s = u.signals({x: 100 + i for i, x in enumerate(d)}); assert all(v[0] for v in s.values())
    assert all(dt.date.fromisoformat(k).weekday() == 4 for k in s)
def test_riskant_kein_blick_in_zukunft():
    lev = {"2026-12-30": 100, "2026-12-31": 100, "2027-01-04": 50, "2027-01-08": 50, "2027-01-11": 40, "2027-01-12": 20}
    r = u.bold(lev, {"2026-12-23": [True, 0, 0], "2027-01-08": [False, 0, 0]})
    assert [t["d"] for t in r["trades"]] == ["2027-01-11", "2026-12-30"] and abs(r["value"] - (99 * .4 - 1)) < .01
