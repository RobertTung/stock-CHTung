import os
import re
import requests
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone, timedelta

# 台灣時間 (UTC+8)
TW_TZ = timezone(timedelta(hours=8))
NOW_TW = datetime.now(TW_TZ)
TODAY_STR = NOW_TW.strftime("%Y-%m-%d")
TIME_STR = NOW_TW.strftime("%Y-%m-%d %H:%M")

# 完整三券商持股清單
HOLDINGS = [
    # 兆豐證券 (TWD)
    {"broker": "兆豐證券", "id": "00685L", "yf": "00685L.TW", "qty": 565000, "cost": 7.79,   "curr": "TWD"},
    {"broker": "兆豐證券", "id": "00913",  "yf": "00913.TW",  "qty": 43000,  "cost": 48.78,  "curr": "TWD"},
    {"broker": "兆豐證券", "id": "00981A", "yf": "00981A.TW", "qty": 78000,  "cost": 19.97,  "curr": "TWD"},
    {"broker": "兆豐證券", "id": "00980A", "yf": "00980A.TW", "qty": 50000,  "cost": 17.57,  "curr": "TWD"},
    {"broker": "兆豐證券", "id": "00830",  "yf": "00830.TW",  "qty": 2000,   "cost": 61.10,  "curr": "TWD"},
    # 永豐證券 SinoPac (TWD)
    {"broker": "永豐證券", "id": "00981A", "yf": "00981A.TW", "qty": 1567,   "cost": 21.58,  "curr": "TWD"},
    {"broker": "永豐證券", "id": "0050",   "yf": "0050.TW",   "qty": 574,    "cost": 59.16,  "curr": "TWD"},
    {"broker": "永豐證券", "id": "統一奔騰", "yf": "FUND_UPAMC", "qty": 269.74, "cost": 741.47, "curr": "TWD"},
    # Firstrade 第一證券 (USD)
    {"broker": "Firstrade", "id": "MU",   "yf": "MU",        "qty": 5.947,  "cost": 0.01,   "curr": "USD"},
    {"broker": "Firstrade", "id": "MUU",  "yf": "MUU",       "qty": 1415,   "cost": 28.87,  "curr": "USD"},
    {"broker": "Firstrade", "id": "SOXL", "yf": "SOXL",      "qty": 581,    "cost": 178.61, "curr": "USD"},
]

def get_usd_twd():
    try:
        t = yf.Ticker("TWD=X")
        p = t.fast_info.last_price
        if p and p > 20:
            return float(p)
        h = t.history(period="5d")
        return float(h['Close'].iloc[-1])
    except Exception:
        return 32.5 # 備援匯率

def get_upamc_benteng_nav(fallback=741.47):
    # 嘗試從公開基金資訊網抓取統一奔騰基金最新淨值
    try:
        url = "https://moneydj.com"
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(url, headers=headers, timeout=10)
        res.encoding = "big5"
        match = re.search(r'最新淨值.*?(\d{3,4}\.\d{2})', res.text, re.S)
        if match:
            return float(match.group(1))
    except Exception:
        pass
    return fallback

def get_price(yf_code, fallback):
    if yf_code == "FUND_UPAMC":
        return get_upamc_benteng_nav(fallback)
    try:
        t = yf.Ticker(yf_code)
        p = t.fast_info.last_price
        if p and p > 0:
            return float(p)
        h = t.history(period="5d")
        if not h.empty:
            return float(h['Close'].iloc[-1])
    except Exception:
        pass
    return fallback

def main():
    fx_rate = get_usd_twd()
    tw_val, us_val_twd, total_cost_twd = 0.0, 0.0, 0.0

    for item in HOLDINGS:
        price = get_price(item['yf'], item['cost'])
        rate = fx_rate if item['curr'] == "USD" else 1.0
        mkt_twd = price * item['qty'] * rate
        cost_twd = item['cost'] * item['qty'] * rate
        
        total_cost_twd += cost_twd
        if item['curr'] == "TWD":
            tw_val += mkt_twd
        else:
            us_val_twd += mkt_twd

    total_assets = tw_val + us_val_twd
    total_pnl = total_assets - total_cost_twd

    csv_file = "asset_history.csv"
    new_row = pd.DataFrame([{
        "Date": TODAY_STR,
        "Recorded_At": TIME_STR,
        "Total_TWD": round(total_assets, 0),
        "TW_Assets_TWD": round(tw_val, 0),
        "US_Assets_TWD": round(us_val_twd, 0),
        "Total_Cost_TWD": round(total_cost_twd, 0),
        "Net_PnL_TWD": round(total_pnl, 0),
        "USD_TWD": round(fx_rate, 3)
    }])

    if os.path.exists(csv_file):
        df = pd.read_csv(csv_file)
        # 若今日已有紀錄則覆蓋更新為最新 15:00 數值
        df = df[df["Date"] != TODAY_STR]
        df = pd.concat([df, new_row], ignore_index=True)
    else:
        df = new_row

    df = df.sort_values("Date")
    df.to_csv(csv_file, index=False, encoding="utf-8-sig")
    print(f"[{TIME_STR}] 快照完成：總資產 {total_assets:,.0f} 元 (匯率 {fx_rate:.2f})")

if __name__ == "__main__":
    main()
