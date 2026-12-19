from fastapi import FastAPI
from fastapi.responses import FileResponse
import requests
import os
from collections import deque
from apscheduler.schedulers.background import BackgroundScheduler

app = FastAPI()

API_KEY = os.getenv("API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

price_history = deque(maxlen=20)
last_signal = None

# ─── Telegram message ───
def send_telegram(text):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, json={
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML"
    })

# ─── RSI ───
def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50
    deltas = [prices[i+1] - prices[i] for i in range(len(prices)-1)]
    gains = []
    losses = []
    for delta in deltas[-period:]:
        if delta > 0:
            gains.append(delta)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(delta))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100
    if avg_gain == 0:
        return 0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)

# ─── Moving Average ───
def calculate_sma(prices, period=10):
    if len(prices) < period:
        return None
    return round(sum(prices[-period:]) / period, 2)

# ─── Strategy ───
def get_signal_logic(current_price):
    price_history.append(current_price)
    prices = list(price_history)
    if len(prices) < 15:
        return "HOLD", 50, None, None
    rsi = calculate_rsi(prices)
    sma_short = calculate_sma(prices, 5)
    sma_long = calculate_sma(prices, 10)
    trend_up = current_price > sma_long
    trend_down = current_price < sma_long
    if trend_up and 30 <= rsi <= 60 and current_price > sma_short:
        return "BUY", rsi, sma_short, sma_long
    elif trend_down and 40 <= rsi <= 70 and current_price < sma_short:
        return "SELL", rsi, sma_short, sma_long
    else:
        return "HOLD", rsi, sma_short, sma_long

def build_levels(signal, current_price):
    entry = round(current_price, 2)
    if signal == "BUY":
        sl = round(entry - 3.1, 2)
        tp = round(entry + 5.3, 2)
    elif signal == "SELL":
        sl = round(entry + 3.1, 2)
        tp = round(entry - 5.3, 2)
    else:
        sl = round(entry - 3.1, 2)
        tp = round(entry + 5.3, 2)
    return entry, sl, tp

# ✅ THIS WAS MISSING — Homepage route!
@app.get("/")
def read_root():
    return FileResponse("dashboard.html")

@app.get("/signal")
def get_signal():
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url).json()
        current_price = float(data["price"])
        signal, rsi, sma5, sma10 = get_signal_logic(current_price)
        entry, sl, tp = build_levels(signal, current_price)
        return {
            "symbol": "XAUUSD",
            "live_price": entry,
            "signal": signal,
            "entry": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "rsi": rsi,
            "sma5": sma5,
            "sma10": sma10
        }
    except Exception as e:
        return {"error": str(e)}

@app.get("/manifest.json")
def get_manifest():
    return FileResponse("manifest.json", media_type="application/manifest+json")

# ─── Background checker ───
def market_check():
    global last_signal
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url).json()
        current_price = float(data["price"])
        signal, rsi, sma5, sma10 = get_signal_logic(current_price)
        if signal in ("BUY", "SELL") and signal != last_signal:
            entry, sl, tp = build_levels(signal, current_price)
            emoji = "🟢 <b>BUY</b>" if signal == "BUY" else "🔴 <b>SELL</b>"
            msg = (
                f"📊 PMFX GOLD BOT — New Signal!\n\n"
                f"{emoji} XAU/USD\n\n"
                f"Entry: {entry}\n"
                f"Stop Loss: {sl}\n"
                f"Take Profit: {tp}\n\n"
                f"📈 RSI: {rsi}\n"
                f"📊 SMA5: {sma5}\n"
                f"📊 SMA10: {sma10}"
            )
            send_telegram(msg)
        last_signal = signal
    except Exception as e:
        print("Check error:", e)

scheduler = BackgroundScheduler()
scheduler.add_job(market_check, "interval", minutes=1)
scheduler.start()
