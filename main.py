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

price_history = deque(maxlen=80)
last_signal = None

TRADES_FILE = "trades.json"

# Volatility tuning
MIN_ATR = 0.25         # minimum average 1-min move ($) below which market is "dead"
SR_BUFFER = 1.8        # distance ($) counted as "near" support / resistance

def load_trades():
    try:
        with open(TRADES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def save_trades():
    with open(TRADES_FILE, "w", encoding="utf-8") as f:
        json.dump(trades, f, indent=2)

trades = load_trades()

def get_xaudousd_price():
    try:
        url = "https://api.exchangerate-api.com/v4/latest/XAU"
        r = requests.get(url, timeout=15)
        data = r.json()
        oz_to_gram = 0.0321507
        usd_per_gram = data["rates"]["USD"] / oz_to_gram
        return round(usd_per_gram, 2)
    except Exception as e:
        print("Price error:", e)
        return None

def calculate_atr(prices, period=14):
    if len(prices) < 2:
        return 0
    trs = []
    for i in range(1, len(prices)):
        tr = abs(prices[i] - prices[i-1])
        trs.append(tr)
    return sum(trs[-period:]) / len(trs[-period:]) if trs else 0

def find_support_resistance(prices):
    if len(prices) < 10:
        return None, None
    recent = prices[-40:]
    support = min(recent)
    resistance = max(recent)
    return round(support, 2), round(resistance, 2)

def generate_signal(price, atr, support, resistance):
    global last_signal
    
    if price is None or atr == 0 or support is None or resistance is None:
        return None, 0, 0, 0, 0
    
    confidence = 0
    
    # Buy conditions
    buy_cond1 = price <= support + SR_BUFFER
    buy_cond2 = price > support and price < (support + resistance) / 2
    buy_cond3 = atr > MIN_ATR
    
    # Sell conditions
    sell_cond1 = price >= resistance - SR_BUFFER
    sell_cond2 = price < resistance and price > (support + resistance) / 2
    sell_cond3 = atr > MIN_ATR
    
    signal = None
    entry = price
    
    if buy_cond1 and buy_cond3:
        signal = "BUY"
        confidence = 85
    elif buy_cond2 and buy_cond3:
        signal = "BUY"
        confidence = 65
    elif sell_cond1 and sell_cond3:
        signal = "SELL"
        confidence = 85
    elif sell_cond2 and sell_cond3:
        signal = "SELL"
        confidence = 65
    
    sl = round(price - atr * 1.5, 2) if signal == "BUY" else round(price + atr * 1.5, 2)
    tp = round(price + atr * 2, 2) if signal == "BUY" else round(price - atr * 2, 2)
    
    if signal and signal == last_signal:
        confidence = max(0, confidence - 15)
        if confidence < 50:
            signal = None
    
    return signal, confidence, entry, sl, tp

def send_telegram(message):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram config missing")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "Markdown"
        }, timeout=15)
    except Exception as e:
        print("Telegram error:", e)

def market_check():
    global last_signal
    try:
        price = get_xaudousd_price()
        if price:
            price_history.append(price)
        
        if len(price_history) < 5:
            print("Collecting price history...")
            return
        
        atr = calculate_atr(list(price_history))
        support, resistance = find_support_resistance(list(price_history))
        signal, confidence, entry, sl, tp = generate_signal(price, atr, support, resistance)
        
        now_str = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        
        print(f"[{now_str}] Price: {price} | ATR: {atr:.2f} | S: {support} R: {resistance} | Signal: {signal}")
        
        if signal and confidence >= 60:
            emoji = "🟢 BUY" if signal == "BUY" else "🔴 SELL"
            msg = f"""
{emoji} SIGNAL — XAU/USD
⏰ Time: {now_str}
💰 Price: {price}
🎯 Confidence: {confidence}%
📊 Entry: {entry}
🛑 Stop Loss: {sl}
🎯 Take Profit: {tp}
            """.strip()
            send_telegram(msg)
            trades.append({
                "id": len(trades) + 1,
                "time": now_str,
                "signal": signal,
                "entry": entry,
                "sl": sl,
                "tp": tp,
                "confidence": confidence,
                "status": "open"
            })
            save_trades()
            last_signal = signal
    
    except Exception as e:
        print("check error:", e)

scheduler = BackgroundScheduler()
scheduler.add_job(market_check, "interval", minutes=1)
if not scheduler.running:
    scheduler.start()

@app.get("/")
def root():
    return FileResponse("dashboard.html")

@app.get("/api/status")
def status():
    return {
        "running": scheduler.running,
        "price": price_history[-1] if price_history else None,
        "signals_sent": len([t for t in trades if t["status"] == "open"]),
        "last_signal": last_signal
    }

@app.get("/api/trades")
def get_trades():
    return trades

@app.get("/api/history")
def get_history():
    return list(price_history)

if __name__ == "__main__":
    print("🚀 PMFX Gold Bot Starting...")
    print("⏳ Collecting initial data...")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
