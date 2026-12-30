"""Testet die Regeln an Stundenkursen der letzten knapp 3 Jahre (Yahoo). Kosten: 0,05 % je Order."""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests
sys.path.insert(0, "bot")
from strategy import *
COST = 0.0005

def load(sym):
    for n in range(4):
        r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params={"range": "730d", "interval": "1h"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
        if r.ok: break
        time.sleep(2 + 3 * n)
    c = r.json()["chart"]["result"][0]; q = c["indicators"]["quote"][0]
    d = pd.DataFrame({k: q[k] for k in ("open", "high", "low", "close", "volume")},
        index=pd.to_datetime(c["timestamp"], unit="s", utc=True).tz_convert("America/New_York")).dropna()
    d = d[(d.index.minute == 30) & (d.index.hour < 16)]
    return {day: [tuple(x) for x in g.to_numpy()] for day, g in d.groupby(d.index.date)}

def run(data, days):
    eq, curve, trades = BUDGET, [], []
    for t in range(21, len(days)):
        day, pos, used, pnl = days[t], {}, set(), 0
        B = {s: d[day] for s, d in data.items() if len(d.get(day, [])) == 7}
        def close(s, px):
            nonlocal pnl
            r = px * (1 - COST) / pos.pop(s) - 1; pnl += r / SLOTS; trades.append(r)
        for h in range(1, 6):
            if h <= 3 and len(pos) < SLOTS:
                sig = []
                for s, b in B.items():
                    old = [data[s].get(x) for x in days[t - 20:t]]
                    if s in used or not all(o and len(o) == 7 for o in old): continue
                    r = signal(b[:h], old[-1][-1][3], sum(sum(x[4] for x in o[:h]) for o in old) / 20)
                    if r and r[2]: sig.append((r[0], s))
                for _, s in sorted(sig, reverse=True)[:SLOTS - len(pos)]:
                    pos[s] = B[s][h][0] * (1 + COST); used.add(s)
            for s in list(pos):
                stop = pos[s] * (1 - STOP)
                if B[s][h][2] <= stop: close(s, min(stop, B[s][h][0]))
        for s in list(pos): close(s, B[s][6][0])
        eq *= 1 + pnl; curve.append((str(day), round(eq, 2)))
    return curve, trades

if __name__ == "__main__":
    with ThreadPoolExecutor(6) as p: raw = dict(zip([*UNIVERSE, "SPY"], p.map(load, [*UNIVERSE, "SPY"])))
    spy = raw.pop("SPY"); days = sorted(d for d, b in spy.items() if len(b) == 7)
    curve, tr = run(raw, days); base = spy[days[20]][-1][3]
    rows = [[d, e, round(BUDGET * spy[pd.Timestamp(d).date()][-1][3] / base, 2)] for d, e in curve]
    dd = lambda k: round(100 * min(r[k] / max(x[k] for x in rows[:i + 1]) - 1 for i, r in enumerate(rows)), 1)
    out = {"von": rows[0][0], "bis": rows[-1][0], "bot": rows[-1][1], "spy": rows[-1][2], "bot_dd": dd(1), "spy_dd": dd(2),
           "trades": len(tr), "treffer": round(100 * sum(x > 0 for x in tr) / len(tr)), "varianten": 16, "varianten_plus": 0,
           "aktien": len(raw), "kurve": rows[::5] + [rows[-1]]}
    print({k: v for k, v in out.items() if k != "kurve"}); json.dump(out, open("docs/backtest.json", "w"))
