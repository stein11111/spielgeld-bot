"""Spielgeld-Bot: handelt nur im Alpaca-Paper-Konto und nur mit seinem kleinen Budget."""
import json, math, os, sys, time, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
sys.path.insert(0, str(Path(__file__).parent))
from strategy import UNIVERSE, BUDGET, SLOTS, MIN_ORDER, pick, stop_hit

TRADE = "https://paper-api.alpaca.markets"   # fest: nur Demokonto, kein Schalter für echtes Geld
DATA = "https://data.alpaca.markets"
FILE = Path(__file__).parent.parent / "docs" / "data.json"
DONE = {"filled", "canceled", "expired", "rejected", "replaced", "done_for_day"}
WAIT = 60


class ApiError(Exception):
    def __init__(self, code, text):
        super().__init__(f"Alpaca {code}: {text[:200]}"); self.code = code


def call(method, url, **kw):
    head = {"APCA-API-KEY-ID": os.environ["ALPACA_KEY_ID"].strip(),
            "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"].strip()}
    for n in range(3):
        try:
            r = requests.request(method, url, headers=head, timeout=30, **kw)
        except requests.RequestException:
            if n == 2: raise
            time.sleep(3); continue
        if (r.status_code == 429 or r.status_code >= 500) and n < 2:
            time.sleep(3); continue
        if not r.ok: raise ApiError(r.status_code, r.text)
        return r.json()


def fresh():
    return {"budget": BUDGET, "cash": BUDGET, "positions": {}, "pending": {}, "trades": [], "history": [],
            "week": None, "checked": None, "spy_start": None, "started": None, "status": "wartet", "note": ""}


def load():
    return {**fresh(), **json.loads(FILE.read_text())} if FILE.exists() else fresh()


def save(s):
    s["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    s["names"] = UNIVERSE
    FILE.write_text(json.dumps(s, ensure_ascii=False, indent=1))


def closes(today):
    start = (dt.date.fromisoformat(today) - dt.timedelta(days=430)).isoformat()
    out, token = {k: [] for k in UNIVERSE}, None
    while True:
        p = {"symbols": ",".join(UNIVERSE), "timeframe": "1Day", "start": start,
             "adjustment": "all", "feed": "iex", "limit": 10000}
        if token: p["page_token"] = token
        r = call("GET", DATA + "/v2/stocks/bars", params=p)
        for k, bars in (r.get("bars") or {}).items():
            out[k] += [(b["t"][:10], b["c"]) for b in bars if b["t"][:10] < today]
        token = r.get("next_page_token")
        if not token: return out


def prices():
    r = call("GET", DATA + "/v2/stocks/trades/latest", params={"symbols": ",".join(UNIVERSE), "feed": "iex"})
    return {k: v["p"] for k, v in r["trades"].items()}


def book(s, cid):
    """Übernimmt neue Ausführungen einer Order ins Kassenbuch. True = Order ist fertig."""
    p = s["pending"][cid]
    try:
        o = call("GET", TRADE + "/v2/orders:by_client_order_id", params={"client_order_id": cid})
    except ApiError as e:
        if e.code != 404: raise
        del s["pending"][cid]; return True       # Order kam nie an
    qty = float(o["filled_qty"] or 0); val = qty * float(o["filled_avg_price"] or 0)
    dq, dv = qty - p["qty"], val - p["val"]
    p["qty"], p["val"] = qty, val
    if dq > 1e-9:
        sym, gain = p["sym"], None
        if p["side"] == "buy":
            s["cash"] -= dv
            h = s["positions"].setdefault(sym, {"qty": 0, "cost": 0, "peak": 0})
            h["qty"] += dq; h["cost"] += dv; h["peak"] = max(h["peak"], dv / dq)
        else:
            s["cash"] += dv; h = s["positions"][sym]
            part = h["cost"] * min(1, dq / h["qty"]); gain = round(dv - part, 2)
            h["qty"] -= dq; h["cost"] -= part
            if h["qty"] < 1e-6: del s["positions"][sym]
        s["trades"].insert(0, {"t": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "side": p["side"],
            "sym": sym, "amount": round(dv, 2), "price": round(dv / dq, 2), "gain": gain, "why": p["why"]})
    if o["status"] in DONE:
        del s["pending"][cid]; return True
    return False


def order(s, today, side, sym, why, **size):
    cid = f"spielgeld-{today}-{side}-{sym}"      # gleiche ID = nie doppelt, auch nach einem Absturz
    s["pending"][cid] = {"side": side, "sym": sym, "qty": 0, "val": 0, "why": why}
    save(s)
    body = {"symbol": sym, "side": side, "type": "market", "time_in_force": "day", "client_order_id": cid, **size}
    try:
        call("POST", TRADE + "/v2/orders", json=body)
    except ApiError as e:
        if "client_order_id" not in str(e):
            del s["pending"][cid]; raise


def settle(s):
    end = time.time() + WAIT
    while True:
        for cid in list(s["pending"]): book(s, cid)
        if not s["pending"] or time.time() > end: return not s["pending"]
        time.sleep(3)


def sync(s):
    """Hat das Demokonto weniger Anteile als das Kassenbuch (z. B. von Hand verkauft), gilt das Konto."""
    real = {p["symbol"]: float(p["qty"]) for p in call("GET", TRADE + "/v2/positions")}
    for sym, h in list(s["positions"].items()):
        have = real.get(sym, 0)
        if have < h["qty"] - 1e-6:
            sold = h["qty"] - have; s["cash"] += sold / h["qty"] * h["cost"]
            s["note"] = f"{sym}: Bestand im Demokonto wurde von außen geändert, Kassenbuch angepasst."
            if have < 1e-6: del s["positions"][sym]
            else: h["cost"] *= have / h["qty"]; h["qty"] = have


def decide(s, today):
    hist = closes(today); last_day = max(b[-1][0] for b in hist.values() if b)
    if s["checked"] == today: return
    c = {k: [x[1] for x in v] for k, v in hist.items()}
    if (dt.date.fromisoformat(today) - dt.date.fromisoformat(last_day)).days > 6:
        raise RuntimeError("Kursdaten sind veraltet, es wird nicht gehandelt.")
    sell = {}
    for sym, h in s["positions"].items():
        h["peak"] = max(h["peak"], c[sym][-1])
        if stop_hit(c[sym][-1], h["peak"]): sell[sym] = "Notbremse: 10 % unter Höchststand"
    y, w, _ = dt.date.fromisoformat(today).isocalendar(); week = f"{y}-{w}"; buy = []
    if s["week"] != week:
        want = pick(c)
        for sym in s["positions"]:
            if sym not in want: sell.setdefault(sym, "Nicht mehr unter den stärksten 3")
        buy = [k for k in want if k not in s["positions"]]
    for sym, why in sell.items():
        order(s, today, "sell", sym, why, qty=f"{math.floor(s['positions'][sym]['qty'] * 1e9) / 1e9:.9f}")
    if not settle(s): return
    if buy:
        px = prices(); total = s["cash"] + sum(h["qty"] * px[k] for k, h in s["positions"].items())
        free = s["cash"]
        for sym in buy:
            amt = math.floor(min(total / SLOTS, free) * 100) / 100
            if amt < MIN_ORDER: continue
            order(s, today, "buy", sym, "Unter den stärksten 3, Trend zeigt nach oben", notional=f"{amt:.2f}")
            free -= amt
        settle(s)
    s["week"], s["checked"] = week, today


def value(s, today):
    px = prices(); total = s["cash"]
    for k, h in s["positions"].items():
        h["price"] = px[k]; h["value"] = round(h["qty"] * px[k], 2); total += h["qty"] * px[k]
    if s["started"]:
        s["spy_start"] = s["spy_start"] or px["SPY"]
        row = [today, round(total, 2), round(s["budget"] * px["SPY"] / s["spy_start"], 2)]
        s["history"] = [x for x in s["history"] if x[0] != today] + [row]
    s["equity"] = round(total, 2)


def main():
    s = load()
    if not (os.environ.get("ALPACA_KEY_ID") and os.environ.get("ALPACA_SECRET_KEY")):
        s["status"], s["note"] = "wartet", "Die Demo-Schlüssel fehlen noch."; save(s); print(s["note"]); return 0
    login = False
    try:
        s["note"] = ""
        clock = call("GET", TRADE + "/v2/clock"); today = dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
        s["next_open"] = clock["next_open"]; login = True
        for cid in list(s["pending"]): book(s, cid)
        if clock["is_open"] and not s["pending"]:
            sync(s); s["started"] = s["started"] or today; decide(s, today)
        value(s, today)
        s["status"] = "offen" if clock["is_open"] else "geschlossen"; code = 0
    except Exception as e:
        s["status"] = "fehler"; code = 1
        s["note"] = ("Alpaca lehnt die Schlüssel ab. Bitte neue Schlüssel aus dem Paper-Konto eintragen."
                     if isinstance(e, ApiError) and e.code in (401, 403) and not login else str(e)[:200])
        print("FEHLER:", s["note"])
    save(s); print(s["status"], s.get("equity"), list(s["positions"])); return code


if __name__ == "__main__":
    sys.exit(main())
