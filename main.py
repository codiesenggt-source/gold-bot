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
MIN_ATR = 0.25          # minimum average 1-min move ($) below which market is "dead flat"
SR_BUFFER = 1.8         # distance ($) counted as "near" support / resistance


def load_trades():
    try:
        with open(TRADES_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_trades():
    try:
        with open(TRADES_FILE, "w", encoding="utf-8") as f:
            json.dump(trades[-100:], f)
    except Exception:
        pass


trades = load_trades()


def now_str():
    return datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M")


def send_telegram(text):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=10)
    except Exception:
        pass


# ─── Indicators ─────────────────────────────────────────────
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


def ema_value(values, period):
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    for v in values[period:]:
        e = v * k + e * (1 - k)
    return e


def macd_state(prices):
    if len(prices) < 35:
        return None
    macd_vals = []
    for i in range(35, len(prices) + 1):
        seg = prices[:i]
        e12 = ema_value(seg, 12)
        e26 = ema_value(seg, 26)
        macd_vals.append(e12 - e26)
    macd = macd_vals[-1]
    signal = ema_value(macd_vals, 9)
    hist = macd - signal
    prev_signal = ema_value(macd_vals[:-1], 9)
    prev_hist = macd_vals[-2] - prev_signal
    return {
        "macd": round(macd, 3),
        "signal": round(signal, 3),
        "hist": round(hist, 3),
        "rising": hist > prev_hist,
        "falling": hist < prev_hist,
    }


def atr_like(prices, period=10):
    # Approximate ATR from 1-minute price steps (free feed has no H/L candles)
    if len(prices) < period + 1:
        return None
    steps = [abs(prices[i] - prices[i - 1]) for i in range(len(prices) - period, len(prices))]
    return round(sum(steps) / period, 3)


def support_resistance(prices, lookback=25):
    recent = prices[-lookback:]
    if len(recent) < 8:
        return None, None
    return round(min(recent), 2), round(max(recent), 2)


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

    macd = macd_state(prices)
    macd_ready = macd is not None
    macd_buy = bool(macd_ready and macd["hist"] > 0 and macd["rising"])
    macd_sell = bool(macd_ready and macd["hist"] < 0 and macd["falling"])

    atr = atr_like(prices)
    vol_ok = atr is None or atr >= MIN_ATR

    support, resistance = support_resistance(prices)
    near_support = bool(support and current_price <= support + SR_BUFFER)
    near_resistance = bool(resistance and current_price >= resistance - SR_BUFFER)

    trend_up = bool(sma10 and current_price > sma10)
    trend_down = bool(sma10 and current_price < sma10)
    above_sma5 = bool(sma5 and current_price > sma5)
    below_sma5 = bool(sma5 and current_price < sma5)
    rsi_buy_zone = 30 <= rsi <= 60
    rsi_sell_zone = 40 <= rsi <= 70

    buy_ok = (trend_up and rsi_buy_zone and above_sma5
              and (not macd_ready or macd_buy)
              and vol_ok and not near_resistance)
    sell_ok = (trend_down and rsi_sell_zone and below_sma5
               and (not macd_ready or macd_sell)
               and vol_ok and not near_support)

    if buy_ok:
        signal = "BUY"
    elif sell_ok:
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
    if macd_ready and ((signal == "BUY" and macd_buy) or (signal == "SELL" and macd_sell)):
        confidence += 10
    if signal == "BUY" and near_support:
        confidence += 6
    if signal == "SELL" and near_resistance:
        confidence += 6
    if not vol_ok:
        confidence = min(confidence, 45)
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
        "macd_buy": macd_buy,
        "macd_sell": macd_sell,
        "enough_vol": vol_ok,
        "near_support": near_support,
        "near_resistance": near_resistance,
    }
    levels_extra = {
        "support": support,
        "resistance": resistance,
        "atr": atr,
    }
    return signal, rsi, sma5, sma10, confidence, conditions, macd, levels_extra


def vol_multiplier(atr):
    # Wider SL/TP when market moves strongly; tighter when calm
    if not atr:
        return 1.0
    return round(min(max(atr / 0.6, 0.8), 1.8), 2)


def build_levels(signal, current_price, atr=None):
    mult = vol_multiplier(atr)
    sl_dist = round(3.1 * mult, 2)
    tp_dist = round(5.3 * mult, 2)
    entry = round(current_price, 2)
    if signal == "BUY":
        sl = round(entry - sl_dist, 2)
        tp = round(entry + tp_dist, 2)
    elif signal == "SELL":
        sl = round(entry + sl_dist, 2)
        tp = round(entry - tp_dist, 2)
    else:
        sl = round(entry - sl_dist, 2)
        tp = round(entry + tp_dist, 2)
    return entry, sl, tp


# ─── Outcome tracking: mark open trades as WIN (TP) / LOSS (SL) ───
def check_open_trades(price):
    changed = False
    for t in trades:
        if t.get("status") != "open":
            continue
        if t["signal"] == "BUY":
            if price >= t["tp"]:
                t.update(status="win", exit=round(price, 2), reason="✅ TP HIT", closed_at=now_str())
                changed = True
            elif price <= t["sl"]:
                t.update(status="loss", exit=round(price, 2), reason="❌ SL HIT", closed_at=now_str())
                changed = True
        elif t["signal"] == "SELL":
            if price <= t["tp"]:
                t.update(status="win", exit=round(price, 2), reason="✅ TP HIT", closed_at=now_str())
                changed = True
            elif price >= t["sl"]:
                t.update(status="loss", exit=round(price, 2), reason="❌ SL HIT", closed_at=now_str())
                changed = True
    if changed:
        save_trades()


# ─── Routes ─────────────────────────────────────────────────
@app.get("/")
def read_root():
    return FileResponse("dashboard.html")


@app.get("/signal")
def get_signal():
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        data = requests.get(url, timeout=10).json()
        current_price = float(data["price"])
        check_open_trades(current_price)
        signal, rsi, sma5, sma10, confidence, conditions, macd, extra = evaluate(current_price)
        entry, sl, tp = build_levels(signal, current_price, extra["atr"])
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
            "macd": macd,
            "support": extra["support"],
            "resistance": extra["resistance"],
            "atr": extra["atr"],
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
    return {"history": list(reversed(trades[-30:]))}


@app.get("/stats")
def get_stats():
    closed = [t for t in trades if t.get("status") in ("win", "loss")]
    wins = [t for t in closed if t["status"] == "win"]
    losses = [t for t in closed if t["status"] == "loss"]
    open_n = [t for t in trades if t.get("status") == "open"]
    win_rate = round(len(wins) / len(closed) * 100, 1) if closed else 0
    avg_conf = round(sum(t.get("confidence", 50) for t in trades) / len(trades), 1) if trades else 0
    return {
        "total": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "open": len(open_n),
        "win_rate": win_rate,
        "avg_confidence": avg_conf
    }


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
        check_open_trades(current_price)
        signal, rsi, sma5, sma10, confidence, conditions, macd, extra = evaluate(current_price)

        if signal in ("BUY", "SELL") and signal != last_signal:
            entry, sl, tp = build_levels(signal, current_price, extra["atr"])
            emoji = "🟢 <b>BUY</b>" if signal == "BUY" else "🔴 <b>SELL</b>"
            macd_txt = f"📊 MACD Hist: {macd['hist']}" if macd else "📊 MACD: warming up…"
            sr_txt = f"📍 S: {extra['support']} · R: {extra['resistance']}"
            msg = (
                f"📊 <b>PMFX GOLD BOT — Signal</b>\n\n"
                f"{emoji} XAU/USD\n\n"
                f"Entry: {entry}\nStop Loss: {sl}\nTake Profit: {tp}\n\n"
                f"📈 RSI: {rsi}   •   Confidence: {confidence}%\n"
                f"📊 SMA5: {sma5}   SMA10: {sma10}\n"
                f"{macd_txt}\n{sr_txt}"
            )
            send_telegram(msg)
            trades.append({
                "id": len(trades) + 1,
                "time": now_str(),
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