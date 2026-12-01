import os
import re
import requests
import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime, timezone, timedelta

TW_TZ = timezone(timedelta(hours=8))

# ================= 1. 頁面與手機排版設定 =================
st.set_page_config(
    page_title="現貨60/40＋微台避險終極戰情室",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="collapsed" # 手機預設收合側邊欄，單手操作最流暢
)

# ================= 2. 側邊欄：全方位參數與持倉控制台 =================
with st.sidebar:
    st.header("⚙️ 戰情室與風控控制台")
    
        
    st.subheader("0. 基金淨值微調")
    manual_benteng_nav = st.number_input("統一奔騰基金淨值 (備援用)", min_value=100.0, max_value=3000.0, value=741.47, step=0.5)

    st.subheader("1. 微台指 (1口) 空方避險狀態")
    has_tmf_short = st.toggle("目前持有「1口微台空單」", value=False, help="若已建立空單請開啟，系統將切換為監控解除避險/停損點")
    tmf_entry_price = st.number_input("微台空單進場點位", min_value=5000, max_value=60000, value=39500, step=10)
    tmf_max_profit = st.number_input("本波空單最高曾獲利點數", min_value=0, max_value=15000, value=0, step=50, help="用來自動計算保本單(600點)與移動鎖盈線(1500點)")
    tmf_stop_pts = st.slider("微台空單硬性停損點數 (每點10元)", 150, 600, 300, 50)

    st.divider()
    st.subheader("2. 非常態黑天鵝熔斷設定")
    enable_anomaly_guard = st.toggle("啟用非常態熔斷保護", value=True)
    nvda_shock_th = st.slider("NVDA/TSM 單日劇烈波動警戒 (%)", 4.0, 12.0, 6.5, 0.5)
    vix_alert_th = st.slider("VIX 恐慌指數警戒線", 18.0, 35.0, 25.0, 1.0)
    manual_event_lock = st.checkbox("手動啟動「重大事件冷靜期」", value=False, help="遇高層人事劇變、監管調查等突發事件時勾選，強制鎖死左側摸底")

    st.divider()
    st.subheader("3. 現貨 60/40 策略參數")
    dry_powder = st.number_input("手邊預備加碼現金 (萬元)", min_value=10, max_value=5000, value=100, step=10) * 10000
    rsi_oversold = st.slider("左側第1批 RSI 觸發門檻", 20, 45, 35, 1)
    bias_l1 = st.slider("左側第1批 月線負乖離 (%)", -15, -3, -6, 1)
    bias_l3 = st.slider("左側第3批 20週線極端負乖離 (%)", -25, -8, -12, 1)
    vol_shrink_ratio = st.slider("右側價穩量縮門檻 (均量倍數)", 0.3, 0.9, 0.65, 0.05)
    vol_breakout_ratio = st.slider("右側帶量突破門檻 (均量倍數)", 1.1, 2.5, 1.3, 0.1)
    breakout_days = st.slider("右側頸線週期 (交易日)", 10, 40, 20, 5)

    st.divider()
    st.subheader("4. 現有現貨持股張數")
    s_00685L = st.number_input("00685L 群益加權正2 (張)", value=565, step=1) * 1000
    s_00913 = st.number_input("00913 兆豐晶圓製造 (張)", value=43, step=1) * 1000
    s_00981A = st.number_input("00981A 主動統一增長 (張)", value=78, step=1) * 1000
    s_00980A = st.number_input("00980A 主動野村優選 (張)", value=50, step=1) * 1000
    s_00830 = st.number_input("00830 國泰費城半導體 (張)", value=2, step=1) * 1000

# ================= 3. 你的專屬持股清單 =================
PORTFOLIO = [
    # 兆豐證券 (TWD)
    {"broker": "兆豐證券", "id": "00685L", "yf_id": "00685L.TW", "name": "群益臺灣加權正2", "avg_cost": 7.79,   "shares": s_00685L, "curr": "TWD", "is_lev": True},
    {"broker": "兆豐證券", "id": "00913",  "yf_id": "00913.TW",  "name": "兆豐台灣晶圓製造", "avg_cost": 48.78,  "shares": s_00913,  "curr": "TWD", "is_lev": False},
    {"broker": "兆豐證券", "id": "00981A", "yf_id": "00981A.TW", "name": "主動統一台股增長", "avg_cost": 19.97,  "shares": s_00981A, "curr": "TWD", "is_lev": False},
    {"broker": "兆豐證券", "id": "00980A", "yf_id": "00980A.TW", "name": "主動野村臺灣優選", "avg_cost": 17.57,  "shares": s_00980A, "curr": "TWD", "is_lev": False},
    {"broker": "兆豐證券", "id": "00830",  "yf_id": "00830.TW",  "name": "國泰費城半導體",   "avg_cost": 61.10,  "shares": s_00830,  "curr": "TWD", "is_lev": False},
    # 永豐證券 SinoPac (TWD)
    {"broker": "永豐證券", "id": "00981A", "yf_id": "00981A.TW", "name": "主動統一台股增長(零)", "avg_cost": 21.58, "shares": 1567,   "curr": "TWD", "is_lev": False},
    {"broker": "永豐證券", "id": "0050",   "yf_id": "0050.TW",   "name": "元大台灣50(零)",   "avg_cost": 59.16,  "shares": 574,    "curr": "TWD", "is_lev": False},
    {"broker": "永豐證券", "id": "統一奔騰", "yf_id": "FUND_UPAMC", "name": "統一奔騰基金",    "avg_cost": 741.47, "shares": 269.74, "curr": "TWD", "is_lev": False},
    # Firstrade 第一證券 (USD)
    {"broker": "Firstrade", "id": "MU",   "yf_id": "MU",        "name": "Micron RSU",       "avg_cost": 0.01,   "shares": 5.947,  "curr": "USD", "is_lev": False},
    {"broker": "Firstrade", "id": "MUU",  "yf_id": "MUU",       "name": "Direxion 2X MU",   "avg_cost": 28.87,  "shares": 1415,   "curr": "USD", "is_lev": True},
    {"broker": "Firstrade", "id": "SOXL", "yf_id": "SOXL",      "name": "Direxion 3X Semi", "avg_cost": 178.61, "shares": 581,    "curr": "USD", "is_lev": True},
]

# ================= 4. 核心數據與指標計算模組 =================
@st.cache_data(ttl=300)
def get_fx_rate():
    try:
        t = yf.Ticker("TWD=X")
        p = t.fast_info.last_price
        if p and p > 20:
            return round(float(p), 3)
        h = t.history(period="5d")
        return round(float(h['Close'].iloc[-1]), 3)
    except Exception:
        return 32.5

@st.cache_data(ttl=600)
def fetch_upamc_nav(fallback):
    try:
        url = "https://moneydj.com"
        res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        res.encoding = "big5"
        match = re.search(r'最新淨值.*?(\d{3,4}\.\d{2})', res.text, re.S)
        if match:
            return float(match.group(1))
    except Exception:
        pass
    return fallback

@st.cache_data(ttl=3600)
def build_reconstructed_history(fx_now):
    real_df = pd.read_csv("asset_history.csv") if os.path.exists("asset_history.csv") else pd.DataFrame()
    tickers = ["00685L.TW", "00913.TW", "00980A.TW", "00830.TW", "0050.TW", "MU", "MUU", "SOXL", "TWD=X"]
    hist_close = yf.download(tickers, period="2y", progress=False)['Close']
    if hist_close.empty:
        return real_df
    hist_close = hist_close.ffill().bfill()
    fx_s = hist_close["TWD=X"] if "TWD=X" in hist_close else fx_now
    tw_series = (
        hist_close["00685L.TW"] * 485000 + hist_close["00913.TW"] * 43000 +
        hist_close["00980A.TW"] * 50000 + hist_close["00830.TW"] * 2000 +
        hist_close["0050.TW"] * 574 + (78000 + 1567) * 20.0 + 269.74 * 741.47
    )
    us_series = (hist_close["MU"] * 5.947 + hist_close["MUU"] * 1415 + hist_close["SOXL"] * 581) * fx_s
    sim_df = pd.DataFrame({
        "Date": hist_close.index.strftime("%Y-%m-%d"),
        "Total_TWD": (tw_series + us_series).round(0),
        "TW_Assets_TWD": tw_series.round(0),
        "US_Assets_TWD": us_series.round(0),
        "Source": "歷史模擬還原"
    }).dropna()
    if not real_df.empty:
        real_df["Source"] = "每日15:00真實快照"
        sim_df = sim_df[~sim_df["Date"].isin(real_df["Date"])]
        return pd.concat([sim_df, real_df[["Date", "Total_TWD", "TW_Assets_TWD", "US_Assets_TWD", "Source"]]], ignore_index=True).sort_values("Date")
    return sim_df

def calc_rsi(series, period=14):
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

@st.cache_data(ttl=120)
def check_anomaly_regime(shock_th, vix_th):
    alerts = []
    metrics = {}
    targets = {"NVDA": "輝達", "TSM": "台積電ADR", "^VIX": "恐慌指數VIX"}
    for sym, label in targets.items():
        try:
            t = yf.Ticker(sym)
            h = t.history(period="5d")
            if len(h) >= 2:
                curr = h['Close'].iloc[-1]
                prev = h['Close'].iloc[-2]
                chg = (curr - prev) / prev * 100
                amp = (h['High'].iloc[-1] - h['Low'].iloc[-1]) / prev * 100
                metrics[sym] = {"price": round(curr, 2), "chg": round(chg, 2), "amp": round(amp, 2)}
                if sym in ["NVDA", "TSM"] and (abs(chg) >= shock_th or amp >= shock_th * 1.3):
                    alerts.append(f"⚠️ {label}({sym}) 劇烈異常波動：漲跌 {chg:+.2f}% / 振幅 {amp:.1f}%")
                elif sym == "^VIX" and (curr >= vix_th or chg >= 18.0):
                    alerts.append(f"⚠️ 恐慌指數 VIX 飆升至 {curr:.2f} ({chg:+.1f}%)，系統性風險升高")
        except Exception:
            continue
    return alerts, metrics

@st.cache_data(ttl=60)
def analyze_ticker(yf_ticker, b_days=20):
    if yf_ticker == "FUND_UPAMC":
        return {"price": fetch_upamc_nav(manual_benteng_nav), "day_chg": 0.0, "is_fund": True, "hist": None}

    try:
        ticker = yf.Ticker(yf_ticker)
        hist = ticker.history(period="1y")
        if hist.empty or len(hist) < 105:
            return None

        fast_info = ticker.fast_info
        curr_p = fast_info.last_price if hasattr(fast_info, 'last_price') and fast_info.last_price else hist['Close'].iloc[-1]
        prev_c = fast_info.previous_close if hasattr(fast_info, 'previous_close') and fast_info.previous_close else hist['Close'].iloc[-2]
        day_chg = (curr_p - prev_c) / prev_c * 100

        close = hist['Close']
        vol = hist['Volume']
        low = hist['Low']
        high = hist['High']

        ma5 = close.rolling(5).mean().iloc[-1]
        ma10 = close.rolling(10).mean().iloc[-1]
        ma20 = close.rolling(20).mean().iloc[-1]
        ma60 = close.rolling(60).mean().iloc[-1]
        ma60_5d_ago = close.rolling(60).mean().iloc[-6]
        ma100 = close.rolling(100).mean().iloc[-1] # 約 20 週均線
        rsi14 = calc_rsi(close, 14).iloc[-1]

        bias_20d = (curr_p - ma20) / ma20 * 100
        bias_60d = (curr_p - ma60) / ma60 * 100
        bias_20w = (curr_p - ma100) / ma100 * 100

        vol_ma20 = vol.rolling(20).mean().iloc[-1]
        recent_3d_vol = vol.tail(3).mean()
        curr_vol = vol.iloc[-1]
        vol_shrink = recent_3d_vol / vol_ma20 if vol_ma20 > 0 else 1.0
        vol_surge = curr_vol / vol_ma20 if vol_ma20 > 0 else 1.0

        neckline_high = high.iloc[-(b_days+1):-1].max()
        support_low = low.iloc[-(b_days+1):-1].min()
        recent_3d_low = low.tail(3).min()

        return {
            "price": round(float(curr_p), 2),
            "day_chg": round(float(day_chg), 2),
            "ma5": round(float(ma5), 2),
            "ma10": round(float(ma10), 2),
            "ma20": round(float(ma20), 2),
            "ma60": round(float(ma60), 2),
            "is_ma60_down": bool(ma60 < ma60_5d_ago),
            "ma20w": round(float(ma100), 2),
            "rsi14": round(float(rsi14), 1),
            "bias_20d": round(float(bias_20d), 2),
            "bias_60d": round(float(bias_60d), 2),
            "bias_20w": round(float(bias_20w), 2),
            "vol_shrink": round(float(vol_shrink), 2),
            "vol_surge": round(float(vol_surge), 2),
            "neckline": round(float(neckline_high), 2),
            "support": round(float(support_low), 2),
            "no_new_low": bool(recent_3d_low >= support_low),
            "hist": hist.tail(90)
        }
    except Exception:
        return None

# ================= 5. 低頻率微台 (1口) 避險策略引擎 =================
def get_tmf_hedge_signal(taiex_data, is_anomaly, has_short, entry_p, max_profit_pts, stop_pts, v_shrink):
    if not taiex_data:
        return "⚪ 大盤數據載入中", "請點擊重新整理", "#607D8B"

    idx_p = taiex_data['price']
    contract_val = idx_p * 10
    unrealized_pts = (entry_p - idx_p) if has_short else 0
    unrealized_twd = unrealized_pts * 10

    ma20 = taiex_data['ma20']
    ma60 = taiex_data['ma60']
    is_death_cross = ma20 < ma60
    is_ma60_down = taiex_data['is_ma60_down']
    bias_60d = taiex_data['bias_60d']
    bias_20w = taiex_data['bias_20w']

    # 軌道 B 條件：破季線 2% + 月季線死叉 + 季線下彎 + 20週線負乖離未超跌(-10%以內防追空)
    is_bear_confirmed = (bias_60d <= -2.0) and is_death_cross and is_ma60_down and (bias_20w > -10.0)
    is_oversold_chase_lock = (bias_60d <= -2.0) and is_death_cross and (bias_20w <= -10.0)

    # --- 情境 A：已開啟「1 口微台空單避險」 ---
    if has_short:
        effective_stop_price = entry_p + stop_pts
        trailing_msg = f"硬性停損 {effective_stop_price:,.0f}"
        
        if max_profit_pts >= 1500:
            trailing_stop_pts = max_profit_pts * 0.7
            effective_stop_price = entry_p - trailing_stop_pts
            trailing_msg = f"移動鎖盈線 {effective_stop_price:,.0f} (保底賺 {trailing_stop_pts:.0f}點)"
        elif max_profit_pts >= 600:
            effective_stop_price = entry_p
            trailing_msg = f"已啟動保本單 (成本 {entry_p:,.0f})"

        if idx_p >= effective_stop_price:
            return (
                "⚪ 【解除避險：微台空單平倉（停損／保本／鎖盈）】",
                f"指數觸及 {effective_stop_price:,.0f}！目前損益 {unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f}元)，立即平空回歸現貨多頭。",
                "#B0BEC5"
            )
        elif idx_p > ma20 or (idx_p > taiex_data['ma10'] and taiex_data['no_new_low'] and taiex_data['vol_shrink'] <= v_shrink):
            return (
                "🟢 【解除避險：微台空單獲利平倉】空方力道竭盡／站回月線！",
                f"空單未實現損益 {unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f}元)。波段風險解除，建議平空鎖利並轉為現貨買盤。",
                "#00E676"
            )
        else:
            return (
                f"🛡️ 【微台 1 口空單避險啟動中】目前損益：{unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f} 元)",
                f"防守線：{trailing_msg} ｜ 解除避險線：大盤站回月線 ({ma20:,.0f}) 或量縮不破低",
                "#FF9100"
            )

    # --- 情境 B：平時「微台空手休眠模式」 ---
    else:
        if is_anomaly and taiex_data['day_chg'] <= -2.8 and idx_p < ma20:
            return (
                "🚨 【喚醒啟動：放空 1 口微台指】觸發「黑天鵝突襲」最高級別警報！",
                f"美股龍頭/VIX 異常且台股重挫 {taiex_data['day_chg']:.2f}% 破月線，立即建立 1 口微台空單 (合約價值約 {contract_val:,.0f} 元) 避險！",
                "#FF1744"
            )
        elif is_bear_confirmed:
            return (
                "🟠 【喚醒啟動：放空 1 口微台指】中長線「空方架構正式確立」！",
                f"指數跌破季線 {abs(bias_60d):.1f}% 且月季線死叉、季線下彎。啟動 1 口微台波段避險，保護 00685L 與現貨。",
                "#FF9100"
            )
        elif is_oversold_chase_lock:
            return (
                "🔒 【防追空保護鎖定】空方確立但短線已超跌 (20週乖離 {bias_20w:.1f}%)",
                "為避免空在恐慌地板上，放棄啟動微台空單，改為專注觀察下方現貨 60% 左側分批低接買點！",
                "#2979FF"
            )
        else:
            status_detail = f"距季線 ({ma60:,.0f}) 緩衝：{bias_60d:+.1f}% ｜ 20週乖離：{bias_20w:+.1f}%"
            if is_death_cross:
                status_detail += "（⚠️ 月季線已死叉，警戒觀察中）"
            else:
                status_detail += "（多頭架構完整，無需期貨避險）"
            return (
                "💤 【微台空手休眠中】未達黑天鵝或空方確立門檻",
                f"加權指數 {idx_p:,.0f} ｜ {status_detail}",
                "#37474F"
            )

# ================= 6. 現貨 60/40 策略引擎 =================
def get_60_40_signal(data, is_lev, rsi_th, b_l1, b_l3, v_shrink, v_break, budget, is_anomaly_active):
    if not data:
        return "⚪ 載入中", "請點擊上方重新整理", "#888888"

    p = data['price']
    mult = 1.6 if is_lev else 1.0
    adj_b_l1 = b_l1 * mult
    adj_b_l3 = b_l3 * mult
    batch_cash = budget * 0.2
    est_shares = int(batch_cash // (p * 1000))

    if p > data['neckline'] and data['vol_surge'] >= v_break:
        return (
            f"🔥 【右側第2批 (20%)】帶量突破頸線 {data['neckline']}！",
            f"量能達均量 {data['vol_surge']}倍，建議打出最後 20% ({batch_cash:,.0f}元 / 約 {est_shares} 張)",
            "#FF1744"
        )
    elif p > data['ma10'] and data['no_new_low'] and data['vol_shrink'] <= v_shrink and p < data['ma20']:
        return (
            f"🟢 【右側第1批 (20%)】價穩量縮＋回測前低 {data['support']} 不破",
            f"量縮至均量 {data['vol_shrink']}倍且站回10日線，建議投入右側首筆 20% ({batch_cash:,.0f}元 / 約 {est_shares} 張)",
            "#00E676"
        )

    is_left_triggered = (data['bias_20w'] <= adj_b_l3) or (p <= data['ma60'] and data['rsi14'] <= (rsi_th - 4)) or (data['bias_20d'] <= adj_b_l1 and data['rsi14'] <= rsi_th)
    if is_left_triggered and is_anomaly_active:
        return (
            "🛑 【非常態熔斷鎖定】已達左側超賣區，但系統強制暫停現貨接刀！",
            "請先透過上方「微台 1 口空單」進行避險，保留現金等待右側訊號出現",
            "#FF5252"
        )

    if data['bias_20w'] <= adj_b_l3:
        return (
            f"🟠 【左側第3批 (20%)】極端超賣黃金坑 (20週乖離 {data['bias_20w']}%)",
            f"左側 60% 最後一批！建議買進 {batch_cash:,.0f}元 (約 {est_shares} 張)",
            "#FF9100"
        )
    elif p <= data['ma60'] and data['rsi14'] <= (rsi_th - 4):
        return (
            f"🟣 【左側第2批 (20%)】回測季線 ({data['ma60']}) 且 RSI={data['rsi14']}",
            f"觸及中期支撐，建議分批加碼第2筆 20% ({batch_cash:,.0f}元 / 約 {est_shares} 張)",
            "#D500F9"
        )
    elif data['bias_20d'] <= adj_b_l1 and data['rsi14'] <= rsi_th:
        return (
            f"🔵 【左側第1批 (20%)】跌破月線進入超賣區 (月乖離 {data['bias_20d']}%)",
            f"啟動左側摸底首筆試單 20% ({batch_cash:,.0f}元 / 約 {est_shares} 張)",
            "#2979FF"
        )

    dist_to_neck = (data['neckline'] - p) / p * 100
    return (
        "⏸️ 【趨勢續抱 / 耐心等待區間】未觸發加碼點",
        f"距右側突破頸線({data['neckline']})差 {dist_to_neck:+.1f}% ｜ 持續監控量價結構",
        "#78909C"
    )

# ================= 7. 歷史回測引擎 (支援 10~20 年真實數據模擬) =================
@st.cache_data(ttl=3600)
def run_tmf_historical_backtest(years_back=20, stop_pct=2.2):
    df = yf.Ticker("^TWII").history(period="max")
    if df.empty:
        return None, None
    
    cutoff_date = df.index[-1] - pd.DateOffset(years=years_back)
    df = df[df.index >= cutoff_date].copy()
    
    df['pct_chg'] = df['Close'].pct_change() * 100
    df['ma5'] = df['Close'].rolling(5).mean()
    df['ma10'] = df['Close'].rolling(10).mean()
    df['ma20'] = df['Close'].rolling(20).mean()
    df['ma60'] = df['Close'].rolling(60).mean()
    df['ma60_prev10'] = df['ma60'].shift(10)
    df['ma100'] = df['Close'].rolling(100).mean()
    
    df['bias_60d'] = (df['Close'] - df['ma60']) / df['ma60'] * 100
    df['bias_20w'] = (df['Close'] - df['ma100']) / df['ma100'] * 100
    df = df.dropna().copy()
    
    trades = []
    in_position = False
    entry_date = None
    entry_price = 0.0
    entry_reason = ""
    max_fav_pct = 0.0
    hold_days = 0
    
    equity_curve = []
    cum_pts = 0.0
    
    for i in range(1, len(df)):
        row = df.iloc[i]
        date_str = df.index[i].strftime("%Y-%m-%d")
        close_p = row['Close']
        high_p = row['High']
        low_p = row['Low']
        
        if not in_position:
            cond_black_swan = (row['pct_chg'] <= -4.0) and (close_p < row['ma60']) and (row['bias_20w'] > -12.0)
            cond_bear = (row['bias_60d'] <= -2.8) and (row['ma5'] < row['ma20'] < row['ma60']) and (row['ma60'] < row['ma60_prev10']) and (row['bias_20w'] > -10.0)
            
            if cond_black_swan or cond_bear:
                in_position = True
                entry_date = date_str
                entry_price = close_p
                max_fav_pct = 0.0
                hold_days = 0
                entry_reason = "🚨黑天鵝重挫破季線" if cond_black_swan else "🟠均線空頭排列確立"
        else:
            hold_days += 1
            current_fav_pct = (entry_price - low_p) / entry_price * 100
            if current_fav_pct > max_fav_pct:
                max_fav_pct = current_fav_pct
                
            stop_price = entry_price * (1 + stop_pct / 100)
            exit_reason = ""
            exit_price = close_p
            
            if max_fav_pct >= 5.0:
                stop_price = entry_price * (1 - (max_fav_pct * 0.72) / 100)
            elif max_fav_pct >= 2.5:
                stop_price = entry_price
                
            if high_p >= stop_price:
                exit_price = stop_price
                if max_fav_pct >= 5.0:
                    exit_reason = "💰移動鎖盈出場(保底72%利潤)"
                elif max_fav_pct >= 2.5:
                    exit_reason = "🛡️保本單平倉出場"
                else:
                    exit_reason = f"⚪觸及 {stop_pct}% 停損出場"
            elif close_p > row['ma20']:
                exit_price = close_p
                exit_reason = "🟢大盤重新站回月線平倉"
            elif hold_days >= 15 and max_fav_pct < 2.5:
                exit_price = close_p
                exit_reason = "⏳跌勢停滯超時平倉"
                
            if exit_reason:
                pnl_pts = entry_price - exit_price
                cum_pts += pnl_pts
                trades.append({
                    "進場日期": entry_date,
                    "進場點位": round(entry_price, 1),
                    "觸發原因": entry_reason,
                    "出場日期": date_str,
                    "出場點位": round(exit_price, 1),
                    "平倉原因": exit_reason,
                    "損益點數": round(pnl_pts, 1),
                    "損益金額(台幣)": round(pnl_pts * 10, 0)
                })
                in_position = False
                
        equity_curve.append({"Date": df.index[i], "Cum_TWD": cum_pts * 10, "Index": close_p})
        
    return pd.DataFrame(trades), pd.DataFrame(equity_curve)

# ================= 8. 主畫面渲染與分頁導覽 =================
st.title("🛡️ 現貨60/40 ＋ 微台避險終極戰情室")
st.caption(f"更新時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}｜低頻率尾端保險 ＋ 左右側金字塔建倉")

# 四大分頁切換 (新增跨市場資產總覽與日/月/年折線圖)
fx_rate = get_fx_rate()

tot_cost_twd, tot_val_twd, tw_val_twd, us_val_twd, lev_val_twd = 0.0, 0.0, 0.0, 0.0, 0.0
all_rows = []
for item in PORTFOLIO:
    d_item = analyze_ticker(item['yf_id'], breakout_days)
    cp_item = d_item['price'] if d_item else item['avg_cost']
    rate = fx_rate if item['curr'] == "USD" else 1.0
    c_twd = item['avg_cost'] * item['shares'] * rate
    m_twd = cp_item * item['shares'] * rate
    tot_cost_twd += c_twd
    tot_val_twd += m_twd
    if item['curr'] == "TWD":
        tw_val_twd += m_twd
    else:
        us_val_twd += m_twd
    if item['is_lev']:
        lev_val_twd += m_twd
    all_rows.append({
        **item, "cp": cp_item, "chg": d_item['day_chg'] if d_item else 0.0,
        "m_twd": m_twd, "prof_twd": m_twd - c_twd,
        "prof_pct": ((m_twd - c_twd) / c_twd * 100 if c_twd > 0 else 0),
        "d": d_item
    })

tab_asset, tab_live, tab_backtest, tab_chart = st.tabs([
    "💎 資產總覽與折線圖",
    "🎯 盤中即時戰情", 
    "📊 20年歷史回測驗證", 
    "📈 持股防線線圖"
])

with tab_asset:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("💰 跨市場總資產 (台幣)", f"${tot_val_twd:,.0f}", f"{tot_val_twd - tot_cost_twd:+,.0f} ({(tot_val_twd - tot_cost_twd)/tot_cost_twd*100:+.2f}%)")
    c2.metric("🇹🇼 台股 (兆豐+永豐)", f"${tw_val_twd:,.0f}", f"佔比 {tw_val_twd/tot_val_twd*100:.1f}%")
    c3.metric("🇺🇸 美股 (Firstrade)", f"${us_val_twd:,.0f}", f"匯率 {fx_rate} ({us_val_twd/tot_val_twd*100:.1f}%)")
    c4.metric("⚡ 槓桿ETF總佔比", f"{lev_val_twd/tot_val_twd*100:.1f}%", f"市值 ${lev_val_twd:,.0f}")

    col_t1, col_t2 = st.columns([3, 1])
    with col_t1:
        timeframe = st.radio("📅 切換資產折線圖週期 (每日15:00基準)：", ["日線", "月線", "年線"], horizontal=True)
    with col_t2:
        if st.button("📸 立即手動補記一筆資產"):
            now_str = datetime.now(TW_TZ).strftime("%Y-%m-%d")
            time_str = datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M")
            new_snap = pd.DataFrame([{
                "Date": now_str, "Recorded_At": time_str,
                "Total_TWD": round(tot_val_twd, 0), "TW_Assets_TWD": round(tw_val_twd, 0),
                "US_Assets_TWD": round(us_val_twd, 0), "Total_Cost_TWD": round(tot_cost_twd, 0),
                "Net_PnL_TWD": round(tot_val_twd - tot_cost_twd, 0), "USD_TWD": fx_rate
            }])
            if os.path.exists("asset_history.csv"):
                old = pd.read_csv("asset_history.csv")
                new_snap = pd.concat([old[old["Date"] != now_str], new_snap], ignore_index=True)
            new_snap.to_csv("asset_history.csv", index=False, encoding="utf-8-sig")
            st.cache_data.clear()
            st.success(f"已紀錄 {time_str} 總資產：${tot_val_twd:,.0f}")

    df_hist = build_reconstructed_history(fx_rate)
    if not df_hist.empty:
        df_plot = df_hist.copy()
        df_plot["Date_dt"] = pd.to_datetime(df_plot["Date"])
        df_plot = df_plot.set_index("Date_dt").sort_index()
        if timeframe == "日線":
            df_view = df_plot.tail(60).reset_index()
            x_col = "Date"
        elif timeframe == "月線":
            df_view = df_plot.resample("ME").last().dropna().reset_index()
            df_view["Month"] = df_view["Date_dt"].dt.strftime("%Y-%m")
            x_col = "Month"
        else:
            df_view = df_plot.resample("YE").last().dropna().reset_index()
            df_view["Year"] = df_view["Date_dt"].dt.strftime("%Y年")
            x_col = "Year"

        fig_asset = go.Figure()
        fig_asset.add_trace(go.Scatter(x=df_view[x_col], y=df_view["Total_TWD"], mode="lines+markers", name="總資產(台幣)", line=dict(color="#00E676", width=3), fill="tozeroy", fillcolor="rgba(0, 230, 118, 0.1)"))
        fig_asset.add_trace(go.Scatter(x=df_view[x_col], y=df_view["TW_Assets_TWD"], mode="lines", name="台股部位", line=dict(color="#2979FF", width=1.8, dash="dot")))
        fig_asset.add_trace(go.Scatter(x=df_view[x_col], y=df_view["US_Assets_TWD"], mode="lines", name="美股部位", line=dict(color="#FF9100", width=1.8, dash="dot")))
        fig_asset.add_hline(y=tot_cost_twd, line_dash="dash", line_color="#FFFFFF", annotation_text=f"總成本 ${tot_cost_twd:,.0f}")
        fig_asset.update_layout(title=f"跨市場總資產變化折線圖 ({timeframe})", height=360, margin=dict(t=40, b=20, l=10, r=10), hovermode="x unified")
        st.plotly_chart(fig_asset, use_container_width=True)

    st.subheader("📋 三券商全持股明細一覽")
    df_show = pd.DataFrame([
        {
            "券商": r["broker"], "標的": f"{r['id']} {r['name']}", "幣別": r["curr"],
            "現價": r["cp"], "均價": r["avg_cost"], "股數/單位": r["shares"],
            "台幣市值": round(r["m_twd"]), "台幣損益": round(r["prof_twd"]),
            "報酬率": f"{r['prof_pct']:+.1f}%"
        } for r in all_rows
    ])
    st.dataframe(df_show, use_container_width=True, hide_index=True)

# -------------------- 分頁 1：盤中即時戰情 --------------------
with tab_live:
    if st.button("🔄 盤中即時更新美股風向、加權指數與 60/40 策略"):
        st.cache_data.clear()
        st.rerun()

    alerts, us_metrics = check_anomaly_regime(nvda_shock_th, vix_alert_th)
    if manual_event_lock:
        alerts.insert(0, "🔒 已手動開啟「重大事件冷靜期」：凍結現貨左側接刀")
    is_anomaly_active = enable_anomaly_guard and (len(alerts) > 0)

    if is_anomaly_active:
        st.markdown(f"""
        <div style="background-color:#4A1010; border:2px solid #FF1744; border-radius:12px; padding:14px; margin-bottom:14px;">
            <div style="font-size:17px; font-weight:bold; color:#FF8A80;">🚨 【非常態交易監測模式觸發｜啟動黑天鵝熔斷】</div>
            <div style="font-size:13px; color:#FFFFFF; margin-top:5px;">{"<br>".join(alerts)}</div>
        </div>
        """, unsafe_allow_html=True)
    else:
        nvda_str = f"NVDA: {us_metrics.get('NVDA',{}).get('chg','N/A')}%" if 'NVDA' in us_metrics else ""
        tsm_str = f"TSM ADR: {us_metrics.get('TSM',{}).get('chg','N/A')}%" if 'TSM' in us_metrics else ""
        vix_str = f"VIX: {us_metrics.get('^VIX',{}).get('price','N/A')}" if '^VIX' in us_metrics else ""
        st.markdown(f"""
        <div style="background-color:#0D2818; border:1px solid #00E676; border-radius:10px; padding:10px 14px; margin-bottom:14px;">
            <span style="font-size:14px; font-weight:bold; color:#00E676;">✅ 市場波動常態（現貨 60/40 策略正常運作）</span>
            <span style="font-size:12px; color:#B9F6CA; float:right;">{nvda_str} ｜ {tsm_str} ｜ {vix_str}</span>
        </div>
        """, unsafe_allow_html=True)

    # 微台 1 口空方避險指揮中心
    taiex_d = analyze_ticker("^TWII", breakout_days)
    tmf_sig, tmf_adv, tmf_col = get_tmf_hedge_signal(
        taiex_d, is_anomaly_active, has_tmf_short, tmf_entry_price, tmf_max_profit, tmf_stop_pts, vol_shrink_ratio
    )
    idx_str = f"{taiex_d['price']:,.0f} ({taiex_d['day_chg']:+.2f}%)" if taiex_d else "載入中"

    st.markdown(f"""
    <div style="background-color:#1C2331; border:2px solid {tmf_col}; border-radius:12px; padding:16px; margin-bottom:16px;">
        <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:17px; font-weight:bold; color:#FFD54F;">⚔️ 微型臺指期貨 (1口) 低頻率避險監控</span>
            <span style="font-size:15px; font-weight:bold; color:#FFFFFF;">加權指數：{idx_str}</span>
        </div>
        <div style="margin-top:8px; font-size:15px; font-weight:bold; color:{tmf_col};">{tmf_sig}</div>
        <div style="font-size:13px; color:#E0E0E0; margin-top:4px;">👉 {tmf_adv}</div>
    </div>
    """, unsafe_allow_html=True)

    # 現貨部位計算
    rows = []
    tot_cost, tot_val, lev_val = 0, 0, 0
        for item in [x for x in PORTFOLIO if x['curr'] == 'TWD' and x['yf_id'] != 'FUND_UPAMC']:
        d = analyze_ticker(item['yf_id'], breakout_days)
        cp = d['price'] if d else item['avg_cost']
        c_tot = item['avg_cost'] * item['shares']
        m_val = cp * item['shares']
        prof = m_val - c_tot
        prof_pct = (prof / c_tot * 100) if c_tot > 0 else 0
        sig, adv, col = get_60_40_signal(d, item['is_lev'], rsi_oversold, bias_l1, bias_l3, vol_shrink_ratio, vol_breakout_ratio, dry_powder, is_anomaly_active)

        tot_cost += c_tot
        tot_val += m_val
        if item['is_lev']:
            lev_val += m_val

        rows.append({
            **item, "cp": cp, "chg": d['day_chg'] if d else 0, "m_val": m_val, 
            "prof": prof, "prof_pct": prof_pct, "sig": sig, "adv": adv, "col": col, "d": d
        })

    c1, c2, c3 = st.columns(3)
    c1.metric("💰 現貨總市值", f"${tot_val:,.0f}", f"{tot_val-tot_cost:+,.0f} ({(tot_val-tot_cost)/tot_cost*100:+.2f}%)")
    c2.metric("⚡ 00685L 正2佔比", f"{lev_val/tot_val*100:.1f}%", "目標 50% (槓桿核心)")
    c3.metric("💵 單批加碼基準 (20%)", f"${dry_powder*0.2:,.0f}", f"預備金 ${dry_powder:,.0f}")

    st.divider()

    for r in rows:
        d = r['d']
        tech_line = f"RSI: {d['rsi14']} | 量比: {d['vol_shrink']}x | 頸線: {d['neckline']} | 前低: {d['support']}" if d else "載入中"
        chg_color = '#FF5252' if r['chg'] > 0 else '#00E676'
        prof_color = '#FF5252' if r['prof'] > 0 else '#00E676'
        st.markdown(f"""
        <div style="background-color:#161B22; padding:16px; border-radius:12px; border-left: 6px solid {r['col']}; margin-bottom:14px;">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <span style="font-size:18px; font-weight:bold; color:#FFFFFF;">{r['id']} {r['name']}</span>
                <span style="font-size:16px; font-weight:bold; color:{chg_color};">
                    {r['cp']} ({r['chg']:+.2f}%)
                </span>
            </div>
            <div style="margin-top:8px; font-size:15px; font-weight:bold; color:{r['col']};">{r['sig']}</div>
            <div style="font-size:13px; color:#E0E0E0; margin-top:4px;">👉 {r['adv']}</div>
            <div style="font-size:12px; color:#90CAF9; margin-top:8px; background-color:#0D1117; padding:6px 10px; border-radius:6px;">
                📊 盤中指標：{tech_line}
            </div>
            <div style="font-size:12px; color:#8B949E; margin-top:8px; display:flex; justify-content:space-between;">
                <span>均價 {r['avg_cost']} ｜ 持有 {r['shares']//1000} 張</span>
                <span style="color:{prof_color}; font-weight:bold;">
                    損益: {r['prof']:+,.0f} ({r['prof_pct']:+.1f}%)
                </span>
            </div>
        </div>
        """, unsafe_allow_html=True)

# -------------------- 分頁 2：20年歷史回測驗證 --------------------
with tab_backtest:
    st.subheader("📊 微台 (1口) 低頻率空單避險：歷史真實回測驗證")
    st.caption("使用臺灣加權指數 (^TWII) 真實歷史日 K 線，驗證「黑天鵝突襲 ＋ 季線空方確立 ＋ 20週線防追空 ＋ 移動鎖盈」之實際表現。")
    
    bt_years = st.radio("選擇回測時間跨度：", [5, 10, 20], index=2, horizontal=True, format_func=lambda x: f"過去 {x} 年")
    
    with st.spinner("正在運算歷史大盤回測數據..."):
                df_trades, df_eq = run_tmf_historical_backtest(years_back=bt_years, stop_pct=2.2)
        
    if df_trades is not None and not df_trades.empty:
        total_trades = len(df_trades)
        win_trades = len(df_trades[df_trades['損益點數'] > 0])
        win_rate = (win_trades / total_trades) * 100
        total_pts = df_trades['損益點數'].sum()
        total_twd = df_trades['損益金額(台幣)'].sum()
        avg_win = df_trades[df_trades['損益點數'] > 0]['損益點數'].mean() if win_trades > 0 else 0
        avg_loss = df_trades[df_trades['損益點數'] <= 0]['損益點數'].mean() if (total_trades - win_trades) > 0 else 0

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("🎯 總觸發次數", f"{total_trades} 次", f"平均每年 {total_trades/bt_years:.1f} 次")
        m2.metric("🏆 歷史勝率", f"{win_rate:.1f}%", f"{win_trades} 勝 / {total_trades - win_trades} 敗")
        m3.metric("💰 1口微台累積淨利", f"${total_twd:+,.0f}", f"累積 {total_pts:+,.0f} 點")
        m4.metric("⚖️ 平均賺賠比", f"{abs(avg_win/avg_loss):.2f} 倍" if avg_loss != 0 else "∞", f"均賺 {avg_win:.0f}點 / 均賠 {avg_loss:.0f}點")

        # 繪製累積避險獲利曲線
        fig_eq = go.Figure()
        fig_eq.add_trace(go.Scatter(
            x=df_eq['Date'], y=df_eq['Cum_TWD'],
            mode='lines', name='微台 1 口累積避險損益 (台幣)',
            line=dict(color='#00E676', width=2.5), fill='tozeroy', fillcolor='rgba(0, 230, 118, 0.1)'
        ))
        fig_eq.update_layout(
            title=f"過去 {bt_years} 年微台 1 口空單避險累積損益曲線 (台幣)",
            height=320, margin=dict(t=40, b=20, l=10, r=10),
            yaxis_title="累積損益 (元)"
        )
        st.plotly_chart(fig_eq, use_container_width=True)

        st.subheader("📜 歷史每一筆模擬進出場明細表（最新排序在最上方）")
        st.dataframe(df_trades.iloc[::-1], use_container_width=True, hide_index=True)
    else:
        st.warning("歷史數據載入異常或該區間無觸發交易，請稍後再試。")

# -------------------- 分頁 3：持股技術防線線圖 --------------------
with tab_chart:
    st.subheader("📈 個股與 ETF 頸線突破、前低支撐與成本線")
    sel = st.selectbox("選擇標的檢視關鍵價位：", [f"{r['id']} {r['name']}" for r in rows])
    target = next(r for r in rows if f"{r['id']} {r['name']}" == sel)

    if target['d'] is not None:
        df_h = target['d']['hist']
        fig = go.Figure()
        fig.add_trace(go.Candlestick(
            x=df_h.index, open=df_h['Open'], high=df_h['High'], low=df_h['Low'], close=df_h['Close'],
            name='日K線', increasing_line_color='#FF5252', decreasing_line_color='#00E676'
        ))
        fig.add_hline(y=target['d']['neckline'], line_dash="dash", line_color="#FF9100", annotation_text=f"右側突破頸線 {target['d']['neckline']}")
        fig.add_hline(y=target['d']['support'], line_dash="dash", line_color="#2979FF", annotation_text=f"回測防守前低 {target['d']['support']}")
        fig.add_hline(y=target['avg_cost'], line_dash="dot", line_color="#FFFFFF", annotation_text=f"你的均價 {target['avg_cost']}")
        fig.update_layout(height=380, margin=dict(t=20, b=20, l=10, r=10), xaxis_rangeslider_visible=False)
        st.plotly_chart(fig, use_container_width=True)
