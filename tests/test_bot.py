import sys, datetime as dt, uuid
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent / "bot"))
import bot
NY = bot.NY
HOT = {"NVDA": .06, "TSLA": .05, "AMD": .04, "KO": .03}


class Fake:
    """Kleiner Alpaca-Nachbau: Anteile einer offenen Notbremse sind wie beim Broker gesperrt."""
    def __init__(self): self.t = dt.datetime(2027, 1, 6, 10, 35, tzinfo=NY); self.o = {}; self.pos = {}; self.mv = {}; self.posts = 0; self.nostop = False; self.half = False
    def px(self, k): return 100 * (1 + HOT.get(k, 0)) * self.mv.get(k, 1)
    def fill(self, o, p):
        q = o["q"] or o["n"] / p; o.update(status="filled", filled_qty=str(q), filled_avg_price=str(p))
        self.pos[o["sym"]] = self.pos.get(o["sym"], 0) + (q if o["side"] == "buy" else -q)
        assert self.pos[o["sym"]] > -1e-9, "Leerverkauf!"
    def tick(self):
        for o in self.o.values():
            if o["status"] == "new" and self.px(o["sym"]) <= o["stop"]: self.fill(o, o["stop"])
    def __call__(self, m, url, params=None, json=None):
        if "alpaca.markets/v2/orders" in url: assert url.startswith("https://paper-api.")
        if url.endswith("/clock"):
            c = self.t.replace(hour=16, minute=0); return {"is_open": 570 <= self.t.hour * 60 + self.t.minute < 960, "next_open": "2027-01-07T09:30:00-05:00", "next_close": c.isoformat()}
        if url.endswith("/bars"):
            out = {}
            for k in bot.UNIVERSE:
                L = out[k] = []
                for d in range(33, -1, -1):
                    day = self.t - dt.timedelta(days=d)
                    if day.weekday() > 4: continue
                    for i in range(13):
                        x = day.replace(hour=9, minute=30, second=0) + dt.timedelta(minutes=30 * i)
                        if x > self.t: break
                        g = HOT.get(k, 0) if d == 0 else 0; o = 100 * (1 + g * min(i, 1) ); c = 100 * (1 + g)
                        L.append({"t": x.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": 100 if i == 0 else o, "h": c, "l": 99.9 if i == 0 else c, "c": c, "v": 300 if g else 100})
            return {"bars": out, "next_page_token": None}
        if url.endswith("/latest"): return {"trades": {k: {"p": self.px(k)} for k in params["symbols"].split(",")}}
        if url.endswith("/positions"): return [{"symbol": k, "qty": str(v)} for k, v in self.pos.items() if v > 1e-9]
        if m == "DELETE":
            o = next(o for o in self.o.values() if o["id"] == url.split("/")[-1])
            if o["status"] != "new": raise bot.ApiError(422, "not cancelable")
            o["status"] = "canceled"; return {}
        if m == "POST":
            cid = json["client_order_id"]
            if cid in self.o: raise bot.ApiError(422, "client_order_id must be unique")
            if json["type"] == "stop" and self.nostop: raise bot.ApiError(422, "stop not supported")
            sym = json["symbol"]
            if json["side"] == "sell":
                held = sum(o["q"] for o in self.o.values() if o["sym"] == sym and o["status"] == "new")
                if float(json["qty"]) > self.pos.get(sym, 0) - held + 1e-9: raise bot.ApiError(403, "insufficient qty available")
            self.posts += 1
            o = self.o[cid] = {"id": str(uuid.uuid4()), "sym": sym, "side": json["side"], "q": float(json.get("qty", 0)), "n": float(json.get("notional", 0)), "status": "new", "filled_qty": "0", "filled_avg_price": None, "stop": float(json.get("stop_price", 0))}
            if json["type"] == "market": self.fill(o, self.px(sym))
            return {}
        return self.o[params["client_order_id"]]


@pytest.fixture
def f(tmp_path, monkeypatch):
    f = Fake(); f.slept = 0
    def sleep(x): f.slept += x; f.t += dt.timedelta(seconds=x)
    monkeypatch.setattr(bot, "FILE", tmp_path / "d.json"); monkeypatch.setattr(bot, "call", f); monkeypatch.setattr(bot, "now", lambda: f.t)
    monkeypatch.setattr(bot, "WAIT", 0); monkeypatch.setattr(bot.time, "sleep", sleep)
    monkeypatch.setenv("ALPACA_KEY_ID", "x"); monkeypatch.setenv("ALPACA_SECRET_KEY", "y"); return f

def go(f, h, m, code=0):
    f.t = f.t.replace(hour=h, minute=m, second=0); f.tick(); assert bot.main() == code; return bot.load()

def test_ganzer_tag(f):
    s = go(f, 10, 5); assert not s["positions"] and s["scan"][0]["sym"] == "NVDA"     # vor 10:30 nur suchen
    s = go(f, 10, 35); assert set(s["positions"]) == {"NVDA", "TSLA", "AMD"}
    assert sum(h["cost"] for h in s["positions"].values()) <= 100 and s["cash"] >= 0 and f.posts == 6
    s = go(f, 10, 45); assert f.posts == 6                                             # keine Doppelkäufe
    f.mv["NVDA"] = 1.03; f.mv["TSLA"] = .97
    s = go(f, 11, 5); assert "TSLA" not in s["positions"] and s["trades"][1]["why"].startswith("Notbremse")
    assert "KO" in s["positions"]                                                      # freier Platz wird neu besetzt
    s = go(f, 15, 33); assert not s["positions"] and not s["pending"] and max(f.pos.values()) < 1e-6
    assert s["equity"] == pytest.approx(s["cash"], abs=.01) == pytest.approx(100 + 1 - .667, abs=.03)
    n = f.posts; s = go(f, 15, 45); assert f.posts == n and s["today"] == pytest.approx(.33, abs=.03)

def test_kauft_nachmittags_nichts(f): s = go(f, 14, 0); assert not s["positions"] and s["scan"]
def test_markt_zu(f): s = go(f, 17, 0); assert f.posts == 0 and s["history"] == []

def test_wartet_auf_tagesende(f):
    go(f, 12, 0); s = go(f, 15, 10); assert not s["positions"] and 1100 < f.slept < 1300

def test_rest_vom_vortag(f):
    go(f, 12, 0)
    for o in f.o.values():
        if o["status"] == "new": o["status"] = "expired"
    f.t += dt.timedelta(days=1); s = go(f, 9, 35); assert not s["positions"] and s["trades"][0]["why"] == "Rest vom Vortag"

def test_datenverlust_kauft_nicht_doppelt(f):
    go(f, 10, 35); bot.FILE.unlink(); s = go(f, 10, 45)
    assert sum(1 for o in f.o.values() if o["side"] == "buy") == 3 and len(s["positions"]) == 3

def test_ohne_broker_notbremse(f):
    f.nostop = True; go(f, 10, 35); f.mv["AMD"] = .9; s = go(f, 10, 45); assert "AMD" not in s["positions"]

def test_kurs_weggelaufen(f): f.mv = {k: 1.03 for k in HOT}; s = go(f, 10, 35); assert not s["positions"]
def test_von_hand_verkauft(f):
    go(f, 12, 0)
    for o in f.o.values():
        if o["status"] == "new": o["status"] = "canceled"
    f.pos.clear(); s = go(f, 14, 0); assert not s["positions"] and s["cash"] == pytest.approx(100, abs=.02)
def test_ohne_schluessel(f, monkeypatch): monkeypatch.delenv("ALPACA_KEY_ID"); assert go(f, 10, 35)["status"] == "wartet"
def test_falsche_schluessel(f, monkeypatch):
    def bad(*a, **k): raise bot.ApiError(401, "unauthorized")
    monkeypatch.setattr(bot, "call", bad); assert "Schlüssel" in go(f, 10, 35, 1)["note"]
