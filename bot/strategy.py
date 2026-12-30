"""Daytrading-Regeln. Bot und Backtest benutzen dieselbe Funktion signal()."""
UNIVERSE = dict(p.split("=") for p in """AAPL=Apple|MSFT=Microsoft|NVDA=Nvidia|AMZN=Amazon|META=Meta|GOOGL=Alphabet (Google)|TSLA=Tesla|AVGO=Broadcom|AMD=AMD|NFLX=Netflix|CRM=Salesforce|ORCL=Oracle|ADBE=Adobe|INTC=Intel|QCOM=Qualcomm|MU=Micron|AMAT=Applied Materials|LRCX=Lam Research|TXN=Texas Instruments|CSCO=Cisco|IBM=IBM|PLTR=Palantir|UBER=Uber|SHOP=Shopify|COIN=Coinbase|HOOD=Robinhood|SNOW=Snowflake|CRWD=CrowdStrike|PANW=Palo Alto Networks|NOW=ServiceNow|PYPL=PayPal|ROKU=Roku|DKNG=DraftKings|RBLX=Roblox|ABNB=Airbnb|MRVL=Marvell|ARM=Arm|SMCI=Super Micro|DELL=Dell|JPM=JPMorgan|BAC=Bank of America|WFC=Wells Fargo|GS=Goldman Sachs|MS=Morgan Stanley|C=Citigroup|V=Visa|MA=Mastercard|AXP=American Express|BLK=BlackRock|UNH=UnitedHealth|LLY=Eli Lilly|JNJ=Johnson & Johnson|PFE=Pfizer|MRK=Merck|ABBV=AbbVie|WMT=Walmart|COST=Costco|TGT=Target|HD=Home Depot|LOW=Lowe's|NKE=Nike|SBUX=Starbucks|MCD=McDonald's|DIS=Disney|KO=Coca-Cola|PEP=Pepsi|XOM=Exxon|CVX=Chevron|COP=ConocoPhillips|OXY=Occidental|SLB=SLB|BA=Boeing|CAT=Caterpillar|GE=GE Aerospace|DE=John Deere|F=Ford|GM=General Motors|RIVN=Rivian|DAL=Delta|UAL=United Airlines|CCL=Carnival|T=AT&T|VZ=Verizon|CMCSA=Comcast""".split("|"))
BUDGET = 100.0       # Startgeld in Dollar (Spielgeld)
SLOTS = 3            # höchstens 3 Aktien gleichzeitig
MIN_GAIN = 0.02      # mindestens 2 % im Plus seit Börsenstart
MIN_VOLUME = 1.5     # mindestens 1,5-mal so viel Handel wie sonst um diese Zeit
NEAR_HIGH = 0.8      # Kurs im oberen Fünftel der heutigen Spanne
STOP = 0.02          # Notbremse 2 % unter Kaufpreis
BUY_FROM, BUY_UNTIL = 60, 210   # Minuten nach Börsenstart (10:30 bis 13:00 New York)
SELL_BEFORE = 30     # Minuten vor Börsenschluss wird alles verkauft
MIN_ORDER = 1.0


def signal(bars, prev_close, normal_volume):
    """bars = heutige Kerzen (open, high, low, close, volume). -> (Plus, Volumenfaktor, kaufen?)"""
    if not bars or not prev_close or not normal_volume: return None
    last = bars[-1][3]; hi = max(b[1] for b in bars); lo = min(b[2] for b in bars)
    gain = last / bars[0][0] - 1; vol = sum(b[4] for b in bars) / normal_volume
    ok = (gain >= MIN_GAIN and vol >= MIN_VOLUME and last > prev_close
          and hi > lo and (last - lo) / (hi - lo) >= NEAR_HIGH)
    return gain, vol, ok
