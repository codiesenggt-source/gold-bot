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

price_history = deque(maxlen=10)
last_signal = None

def send_telegram(text):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, json={
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML"
    })

def get_signal_logic(current_price):
    if len(price_history) < 3:
        price_history.append(current_price)
        return "HOLD"
    price_history.append(current_price)
    avg_price = sum(price_history) / len(price_history)
    if current_price > avg_price * 1.0025:
        return "BUY"
    elif current_price < avg_price * 0.9975:
        return "SELL"
    return "HOLD"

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

@app.get("/")
def read_root():
    return FileResponse("dashboard.html")

@app.get("/signal")
def get_signal():
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url).json()
        current_price = float(data["price"])
        signal = get_signal_logic(current_price)
        entry, sl, tp = build_levels(signal, current_price)
        return {
            "symbol": "XAUUSD",
            "live_price": entry,
            "signal": signal,
            "entry": entry,
            "stop_loss": sl,
            "take_profit": tp
        }
    except Exception as e:
        return {"error": str(e)}

def market_check():
    global last_signal
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url).json()
        current_price = float(data["price"])
        signal = get_signal_logic(current_price)

        if signal in ("BUY", "SELL") and signal != last_signal:
            entry, sl, tp = build_levels(signal, current_price)
            emoji = "🟢 <b>BUY</b>" if signal == "BUY" else "🔴 <b>SELL</b>"
            msg = (
                f"PMFX GOLD BOT — New Signal!\n\n"
                f"{emoji} XAU/USD\n\n"
                f"Entry: {entry}\n"
                f"Stop Loss: {sl}\n"
                f"Take Profit: {tp}\n\n"
                f"Price now: {current_price}"
            )
            send_telegram(msg)

        last_signal = signal
    except Exception as e:
        print("Check error:", e)

scheduler = BackgroundScheduler()
scheduler.add_job(market_check, "interval", minutes=1)
scheduler.start()
