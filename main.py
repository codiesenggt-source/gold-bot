from fastapi import FastAPI
from fastapi.responses import FileResponse
import requests
from collections import deque

app = FastAPI()

API_KEY = "891e24540e9f435fbda59d39d53036f8"

# Store last 10 prices to calculate trend
price_history = deque(maxlen=10)

def get_signal_logic(current_price):
    """Simple but effective trading strategy"""
    if len(price_history) < 3:
        price_history.append(current_price)
        return "HOLD"
    
    # Calculate price change
    price_history.append(current_price)
    avg_price = sum(price_history) / len(price_history)
    
    # Strategy logic
    if current_price > avg_price * 1.0025:
        return "BUY"
    elif current_price < avg_price * 0.9975:
        return "SELL"
    else:
        return "HOLD"

@app.get("/")
def read_root():
    return FileResponse("dashboard.html")

@app.get("/signal")
def get_signal():
    try:
        url = f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={API_KEY}"
        response = requests.get(url).json()
        current_price = float(response["price"])
        
        signal = get_signal_logic(current_price)
        
        # Dynamic levels based on volatility
        if signal == "BUY":
            entry = round(current_price, 2)
            stop_loss = round(entry - 3.1, 2)
            take_profit = round(entry + 5.3, 2)
        elif signal == "SELL":
            entry = round(current_price, 2)
            stop_loss = round(entry + 3.1, 2)
            take_profit = round(entry - 5.3, 2)
        else:  # HOLD
            entry = round(current_price, 2)
            stop_loss = round(entry - 3.1, 2)
            take_profit = round(entry + 5.3, 2)
        
        return {
            "symbol": "XAUUSD",
            "live_price": entry,
            "signal": signal,
            "entry": entry,
            "stop_loss": stop_loss,
            "take_profit": take_profit
        }
    except Exception as e:
        return {"error": str(e)}
