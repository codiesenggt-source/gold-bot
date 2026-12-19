
# ==========================================
# PMFX GOLD BOT — Secure Version
# Secrets from .env — NOT pushed to GitHub!
# ==========================================
import os, sys

# Try ALL possible MT5 locations automatically
possible_paths = [
    r"C:\Program Files\MetaTrader 5",
    r"C:\Program Files\MetaTrader 5\Lib",
    r"C:\Program Files\MetaTrader 5\Python",
    r"C:\Program Files (x86)\MetaTrader 5",
    os.path.dirname(__file__),  # ← Look in YOUR OWN folder too
]

for p in possible_paths:
    if os.path.exists(p):
        sys.path.insert(0, p)

import MetaTrader5 as mt5
import requests
import time
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify
from threading import Thread
from dotenv import load_dotenv
import os

# ✅ Load secrets from local .env file
load_dotenv()

# ---------------- CONFIG ----------------
MT5_LOGIN = int(os.getenv("MT5_LOGIN"))
MT5_PASSWORD = os.getenv("MT5_PASSWORD")
MT5_SERVER = os.getenv("MT5_SERVER")
SYMBOL = os.getenv("SYMBOL", "XAUUSD")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", 3))
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", 5000))

# ---------- LATEST DATA ----------
latest_data = {
    "price": 0.0,
    "bid": 0.0,
    "ask": 0.0,
    "spread": 0.0,
    "time": ""
}

app = Flask(__name__)

@app.route("/api/latest")
def get_latest():
    return jsonify(latest_data)

@app.route("/api/health")
def health():
    return jsonify({"status": "online", "symbol": SYMBOL})

# ---------- MT5 CONNECTION ----------
def init_mt5():
    print("🔄 Connecting to MT5...")
    if not mt5.initialize(login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER):
        print(f"❌ MT5 failed: {mt5.last_error()}")
        return False
    print("✅ Connected to HFM MT5 successfully!")
    
    if not mt5.symbol_select(SYMBOL, True):
        print(f"⚠️ Symbol {SYMBOL} not found in Market Watch!")
        mt5.shutdown()
        return False
    return True

# ---------- UPDATE PRICES ----------
def update_prices():
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick:
        bid = round(tick.bid, 2)
        ask = round(tick.ask, 2)
        
        latest_data["price"] = bid
        latest_data["bid"] = bid
        latest_data["ask"] = ask
        latest_data["spread"] = round((tick.ask - tick.bid) * 100, 2)
        latest_data["time"] = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M:%S")
        
        print(f"[{latest_data['time']}] {SYMBOL} | BID: {bid} | ASK: {ask} | SPREAD: {latest_data['spread']} pts")
        return True
    return False

# ---------- TELEGRAM ALERT ----------
def send_telegram(msg):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("📡 Telegram not configured — skipped")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"}, timeout=15)
    except Exception as e:
        print(f"Telegram error: {e}")

# ---------- START API SERVER ----------
def start_api():
    app.run(host=API_HOST, port=API_PORT, debug=False, use_reloader=False)

# ---------- MAIN LOOP ----------
def run_bridge():
    print(f"🚀 PMFX MT5 Bridge Starting — {SYMBOL}")
    
    if not init_mt5():
        return
    
    Thread(target=start_api, daemon=True).start()
    print(f"🌐 API: http://{API_HOST}:{API_PORT}/api/latest")
    
    send_telegram(f"✅ *PMFX MT5 Bridge Online*\nMonitoring {SYMBOL}")
    
    try:
        while True:
            update_prices()
            time.sleep(CHECK_INTERVAL)
    except KeyboardInterrupt:
        print("\n⏹️ Stopping...")
    finally:
        mt5.shutdown()
        print("✅ Disconnected")

if __name__ == "__main__":
    run_bridge()
