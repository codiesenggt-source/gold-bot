# ==========================================
# PMFX GOLD BOT — MT5 Bridge + API + Telegram
# ✅ Exact BID matches MT5 chart
# ✅ Serves data to dashboard
# ✅ Telegram alerts still working
# ==========================================

import MetaTrader5 as mt5
import requests
import time
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify
from threading import Thread

# ---------------- CONFIG — FILL THESE! ----------------
MT5_LOGIN = 235430437
MT5_PASSWORD = "Adriana060407@"
MT5_SERVER = "HFMarketsGlobal-Demo4"
SYMBOL = "XAUUSD"
TELEGRAM_TOKEN = "9245095973:AAHY4YmcHjMgh1R_uDbLczRHQnPYSw2Uscs"
TELEGRAM_CHAT_ID = "8374226849"
CHECK_INTERVAL = 3          # Price update speed
API_HOST = "127.0.0.1"
API_PORT = 5000
# -------------------------------------------------------

app = Flask(__name__)

# ---------- LATEST DATA — Dashboard reads from HERE ----------
latest_data = {
    "price": 0.0,      # ✅ BID — matches MT5 chart exactly
    "bid": 0.0,
    "ask": 0.0,
    "spread": 0.0,
    "time": ""
}

# ---------- FLASK API Endpoints ----------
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
        print(f"⚠️ Symbol {SYMBOL} not found — check exact name in Market Watch!")
        mt5.shutdown()
        return False
    return True

# ---------- GET EXACT PRICES FROM MT5 ----------
def update_prices():
    """Get live tick and update latest_data — EXACT match to MT5"""
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick:
        bid = round(tick.bid, 2)
        ask = round(tick.ask, 2)
        
        # ✅ This is what your dashboard reads
        latest_data["price"] = bid        # BID = MT5 chart price
        latest_data["bid"] = bid
        latest_data["ask"] = ask
        latest_data["spread"] = round((tick.ask - tick.bid) * 100, 2)
        latest_data["time"] = datetime.now(timezone(timedelta(hours=8))).strftime("%H:%M:%S")
        
        print(f"[{latest_data['time']}] {SYMBOL} | BID: {bid} | ASK: {ask} | SPREAD: {latest_data['spread']} pts")
        return True
    return False

# ---------- TELEGRAM ALERTS ----------
def send_telegram(msg):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        print("📡 Telegram not configured — message skipped")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"}, timeout=15)
    except Exception as e:
        print(f"Telegram error: {e}")

# ---------- START FLASK IN BACKGROUND ----------
def start_api():
    app.run(host=API_HOST, port=API_PORT, debug=False, use_reloader=False)

# ---------- MAIN LOOP ----------
def run_bridge():
    print(f"🚀 PMFX MT5 Bridge Starting — {SYMBOL}")
    
    if not init_mt5():
        return
    
    # Start API server in background
    Thread(target=start_api, daemon=True).start()
    print(f"🌐 Dashboard API: http://{API_HOST}:{API_PORT}/api/latest")
    
    send_telegram(f"✅ *PMFX MT5 Bridge Online*\nMonitoring {SYMBOL}\nAPI: http://{API_HOST}:{API_PORT}/api/latest")
    
    try:
        while True:
            update_prices()
            time.sleep(CHECK_INTERVAL)
    except KeyboardInterrupt:
        print("\n⏹️ Stopping bridge...")
    finally:
        mt5.shutdown()
        print("✅ MT5 disconnected")

if __name__ == "__main__":
    run_bridge()
