"""Daytrading-Bot mit Spielgeld: nur Alpaca-Paper-Konto, nur mit seinem kleinen Budget."""
import json, math, os, sys, time, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
sys.path.insert(0, str(Path(__file__).parent))
from strategy import *

TRADE = "https://paper-api.alpaca.markets"   # fest: nur Demokonto, kein Schalter für echtes Geld
DATA = "https://data.alpaca.markets"
FILE = Path(__file__).parent.parent / "docs" / "data.json"
NY = ZoneInfo("America/New_York")
DONE = {"filled", "canceled", "expired", "rejected", "replaced", "done_for_day"}
WAIT = 45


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
        return r.json() if r.content else {}


def now(): return dt.datetime.now(NY)


def fresh():
    return {"mode": "daytrading", "budget": BUDGET, "cash": BUDGET, "positions": {}, "pending": {}, "trades": [],
            "history": [], "day": None, "used": [], "scan": [], "spy_start": None, "started": None, "status": "wartet", "note": ""}


def load():
    old = json.loads(FILE.read_text()) if FILE.exists() else {}
    return {**fresh(), **old} if old.get("mode") == "daytrading" else fresh()


def save(s):
    s["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    s["trades"] = s["trades"][:200]
    FILE.write_text(json.dumps(s, ensure_ascii=False, indent=1))


# ---------- Kassenbuch und Orders ----------
def book(s, cid):
    """Übernimmt neue Ausführungen einer Order. True = Order ist abgeschlossen."""
    p = s["pending"][cid]
    try:
        o = call("GET", TRADE + "/v2/orders:by_client_order_id", params={"client_order_id": cid})
    except ApiError as e:
        if e.code != 404: raise
        del s["pending"][cid]; return True       # Order kam nie an
    p["id"] = o.get("id")
    qty = float(o["filled_qty"] or 0); val = qty * float(o["filled_avg_price"] or 0)
    dq, dv = qty - p["qty"], val - p["val"]
    p["qty"], p["val"] = qty, val
    if dq > 1e-9:
        sym, gain = p["sym"], None
        if p["side"] == "buy":
            s["cash"] -= dv
            h = s["positions"].setdefault(sym, {"qty": 0, "cost": 0, "day": now().date().isoformat()})
            h["qty"] += dq; h["cost"] += dv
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


def book_all(s):
    for cid in list(s["pending"]): book(s, cid)


def order(s, side, sym, why, tag="", rest=False, **extra):
    cid = f"day-{now().date()}-{side}{tag}-{sym}"      # gleiche ID = nie doppelt, auch nach einem Absturz
    s["pending"][cid] = {"side": side, "sym": sym, "qty": 0, "val": 0, "why": why, "rest": rest}
    save(s)
    body = {"symbol": sym, "side": side, "type": "market", "time_in_force": "day", "client_order_id": cid, **extra}
    try:
        call("POST", TRADE + "/v2/orders", json=body)
    except ApiError as e:
        if "client_order_id" not in str(e):
            del s["pending"][cid]; raise


def settle(s, cids=None):
    """Wartet auf normale Orders (oder bestimmte). Ruhende Notbremsen zählen nicht mit."""
    end = time.time() + WAIT
    while True:
        book_all(s)
        left = [c for c, p in s["pending"].items() if (c in cids if cids is not None else not p["rest"])]
        if not left or time.time() > end: return not left
        time.sleep(2)


def amount(q): return f"{math.floor(q * 1e9) / 1e9:.9f}"


def sell(s, sym, why):
    """Erst die Notbremse beim Broker löschen (sie blockiert die Anteile), dann verkaufen."""
    stops = [c for c, p in s["pending"].items() if p["rest"] and p["sym"] == sym]
    for c in stops:
        if not s["pending"][c].get("id"): book(s, c)
        if c in s["pending"]:
            try: call("DELETE", f"{TRADE}/v2/orders/{s['pending'][c]['id']}")
            except ApiError as e:
                if e.code not in (404, 422): raise   # schon ausgeführt
    if not settle(s, stops) or sym not in s["positions"]: return
    n = sum(1 for t in s["trades"] if t["sym"] == sym and t["side"] == "sell")
    order(s, "sell", sym, why, tag=f"-m{n}", qty=amount(s["positions"][sym]["qty"]))


def protect(s):
    """Jede Aktie bekommt eine Notbremse, die direkt beim Broker liegt."""
    for sym, h in s["positions"].items():
        if any(p["sym"] == sym for p in s["pending"].values()) or h.get("nostop"): continue
        h["stop"] = round(h["cost"] / h["qty"] * (1 - STOP), 2)
        try:
            order(s, "sell", sym, "Notbremse: 2 % unter Kaufpreis", tag=f"-stop{len(s['trades'])}", rest=True,
                  type="stop", stop_price=f"{h['stop']:.2f}", qty=amount(h["qty"]))
        except ApiError as e:
            h["nostop"] = True; print("Notbremse nicht angenommen, Bot prüft selbst:", sym, e)


def sync(s):
    """Hat das Demokonto weniger Anteile als das Kassenbuch (z. B. von Hand verkauft), gilt das Konto."""
    for last in (False, True):
        real = {p["symbol"]: float(p["qty"]) for p in call("GET", TRADE + "/v2/positions")}
        off = [k for k, h in s["positions"].items() if real.get(k, 0) < h["qty"] - 1e-6]
        if not off: return
        if not last: book_all(s); continue        # vielleicht hat gerade nur die Notbremse verkauft
        for sym in off:
            h = s["positions"][sym]; have = real.get(sym, 0)
            s["cash"] += (h["qty"] - have) / h["qty"] * h["cost"]
            s["note"] = f"{sym}: Bestand im Demokonto wurde von außen geändert, Kassenbuch angepasst."
            if have < 1e-6: del s["positions"][sym]
            else: h["cost"] *= have / h["qty"]; h["qty"] = have


# ---------- Kurse und Suche ----------
def latest(syms):
    r = call("GET", DATA + "/v2/stocks/trades/latest", params={"symbols": ",".join(syms), "feed": "iex"})
    return {k: v["p"] for k, v in r["trades"].items()}


def candles(t):
    """{symbol: {tag: {minute: kerze}}} mit fertigen 30-Minuten-Kerzen der letzten gut 20 Handelstage."""
    out, token = {k: {} for k in UNIVERSE}, None
    while True:
        p = {"symbols": ",".join(UNIVERSE), "timeframe": "30Min", "start": (t.date() - dt.timedelta(days=33)).isoformat(),
             "adjustment": "split", "feed": "iex", "limit": 10000}
        if token: p["page_token"] = token
        r = call("GET", DATA + "/v2/stocks/bars", params=p)
        for k, bars in (r.get("bars") or {}).items():
            for b in bars:
                x = dt.datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY)
                m = x.hour * 60 + x.minute - 570
                if 0 <= m < 390 and x + dt.timedelta(minutes=30) <= t:
                    out[k].setdefault(x.date().isoformat(), {})[m] = (b["o"], b["h"], b["l"], b["c"], b["v"])
        token = r.get("next_page_token")
        if not token: return out


def scan(t):
    today = t.date().isoformat(); hits = []
    for sym, by_day in candles(t).items():
        bars = by_day.pop(today, {}); old = [by_day[d] for d in sorted(by_day)][-20:]
        if 0 not in bars or len(old) < 15: continue
        upto = max(bars)
        normal = sum(sum(b[4] for m, b in d.items() if m <= upto) for d in old) / len(old)
        r = signal([bars[m] for m in sorted(bars)], old[-1][max(old[-1])][3], normal)
        if r: hits.append({"sym": sym, "name": UNIVERSE[sym], "gain": round(r[0] * 100, 1), "vol": round(r[1], 1),
                           "ok": r[2], "price": bars[upto][3]})
    return sorted(hits, key=lambda x: -x["gain"])


def trade(s, t, opened, left):
    today = t.date().isoformat()
    if s["day"] != today: s["day"], s["used"], s["scan"] = today, [], []
    for sym, h in list(s["positions"].items()):     # Reste von gestern, falls der Verkauf ausfiel
        if h["day"] != today: sell(s, sym, "Rest vom Vortag")
    if left <= SELL_BEFORE:
        for sym in list(s["positions"]): sell(s, sym, "Tagesende: alles verkauft")
        settle(s); return
    weak = [k for k, h in s["positions"].items() if h.get("nostop")]
    if weak:
        px = latest(weak)
        for k in weak:
            if px.get(k, 1e9) <= s["positions"][k]["stop"]: sell(s, k, "Notbremse: 2 % unter Kaufpreis")
    if not settle(s): return
    if opened >= 30:
        hits = scan(t); s["scan"] = hits[:8]
        free = SLOTS - len(s["positions"])
        good = [x for x in hits if x["ok"] and x["sym"] not in s["used"] and x["sym"] not in s["positions"]]
        if BUY_FROM <= opened <= BUY_UNTIL and free > 0 and good:
            px = latest([x["sym"] for x in good] + list(s["positions"]))
            total = s["cash"] + sum(h["qty"] * px.get(k, h["cost"] / h["qty"]) for k, h in s["positions"].items())
            cash = s["cash"]
            for x in good:
                p = px.get(x["sym"]); amt = math.floor(min(total / SLOTS, cash) * 100) / 100
                if not free or amt < MIN_ORDER: break
                if not p or abs(p / x["price"] - 1) > 0.01: continue     # Kurs ist schon weggelaufen
                order(s, "buy", x["sym"], f"Ausbruch: {x['gain']:.1f} % im Plus, {x['vol']:.1f}-mal so viel Handel".replace(".", ","), notional=f"{amt:.2f}")
                s["used"].append(x["sym"]); cash -= amt; free -= 1
            settle(s)
    if not any(p["side"] == "buy" for p in s["pending"].values()): protect(s)


def value(s, today):
    px = latest([*s["positions"], "SPY"]); total = s["cash"]
    for k, h in s["positions"].items():
        h["price"] = px.get(k, h["cost"] / h["qty"]); h["value"] = round(h["qty"] * h["price"], 2); total += h["qty"] * h["price"]
    if s["started"]:
        s["spy_start"] = s["spy_start"] or px["SPY"]
        row = [today, round(total, 2), round(s["budget"] * px["SPY"] / s["spy_start"], 2)]
        if s["status"] != "geschlossen" or not s["history"]:
            s["history"] = [x for x in s["history"] if x[0] != today] + [row]
        before = [x for x in s["history"] if x[0] < today]
        s["today"] = round(total - (before[-1][1] if before else s["budget"]), 2) if s["history"][-1][0] == today else 0
    s["equity"] = round(total, 2)


def main():
    s = load()
    if not (os.environ.get("ALPACA_KEY_ID") and os.environ.get("ALPACA_SECRET_KEY")):
        s["status"], s["note"] = "wartet", "Die Demo-Schlüssel fehlen noch."; save(s); print(s["note"]); return 0
    login = False
    try:
        s["note"] = ""
        clock = call("GET", TRADE + "/v2/clock"); s["next_open"] = clock["next_open"]; login = True
        left = lambda: (dt.datetime.fromisoformat(clock["next_close"]) - now()).total_seconds() / 60
        book_all(s); s["status"] = "offen" if clock["is_open"] else "geschlossen"
        if clock["is_open"]:
            t = now(); s["started"] = s["started"] or t.date().isoformat()
            sync(s); trade(s, t, t.hour * 60 + t.minute - 570, left())
            if s["positions"] and SELL_BEFORE < left() <= SELL_BEFORE + 30:
                value(s, t.date().isoformat()); save(s)
                time.sleep(max(0, (left() - SELL_BEFORE) * 60 + 5))   # GitHub startet oft verspätet, darum hier warten
                book_all(s); trade(s, now(), 390, SELL_BEFORE)
        value(s, now().date().isoformat()); code = 0
    except Exception as e:
        s["status"] = "fehler"; code = 1
        s["note"] = ("Alpaca lehnt die Schlüssel ab. Bitte neue Schlüssel aus dem Paper-Konto eintragen."
                     if isinstance(e, ApiError) and e.code in (401, 403) and not login else str(e)[:200])
        print("FEHLER:", s["note"])
    s["names"] = {k: UNIVERSE.get(k, k) for k in {*s["positions"], *(t["sym"] for t in s["trades"])}}
    save(s); print(s["status"], s.get("equity"), list(s["positions"])); return code


if __name__ == "__main__":
    sys.exit(main())
