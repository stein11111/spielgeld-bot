# Spielgeld-Bot
Daytrading-Bot: handelt automatisch mit 100 $ Spielgeld im Alpaca-Paper-Konto. Die Adresse für echtes Geld ist nicht eingebaut.

- `bot/strategy.py`: Handelsregeln und Budget
- `bot/bot.py`: Bot, läuft werktags etwa alle 10 Minuten über GitHub Actions
- `backtest.py`: Test mit alten Kursen
- `docs/`: iPhone-Anzeige

Schlüssel gehören nur in die Repository-Secrets `ALPACA_KEY_ID` und `ALPACA_SECRET_KEY`.
