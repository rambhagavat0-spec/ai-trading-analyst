import os
import io
import json
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import requests
import yfinance as yf
import pandas as pd
import mplfinance as mpf
from smartmoneyconcepts import smc
from datetime import datetime, timezone, timedelta
from google import genai
from google.genai import types
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
ALLOWED_USER_ID = int(os.getenv("TELEGRAM_CHAT_ID", "0"))

# Gemini model નું નામ અહીં એક જ જગ્યાએ બદલવાનું છે
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

client = genai.Client(api_key=GEMINI_KEY)
IST = timezone(timedelta(hours=5, minutes=30))

with open("prompts/master_prompt.txt", "r", encoding="utf-8") as f:
    MASTER_PROMPT = f.read()

ASSETS = {
    "XAUUSD": "GC=F",
    "BTCUSD": "BTC-USD",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "USDCAD=X",
    "GBPJPY": "GBPJPY=X"
}

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"AI Trading Bot is Alive!")
    def log_message(self, format, *args):
        pass

def start_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()

def get_ist_time():
    return datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")

def is_authorized(update: Update) -> bool:
    user_id = update.effective_user.id if update.effective_user else 0
    return ALLOWED_USER_ID != 0 and user_id == ALLOWED_USER_ID

async def send_safe_message(target, text: str):
    for i in range(0, len(text), 4000):
        await target.reply_text(text[i:i+4000])

def get_high_impact_news():
    try:
        url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
        res = requests.get(url, timeout=8).json()
        high_impact = [
            f"{item['country']} - {item['title']} ({item['date']})"
            for item in res
            if item.get("impact") == "High" and item.get("country") in ["USD", "EUR", "GBP", "JPY"]
        ]
        return high_impact[:6] if high_impact else ["આ અઠવાડિયે કોઈ મોટી High-Impact ન્યૂઝ નથી."]
    except Exception:
        return ["Economic Calendar ડેટા અત્યારે ઉપલબ્ધ નથી."]

def analyze_market_math(symbol: str, interval: str = "1h"):
    ticker = ASSETS.get(symbol.upper(), symbol)
    df = yf.download(ticker, period="15d", interval=interval, progress=False)
    if df.empty or len(df) < 40:
        return None, None, "લાઈવ પ્રાઈસ ડેટા ઉપલબ્ધ નથી."

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df_smc = df.rename(columns={"Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"})
    df_smc["volume"] = df_smc["volume"].fillna(0)

    high_low = df["High"] - df["Low"]
    atr = round(float(high_low.rolling(14).mean().iloc[-1]), 4)
    curr_price = round(float(df["Close"].iloc[-1]), 4)
    ema_50 = round(float(df["Close"].ewm(span=50).mean().iloc[-1]), 4)
    trend = "BULLISH" if curr_price > ema_50 else "BEARISH"

    fvg = smc.fvg(df_smc, join_consecutive=True)
    active_fvg = fvg[fvg["FVG"].notna()].tail(2)

    hlines, colors, fvg_list = [], [], []
    for _, row in active_fvg.iterrows():
        top, bot = round(float(row["Top"]), 4), round(float(row["Bottom"]), 4)
        direction = "Bullish FVG" if row["FVG"] == 1 else "Bearish FVG"
        hlines.extend([top, bot])
        colors.extend(["#00ff88" if row["FVG"] == 1 else "#ff4444"] * 2)
        fvg_list.append({"type": direction, "top": top, "bottom": bot})

    score = 40
    if (trend == "BULLISH" and any(x["type"] == "Bullish FVG" for x in fvg_list)) or \
       (trend == "BEARISH" and any(x["type"] == "Bearish FVG" for x in fvg_list)):
        score += 20
    if abs(curr_price - ema_50) > (0.5 * atr):
        score += 10

    gate_status = "PASS (Setup Allowed)" if score >= 65 else "BLOCKED (Mandatory WAIT - Score < 65)"

    metrics = {
        "symbol": symbol,
        "timeframe": interval,
        "current_price": curr_price,
        "ema_50": ema_50,
        "htf_trend": trend,
        "atr_14": atr,
        "active_fvgs": fvg_list,
        "python_heuristic_score": score,
        "python_safety_gate": gate_status,
        "note": "Forex volume unavailable (0 points added). Suitable for Day/Swing Trading only."
    }

    buf = io.BytesIO()
    mpf.plot(
        df.tail(70),
        type="candle",
        style="nightclouds",
        title=f"{symbol} ({interval}) - Python Verified SMC",
        mav=(21, 50),
        hlines=dict(hlines=hlines, colors=colors, linestyle="--", linewidths=0.9) if hlines else None,
        savefig=dict(fname=buf, format="png", dpi=140, bbox_inches="tight")
    )
    buf.seek(0)
    return buf, metrics, "OK"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return
    msg = (
        f"🛡️ <b>V2 Institutional Decision-Support System</b>\n"
        f"🕒 {get_ist_time()}\n\n"
        "• <code>/scan</code> — Macro News + Market Scan (Stage 1)\n"
        "• <code>/chart XAUUSD</code> — Python SMC Math + Gemini વિશ્લેષણ (Stage 2)\n"
        "• ફોટો મોકલો — તમારા TradingView ચાર્ટનું વિશ્લેષણ"
    )
    await update.message.reply_text(msg, parse_mode="HTML")

async def scan_market(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return
    await update.message.reply_text(f"🔍 Market Data અને Economic Calendar તપાસાઈ રહ્યું છે... ({get_ist_time()})")

    news_list = get_high_impact_news()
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
        f"VERIFIED ECONOMIC CALENDAR (HIGH IMPACT):\n" + "\n".join(news_list) + "\n\n"
        f"MARKET SNAPSHOT:\n" + "\n".join(snapshot) + "\n\n"
        "RULES: Explain in Gujarati. Focus ONLY on Day Trading or Swing Trading. "
        "Execute ONLY STAGE 1 and STOP. Do not invent missing data."
    )

    try:
        res = client.models.generate_content(model=MODEL_NAME, contents=prompt)
        await send_safe_message(update.message, res.text)
    except Exception as e:
        await update.message.reply_text(f"⚠️ Gemini Error: {str(e)}")
        return

    keyboard = [
        [InlineKeyboardButton("📊 Analyze XAUUSD (1H)", callback_data="chart_XAUUSD"),
         InlineKeyboardButton("📊 Analyze BTCUSD (1H)", callback_data="chart_BTCUSD")],
        [InlineKeyboardButton("📊 Analyze EURUSD (1H)", callback_data="chart_EURUSD"),
         InlineKeyboardButton("📊 Analyze GBPJPY (1H)", callback_data="chart_GBPJPY")]
    ]
    await update.message.reply_text("👇 કયા એસેટનું Python Math + Stage 2 વિશ્લેષણ જોઈએ છે?", reply_markup=InlineKeyboardMarkup(keyboard))

async def run_stage2(chat_target, symbol: str):
    await chat_target.reply_text(f"⚙️ {symbol} માટે Python SMC ગણતરી ચાલુ છે... ({get_ist_time()})")
    chart_buf, metrics, status = analyze_market_math(symbol, "1h")
    if status != "OK":
        await chat_target.reply_text(f"⚠️ {symbol}: {status}")
        return

    chart_bytes = chart_buf.getvalue()
    await chat_target.reply_photo(
        photo=chart_buf,
        caption=f"📊 {symbol} (1H) | Price: {metrics['current_price']} | Gate: {metrics['python_safety_gate']}"
    )

    prompt = (
        f"{MASTER_PROMPT}\n\n"
        f"CURRENT IST TIME: {get_ist_time()}\n"
        f"MANDATORY PYTHON VERIFIED METRICS (DO NOT OVERRIDE):\n"
        f"{json.dumps(metrics, indent=2)}\n\n"
        "STRICT INSTRUCTION: Use the exact numbers from JSON above. "
        "If 'python_safety_gate' says BLOCKED (Score < 65), you MUST output WAIT / NO TRADE in Gujarati. "
        "If PASS, provide a Conditional Day/Swing setup with minimum 1:2 R:R and 13-Point Self-Criticism in Gujarati."
    )

    try:
        res = client.models.generate_content(
            model=MODEL_NAME,
            contents=[types.Part.from_bytes(data=chart_bytes, mime_type="image/png"), prompt]
        )
        await send_safe_message(chat_target, res.text)
    except Exception as e:
        await chat_target.reply_text(f"⚠️ Gemini Error: {str(e)}")

async def chart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return
    symbol = context.args[0].upper() if context.args else "XAUUSD"
    await run_stage2(update.message, symbol)

async def button_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return
    query = update.callback_query
    await query.answer()
    symbol = query.data.replace("chart_", "")
    await run_stage2(query.message, symbol)

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_authorized(update):
        return
    await update.message.reply_text(f"🧠 તમારો ચાર્ટ સ્ક્રીનશોટ મળી ગયો છે ({get_ist_time()}). Stage 2 વિશ્લેષણ ચાલુ છે...")
    photo_file = await update.message.photo[-1].get_file()
    img_bytes = await photo_file.download_as_bytearray()
    caption = update.message.caption or "User uploaded chart screenshot"

    prompt = (
        f"{MASTER_PROMPT}\n\n"
        f"CURRENT IST TIME: {get_ist_time()}\n"
        f"USER NOTE: {caption}\n"
        "Analyze this user-uploaded chart screenshot following STAGE 2 rules in Gujarati. "
        "Include the 100-Point Quantitative Confidence Engine and 13-Point Self-Criticism."
    )

    try:
        res = client.models.generate_content(
            model=MODEL_NAME,
            contents=[types.Part.from_bytes(data=bytes(img_bytes), mime_type="image/jpeg"), prompt]
        )
        await send_safe_message(update.message, res.text)
    except Exception as e:
        await update.message.reply_text(f"⚠️ Gemini Error: {str(e)}")

if __name__ == "__main__":
    threading.Thread(target=start_health_server, daemon=True).start()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("scan", scan_market))
    app.add_handler(CommandHandler("chart", chart_cmd))
    app.add_handler(CallbackQueryHandler(button_cb))
    app.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    print("V2 Secure Bot + Health Server Running...")
    app.run_polling()
