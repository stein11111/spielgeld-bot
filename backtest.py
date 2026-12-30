"""Testet die Regeln an alten Kursen (Yahoo, inkl. Dividenden). Kauf/Verkauf zur nächsten Eröffnung."""
import json, sys, datetime as dt
import pandas as pd, requests
sys.path.insert(0, "bot")
from strategy import *
COST = 0.0005  # 0,05 % je Order für Spread

def load(sym):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
        params={"period1": 1104537600, "period2": 1798502400, "interval": "1d"},
        headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status(); c = r.json()["chart"]["result"][0]
    q = c["indicators"]["quote"][0]; adj = c["indicators"]["adjclose"][0]["adjclose"]
    d = pd.DataFrame({"o": q["open"], "c": q["close"], "a": adj},
        index=pd.to_datetime(c["timestamp"], unit="s").normalize()).dropna()
    d["o"] *= d.a / d.c
    return d[["o", "a"]].rename(columns={"a": "c"})

def run(data, start, end=None):
    C = pd.DataFrame({s: d.c for s, d in data.items()}).dropna()
    O = pd.DataFrame({s: d.o for s, d in data.items()}).reindex(C.index)
    days = C.index; cash = BUDGET; pos = {}; eq = []; trades = []; todo = None
    for i, day in enumerate(days):
        if day < pd.Timestamp(start) or (end and day > pd.Timestamp(end)): continue
        o = O.iloc[i]; c = C.iloc[i]
        if todo:
            for s in todo["sell"]:
                p = pos.pop(s); px = o[s] * (1 - COST); cash += p["q"] * px
                trades.append(px / p["entry"] - 1)
            total = cash + sum(p["q"] * o[s] for s, p in pos.items())
            for s in todo["buy"]:
                amt = min(total / SLOTS, cash)
                if amt < MIN_ORDER: continue
                px = o[s] * (1 + COST); pos[s] = {"q": amt / px, "entry": px, "peak": px}; cash -= amt
        for s, p in pos.items(): p["peak"] = max(p["peak"], c[s])
        eq.append((day, cash + sum(p["q"] * c[s] for s, p in pos.items())))
        sell = {s for s, p in pos.items() if stop_hit(c[s], p["peak"])}; buy = []
        weekend = i + 1 < len(days) and days[i + 1].isocalendar()[1] != day.isocalendar()[1]
        if weekend:
            want = pick({s: C[s].iloc[max(0, i - 260):i + 1].tolist() for s in C})
            sell |= {s for s in pos if s not in want}
            buy = [s for s in want if s not in pos and s not in sell]
        todo = {"sell": sorted(sell), "buy": buy} if sell or buy else None
    e = pd.Series(dict(eq)); b = C.SPY.reindex(e.index); return e, b / b.iloc[0] * BUDGET, trades

def stats(e):
    y = (e.index[-1] - e.index[0]).days / 365.25
    return dict(end=round(e.iloc[-1], 2), pa=round(((e.iloc[-1] / e.iloc[0]) ** (1 / y) - 1) * 100, 1),
                dd=round((e / e.cummax() - 1).min() * 100, 1))

if __name__ == "__main__":
    data = {s: load(s) for s in UNIVERSE}; out = {}
    for name, a, z in [("gesamt", "2007-01-01", None), ("2007-2016", "2007-01-01", "2016-12-31"), ("seit 2017", "2017-01-01", None), ("letzte 12 Monate", "2026-01-01", None)]:
        e, b, t = run(data, a, z)
        out[name] = dict(von=str(e.index[0].date()), bis=str(e.index[-1].date()), bot=stats(e), spy=stats(b), trades=len(t),
                         trefferquote=round(100 * sum(x > 0 for x in t) / max(1, len(t))))
        if name == "gesamt":
            m = pd.DataFrame({"bot": e, "spy": b}).resample("ME").last().round(1)
            curve = [[str(k.date()), r.bot, r.spy] for k, r in m.iterrows()]
        print(name, json.dumps(out[name]))
    json.dump({"zeitraeume": out, "kurve": curve}, open("docs/backtest.json", "w"))
