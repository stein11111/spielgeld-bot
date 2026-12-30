"""Handelsregeln. Wird vom Bot UND vom Backtest benutzt, damit beide dasselbe tun."""
UNIVERSE = {
    "SPY": "USA Top 500", "QQQ": "Nasdaq 100", "IWM": "USA kleine Firmen",
    "EFA": "Industrieländer", "EEM": "Schwellenländer", "TLT": "US-Staatsanleihen",
    "GLD": "Gold", "XLE": "Energie", "XLK": "Technologie", "XLV": "Gesundheit",
}
BUDGET = 100.0        # Startgeld in Dollar (Spielgeld)
SLOTS = 3             # höchstens 3 Positionen gleichzeitig
MOMENTUM_DAYS = 126   # ca. 6 Monate
TREND_DAYS = 200      # 200-Tage-Linie
STOP = 0.10           # raus, wenn 10 % unter dem Höchststand seit Kauf
MIN_ORDER = 1.0       # Alpaca-Minimum für Bruchteile


def score(closes):
    """6-Monats-Rendite, oder None wenn kein Aufwärtstrend (oder zu wenig Daten)."""
    if len(closes) < TREND_DAYS:
        return None
    last = closes[-1]
    momentum = last / closes[-1 - MOMENTUM_DAYS] - 1
    if momentum <= 0 or last <= sum(closes[-TREND_DAYS:]) / TREND_DAYS:
        return None
    return momentum


def pick(history):
    """history: {symbol: [schlusskurse]} -> die stärksten Symbole, beste zuerst."""
    s = {k: score(v) for k, v in history.items()}
    return sorted((k for k in s if s[k] is not None), key=lambda k: -s[k])[:SLOTS]


def stop_hit(price, peak):
    return price <= peak * (1 - STOP)
