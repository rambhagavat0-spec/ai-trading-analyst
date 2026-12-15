import os
import requests
from bot import ASSETS, MODEL_NAME, get_ist_time, get_high_impact_news, MASTER_PROMPT, client
import yfinance as yf
import pandas as pd

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

snapshot = []
for name, ticker in ASSETS.items():
    try:
        data = yf.download(ticker, period="5d", interval="1h", progress=False)
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        if not data.empty:
            curr = round(float(data["Close"].iloc[-1]), 4)
            prev = round(float(data["Close"].iloc[-24]), 4) if len(data) >= 24 else curr
            chg = round(((curr - prev) / prev) * 100, 2)
            snapshot.append(f"{name}: Price={curr}, 24h_Chg={chg}%")
    except Exception:
        snapshot.append(f"{name}: Data Unavailable")

prompt = (
    f"{MASTER_PROMPT}\n\n"
    f"CURRENT IST TIME: {get_ist_time()}\n"
    f"VERIFIED ECONOMIC CALENDAR:\n" + "\n".join(get_high_impact_news()) + "\n\n"
    f"MARKET SNAPSHOT:\n" + "\n".join(snapshot) + "\n\n"
    "Execute ONLY STAGE 1 (Global Market Scan) in Gujarati for Day/Swing Trading and STOP."
)

res = client.models.generate_content(model=MODEL_NAME, contents=prompt)
text = f"⏰ AUTO SCHEDULED SCAN ({get_ist_time()})\n\n" + res.text

for i in range(0, len(text), 4000):
    requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": text[i:i+4000]}
    )
