"""Rechnet die zwei Spielgeld-Bots neu und schreibt docs/data.json. Handelt nirgends, kein Konto, keine Schluessel."""
import json, sys, time, datetime as dt
from pathlib import Path
import requests
START, BUDGET, FEE = "2026-12-30", 100.0, 1.0
WORLD, LEV, INDEX = "EUNL.DE", "DBPG.DE", "^GSPC"
FILE = Path(__file__).parent / "docs" / "data.json"


def closes(sym):
    for n in range(4):
        r = requests.get(f"https://query{1 + n % 2}.finance.yahoo.com/v8/finance/chart/{sym}", timeout=40,
                         params={"range": "2y", "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"})
        if r.ok: break
        time.sleep(5 * (n + 1))
    r.raise_for_status(); c = r.json()["chart"]["result"][0]
    off = c["meta"].get("gmtoffset", 0); q = c["indicators"]["quote"][0]["close"]
    return {dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date().isoformat(): p for t, p in zip(c["timestamp"], q) if p}


def signals(ix):
    """Wochenentscheidung: {letzter Handelstag der Woche: Index ueber 200-Tage-Linie?}"""
    d = sorted(ix); out = {}
    for i in range(199, len(d)):
        week = dt.date.fromisoformat(d[i]).isocalendar()[:2]
        last = i + 1 < len(d) and dt.date.fromisoformat(d[i + 1]).isocalendar()[:2] != week
        if last or (i + 1 == len(d) and dt.date.fromisoformat(d[i]).weekday() == 4):
            ma = sum(ix[x] for x in d[i - 199:i + 1]) / 200; out[d[i]] = [ix[d[i]] > ma, ix[d[i]], ma]
    return out


def calm(world):
    days = [d for d in sorted(world) if d >= START]
    if not days: return {"value": BUDGET, "trades": [], "history": [], "holds": False}
    q = BUDGET / world[days[0]]
    return {"value": round(q * world[days[-1]], 2), "holds": True, "history": [[d, round(q * world[d], 2)] for d in days],
            "trades": [{"d": days[0], "side": "Gekauft", "amount": BUDGET, "why": "Start: einmal kaufen und halten"}]}


def bold(lev, sig):
    cash, q, trades, hist = BUDGET, 0.0, [], []
    for d in [x for x in sorted(lev) if x >= START]:
        known = [s for s in sorted(sig) if s < d]            # nur Signale von vorher, Kauf am Tag danach
        want = sig[known[-1]][0] if known else False
        if want and not q:
            trades.append({"d": d, "side": "Gekauft", "amount": round(cash, 2), "why": "S&P 500 über der 200-Tage-Linie"}); q = (cash - FEE) / lev[d]; cash = 0
        elif not want and q:
            cash = q * lev[d] - FEE; trades.append({"d": d, "side": "Verkauft", "amount": round(q * lev[d], 2), "why": "S&P 500 unter der 200-Tage-Linie"}); q = 0
        hist.append([d, round(cash + q * lev[d], 2)])
    return {"value": hist[-1][1] if hist else BUDGET, "trades": trades[::-1], "history": hist, "holds": q > 0}


def main():
    try: w, l, ix = closes(WORLD), closes(LEV), closes(INDEX)
    except Exception as e: print("Kurse nicht erreichbar, alter Stand bleibt:", e); return 0
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    sig = signals(ix); last = sig[max(sig)]
    out = {"v": 3, "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "start": START, "budget": BUDGET,
           "calm": calm(w), "bold": bold(l, sig), "signal": {"on": bool(last[0]), "day": max(sig), "gap": round((last[1] / last[2] - 1) * 100, 1)},
           "world": {d: round(p, 2) for d, p in w.items() if d >= "2026-12-01"}}
    FILE.write_text(json.dumps(out, ensure_ascii=False)); print(out["updated"], out["calm"]["value"], out["bold"]["value"], out["signal"]); return 0


if __name__ == "__main__": sys.exit(main())
