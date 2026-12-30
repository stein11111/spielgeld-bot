import sys, datetime as dt, json
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent / "bot"))
import bot
from strategy import UNIVERSE


class Fake:
    def __init__(self, trend):
        self.px = {k: 100 * (1 + trend[k]) for k in UNIVERSE}; self.trend = trend
        self.orders = {}; self.pos = {}; self.posts = 0; self.open = True; self.partial = False; self.drop = {}
    def __call__(self, m, url, params=None, json=None):
        if "/v2/clock" in url: return {"is_open": self.open, "next_open": "2027-01-04T09:30:00-05:00"}
        if url.endswith("/bars"):
            today = dt.datetime.now(bot.ZoneInfo('America/New_York')).date(); out = {}
            for k in UNIVERSE:
                n = 300; out[k] = [{"t": (today - dt.timedelta(days=n - i)).isoformat() + "T05:00:00Z",
                    "c": 100 * (1 + self.trend[k] * i / (n - 1)) * (self.drop.get(k, 1) if i == n - 1 else 1)} for i in range(n)]
            return {"bars": out, "next_page_token": None}
        if url.endswith("/latest"): return {"trades": {k: {"p": v} for k, v in self.px.items()}}
        if url.endswith("/positions"): return [{"symbol": k, "qty": str(v)} for k, v in self.pos.items() if v > 1e-9]
        if m == "POST":
            assert url.startswith("https://paper-api.alpaca.markets")
            cid = json["client_order_id"]
            if cid in self.orders: raise bot.ApiError(422, "client_order_id must be unique")
            self.posts += 1; p = self.px[json["symbol"]]
            q = float(json["qty"]) if "qty" in json else float(json["notional"]) / p
            st = "filled"
            if self.partial: q, st = q / 2, "partially_filled"
            self.pos[json["symbol"]] = self.pos.get(json["symbol"], 0) + (q if json["side"] == "buy" else -q)
            self.orders[cid] = {"status": st, "filled_qty": str(q), "filled_avg_price": str(p)}; return {}
        return self.orders[params["client_order_id"]]


@pytest.fixture
def env(tmp_path, monkeypatch):
    f = Fake({k: 0.05 * (i + 1) for i, k in enumerate(UNIVERSE)})
    monkeypatch.setattr(bot, "FILE", tmp_path / "d.json"); monkeypatch.setattr(bot, "call", f)
    monkeypatch.setattr(bot, "WAIT", 0); monkeypatch.setattr(bot.time, "sleep", lambda x: None)
    monkeypatch.setenv("ALPACA_KEY_ID", "x"); monkeypatch.setenv("ALPACA_SECRET_KEY", "y"); return f


def test_kauft_drei_und_bleibt_im_budget(env):
    assert bot.main() == 0; s = bot.load()
    assert set(s["positions"]) == {"XLV", "XLK", "XLE"}
    assert sum(h["cost"] for h in s["positions"].values()) <= 100 and s["cash"] >= 0
    assert s["equity"] == pytest.approx(100, abs=.02)
    n = env.posts; bot.main(); assert env.posts == n

def test_kein_doppelkauf_nach_datenverlust(env):
    bot.main(); n = env.posts; bot.FILE.unlink(); bot.main()
    assert env.posts == n and len(bot.load()["positions"]) == 3

def test_markt_zu(env):
    env.open = False; bot.main(); assert env.posts == 0 and bot.load()["history"] == []

def test_notbremse(env):
    bot.main(); s = bot.load(); s["checked"] = "x"; bot.save(s)
    env.orders.clear(); env.drop = {"XLV": .85}; env.px["XLV"] *= .85; bot.main(); s = bot.load()
    assert "XLV" not in s["positions"] and s["trades"][0]["gain"] < 0 and s["equity"] < 100

def test_teilausfuehrung(env):
    env.partial = True; bot.main(); s = bot.load(); assert s["pending"]; n = env.posts
    for o in env.orders.values(): o["filled_qty"] = str(float(o["filled_qty"]) * 2); o["status"] = "filled"
    for k in env.pos: env.pos[k] *= 2
    bot.main(); s = bot.load()
    assert not s["pending"] and env.posts == n and s["equity"] == pytest.approx(100, abs=.02)

def test_von_hand_verkauft(env):
    bot.main(); env.pos.clear(); s = bot.load(); bot.main(); assert bot.load()["positions"] == {} and bot.load()["cash"] == pytest.approx(100, abs=.02)

def test_kein_aufwaertstrend(env):
    env.trend = {k: -.2 for k in UNIVERSE}; bot.main(); assert env.posts == 0 and bot.load()["cash"] == 100

def test_ohne_schluessel(env, monkeypatch):
    monkeypatch.delenv("ALPACA_KEY_ID"); assert bot.main() == 0 and bot.load()["status"] == "wartet"

def test_falsche_schluessel(env, monkeypatch):
    def bad(*a, **k): raise bot.ApiError(401, "unauthorized")
    monkeypatch.setattr(bot, "call", bad); assert bot.main() == 1 and "Schlüssel" in bot.load()["note"]

def test_order_abgelehnt_ist_kein_schluesselfehler(env, monkeypatch):
    def no(m, url, **k):
        if m == "POST": raise bot.ApiError(403, "insufficient buying power")
        return env(m, url, **k)
    monkeypatch.setattr(bot, "call", no); assert bot.main() == 1
    s = bot.load(); assert "buying power" in s["note"] and s["cash"] == 100 and not s["pending"]
