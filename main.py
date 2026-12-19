from fastapi import FastAPI
from fastapi.responses import FileResponse
import requests
import os
import json
import time
from collections import deque
from datetime import datetime, timezone, timedelta
from apscheduler.schedulers.background import BackgroundScheduler

app = FastAPI()

API_KEY = os.getenv("API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

price_history = deque(maxlen=30)
last_signal = None
HISTORY_FILE = "signal_history.json"


def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_history():
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history[-50:], f)
    except Exception:
        pass


history = load_history()


def send_telegram(text):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=10)
    except Exception:
        pass


def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    deltas = [prices[i + 1] - prices[i] for i in range(len(prices) - 1)]
    gains, losses = [], []
    for d in deltas[-period:]:
        gains.append(d if d > 0 else 0)
        losses.append(abs(d) if d < 0 else 0)
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def calculate_sma(prices, period):
    if len(prices) < period:
        return None
    return round(sum(prices[-period:]) / period, 2)


def market_status():
    now = datetime.now(timezone(timedelta(hours=8)))
    wd = now.weekday()
    if wd == 5:
        return False, "Closed — Weekend"
    if wd == 6 and now.hour < 21:
        return False, "Opens ~21:00 SGT"
    if wd == 4 and now.hour >= 23:
        return False, "Closed — Weekend"
    return True, "Market Open"


def evaluate(current_price):
    price_history.append(current_price)
    prices = list(price_history)
    rsi, sma5, sma10 = 50.0, None, None
    if len(prices) >= 15:
        rsi = calculate_rsi(prices)
        sma5 = calculate_sma(prices, 5)
        sma10 = calculate_sma(prices, 10)

    trend_up = bool(sma10 and current_price > sma10)
    trend_down = bool(sma10 and current_price < sma10)
    above_sma5 = bool(sma5 and current_price > sma5)
    below_sma5 = bool(sma5 and current_price < sma5)
    rsi_buy_zone = 30 <= rsi <= 60
    rsi_sell_zone = 40 <= rsi <= 70

    if trend_up and rsi_buy_zone and above_sma5:
        signal = "BUY"
    elif trend_down and rsi_sell_zone and below_sma5:
        signal = "SELL"
    else:
        signal = "HOLD"

    confidence = 45
    if trend_up or trend_down:
        confidence += 18
    if 35 <= rsi <= 65:
        confidence += 15
    if sma5 and sma10:
        if (sma5 > sma10 and signal == "BUY") or (sma5 < sma10 and signal == "SELL"):
            confidence += 12
    if signal == "HOLD":
        confidence = min(confidence, 55)
    confidence = max(5, min(98, confidence))

    conditions = {
        "trend_up": trend_up,
        "trend_down": trend_down,
        "rsi_buy_zone": rsi_buy_zone,
        "rsi_sell_zone": rsi_sell_zone,
        "above_sma5": above_sma5,
        "below_sma5": below_sma5,
        "sma_cross_up": bool(sma5 and sma10 and sma5 > sma10),
        "sma_cross_down": bool(sma5 and sma10 and sma5 < sma10),
    }
    return signal, rsi, sma5, sma10, confidence, conditions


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
        data = requests.get(url, timeout=10).json()
        current_price = float(data["price"])
        signal, rsi, sma5, sma10, confidence, conditions = evaluate(current_price)
        entry, sl, tp = build_levels(signal, current_price)
        open_flag, status_text = market_status()
        return {
            "symbol": "XAUUSD",
            "live_price": entry,
            "signal": signal,
            "entry": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "rsi": rsi,
            "sma5": sma5,
            "sma10": sma10,
            "confidence": confidence,
            "conditions": conditions,
            "market_open": open_flag,
            "market_status": status_text,
            "updated_at": datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/history")
def get_history():
    return {"history": history[-30:]}


@app.get("/candles")
def get_candles():
    try:
        url = f"https://api.twelvedata.com/time_series?symbol=XAU/USD&interval=1min&outputsize=80&apikey={API_KEY}"
        return requests.get(url, timeout=10).json()
    except Exception as e:
        return {"error": str(e)}


@app.get("/manifest.json")
def get_manifest():
    return FileResponse("manifest.json", media_type="application/manifest+json")


@app.get("/icon-192.png")
def icon_192():
    return FileResponse("icon-192.png", media_type="image/png")


@app.get("/icon-512.png")
def icon_512():
    return FileResponse("icon-512.png", media_type="image/png")


def market_check():
    global last_signal
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url, timeout=10).json()
        current_price = float(data["price"])
        signal, rsi, sma5, sma10, confidence, conditions = evaluate(current_price)

        if signal in ("BUY", "SELL") and signal != last_signal:
            entry, sl, tp = build_levels(signal, current_price)
            emoji = "🟢 <b>BUY</b>" if signal == "BUY" else "🔴 <b>SELL</b>"
            msg = (
                f"📊 <b>PMFX GOLD BOT — Signal</b>\n\n"
                f"{emoji} XAU/USD\n\n"
                f"Entry: {entry}\nStop Loss: {sl}\nTake Profit: {tp}\n\n"
                f"📈 RSI: {rsi}   •   Confidence: {confidence}%\n"
                f"📊 SMA5: {sma5}   SMA10: {sma10}"
            )
            send_telegram(msg)
            history.append({
                "ts": int(time.time()),
                "time": datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M"),
                "price": entry,
                "signal": signal,
                "entry": entry,
                "sl": sl,
                "tp": tp,
                "confidence": confidence
            })
            save_history()

        last_signal = signal
    except Exception as e:
        print("check error:", e)


scheduler = BackgroundScheduler()
scheduler.add_job(market_check, "interval", minutes=1)
scheduler.start()
scheduler.add_job(market_check, "interval", minutes=1)
scheduler.start()