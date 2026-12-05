import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import plotly.graph_objects as go
from datetime import datetime, timezone, timedelta

# ================= 1. 頁面與手機排版設定 =================
st.set_page_config(
    page_title="台美雙核心策略指揮中心 (00685L / 微台 / SOXL)",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="collapsed"
)

TW_TZ = timezone(timedelta(hours=8))

# ================= 2. 永久固定之 20年/上市至今 最佳化核心參數 (Locked) =================
# (1) 微台指 (1口) 空方避險最佳參數 (20年回測最佳化)
TMF_STOP_PCT = 2.2         # 硬性停損 +2.2%
TMF_BREAKEVEN_PCT = 2.5    # 獲利達 +2.5% 啟動保本單
TMF_TRAILING_PCT = 5.0     # 獲利達 +5.0% 啟動移動鎖盈 (保底72%利潤)
TMF_MAX_HOLD_DAYS = 15     # 15個交易日未達標超時平倉

# (2) 非常態黑天鵝熔斷最佳參數 (20年回測最佳化)
ANOMALY_SHOCK_PCT = 6.5    # NVDA / TSM / MU 單日波動警戒 6.5%
ANOMALY_VIX_TH = 25.0      # VIX 恐慌指數警戒線 25.0

# (3) 60/40 技術指標最佳參數
BREAKOUT_DAYS = 20         # 右側突破頸線週期 20日
TW_VOL_SHRINK = 0.65       # 台股量縮門檻 0.65x
TW_VOL_BREAK = 1.30        # 台股帶量突破門檻 1.30x
US_VOL_SHRINK = 0.70       # 費半量縮門檻 0.70x
US_VOL_BREAK = 1.25        # 費半帶量突破門檻 1.25x

# ================= 3. 精簡側邊欄：僅保留日常必要操作開關 =================
with st.sidebar:
    st.header("⚙️ 日常操作與風控開關")
    st.caption("所有技術指標皆已鎖定為 20年/上市至今 最佳化固定參數。")
    
    st.subheader("1. 🇹🇼 微台指 (1口) 持倉狀態")
    has_tmf_short = st.toggle("目前持有「1口微台空單」", value=False, help="依系統訊號放空1口微台後請開啟此開關")
    tmf_entry_price = st.number_input("微台空單成交點位", min_value=5000, max_value=60000, value=40500, step=10)
    tmf_max_profit_pts = st.number_input("本波空單最高曾獲利點數", min_value=0, max_value=15000, value=0, step=50)

    st.divider()
    st.subheader("2. 🚨 突發黑天鵝手動緊急鎖")
    manual_event_lock = st.checkbox("手動啟動「重大事件冷靜期」", value=False, help="遇突發地緣政治、關稅或龍頭人事劇變時勾選，強制凍結台美左側摸底")

    st.divider()
    st.subheader("3. 💰 單輪預備資金試算基準")
    tw_budget = st.number_input("台股 00685L 預備加碼總額 (萬台幣)", min_value=10, max_value=5000, value=100, step=10) * 10000
    us_budget_usd = st.number_input("美股 SOXL 預備加碼總額 (千美元)", min_value=5, max_value=1000, value=30, step=5) * 1000

# ================= 4. 核心數據與技術指標引擎 =================
def calc_rsi(series, period=14):
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

@st.cache_data(ttl=120)
def check_anomaly_regime():
    alerts = []
    metrics = {}
    targets = {"NVDA": "輝達", "TSM": "台積電ADR", "MU": "美光", "^VIX": "恐慌指數VIX"}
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
                if sym in ["NVDA", "TSM", "MU"] and (abs(chg) >= ANOMALY_SHOCK_PCT or amp >= ANOMALY_SHOCK_PCT * 1.3):
                    alerts.append(f"⚠️ {label}({sym}) 劇烈異常波動：漲跌 {chg:+.2f}% / 振幅 {amp:.1f}%")
                elif sym == "^VIX" and (curr >= ANOMALY_VIX_TH or chg >= 18.0):
                    alerts.append(f"⚠️ 恐慌指數 VIX 飆升至 {curr:.2f} ({chg:+.1f}%)，系統性風險升高")
        except Exception:
            continue
    return alerts, metrics

@st.cache_data(ttl=60)
def analyze_index(yf_ticker):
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

        ma10 = close.rolling(10).mean().iloc[-1]
        ma20 = close.rolling(20).mean().iloc[-1]
        ma60 = close.rolling(60).mean().iloc[-1]
        ma60_5d_ago = close.rolling(60).mean().iloc[-6]
        ma100 = close.rolling(100).mean().iloc[-1]
        rsi14 = calc_rsi(close, 14).iloc[-1]

        bias_20d = (curr_p - ma20) / ma20 * 100
        bias_60d = (curr_p - ma60) / ma60 * 100
        bias_20w = (curr_p - ma100) / ma100 * 100

        vol_ma20 = vol.rolling(20).mean().iloc[-1]
        recent_3d_vol = vol.tail(3).mean()
        curr_vol = vol.iloc[-1]
        vol_shrink = recent_3d_vol / vol_ma20 if (vol_ma20 and vol_ma20 > 0) else 1.0
        vol_surge = curr_vol / vol_ma20 if (vol_ma20 and vol_ma20 > 0) else 1.0

        neckline_high = high.iloc[-(BREAKOUT_DAYS+1):-1].max()
        support_low = low.iloc[-(BREAKOUT_DAYS+1):-1].min()
        recent_3d_low = low.tail(3).min()

        return {
            "price": round(float(curr_p), 2), "day_chg": round(float(day_chg), 2),
            "ma10": round(float(ma10), 2), "ma20": round(float(ma20), 2),
            "ma60": round(float(ma60), 2), "is_ma60_down": bool(ma60 < ma60_5d_ago),
            "ma20w": round(float(ma100), 2), "rsi14": round(float(rsi14), 1),
            "bias_20d": round(float(bias_20d), 2), "bias_60d": round(float(bias_60d), 2),
            "bias_20w": round(float(bias_20w), 2), "vol_shrink": round(float(vol_shrink), 2),
            "vol_surge": round(float(vol_surge), 2), "neckline": round(float(neckline_high), 2),
            "support": round(float(support_low), 2), "no_new_low": bool(recent_3d_low >= support_low),
            "hist": hist.tail(120)
        }
    except Exception:
        return None

def plot_index_chart(d, title_name, up_col="#FF5252", down_col="#00E676"):
    df_h = d['hist'].copy()
    df_h['MA20'] = df_h['Close'].rolling(20).mean()
    df_h['MA60'] = df_h['Close'].rolling(60).mean()
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=df_h.index, open=df_h['Open'], high=df_h['High'], low=df_h['Low'], close=df_h['Close'],
        name=title_name, increasing_line_color=up_col, decreasing_line_color=down_col
    ))
    fig.add_trace(go.Scatter(x=df_h.index, y=df_h['MA20'], name='20日月線', line=dict(color='#FFD740', width=1.5)))
    fig.add_trace(go.Scatter(x=df_h.index, y=df_h['MA60'], name='60日季線', line=dict(color='#00B0FF', width=1.8)))
    fig.add_hline(y=d['neckline'], line_dash="dash", line_color="#FF9100", annotation_text=f"右側突破頸線 {d['neckline']:,.1f}")
    fig.add_hline(y=d['support'], line_dash="dash", line_color="#2979FF", annotation_text=f"回測防守前低 {d['support']:,.1f}")
    fig.update_layout(height=340, margin=dict(t=15, b=15, l=10, r=10), xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, use_container_width=True)

# ================= 5. 台股策略引擎 (固定最佳參數：00685L 60%調節閉環 + 微台避險) =================
def get_tw_strategies(d, is_anomaly, has_short, entry_p, max_profit_pts, budget):
    if not d:
        return "⚪ 載入中", "", "#888888", "⚪ 載入中", "", "#607D8B"

    p = d['price']
    ma10, ma20, ma60, ma20w = d['ma10'], d['ma20'], d['ma60'], d['ma20w']
    rsi = d['rsi14']
    bias_20w = d['bias_20w']
    batch_cash = budget * 0.2

    # --- A. 00685L 閉環策略 (高檔3批調節60% [20%x3] + 收緊門檻60/40低接 [-4%/季線/-9%]) ---
    if p > ma20w and bias_20w >= 20.0 and rsi >= 78:
        spot_sig = f"🔥 【00685L 高檔調節第 2 批：賣出 20%】大盤20週正乖離達 {bias_20w:+.1f}% (RSI={rsi})"
        spot_adv = "大盤進入極端狂熱區，建議再獲利了結 20% 的 00685L（累計回收 40% 現金），保留 60% 部位吃魚尾行情。"
        spot_col = "#FF6D00"
    elif p > ma20w and bias_20w >= 15.0 and rsi >= 72:
        spot_sig = f"💰 【00685L 高檔調節第 1 批：賣出 20%】大盤20週正乖離達 {bias_20w:+.1f}% (RSI={rsi})"
        spot_adv = "大盤進入高檔過熱區，建議先獲利了結 20% 的 00685L 回收現金（保留 80% 部位），鎖住雙倍槓桿複利。"
        spot_col = "#FFD600"
    elif p < ma20 and p > ma60 and bias_20w >= 6.0 and rsi < 50:
        spot_sig = f"🟠 【00685L 高檔調節第 3 批：賣出 20%】大盤跌破月線 ({ma20:,.0f}) 動能轉弱"
        spot_adv = "避免正2陷入盤跌波動耗損！建議打出最後一筆調節單賣出 20%（累計回收 60% 現金，保留 40% 核心底倉）。"
        spot_col = "#FF9100"
    elif p > d['neckline'] and d['vol_surge'] >= TW_VOL_BREAK:
        spot_sig = f"🚀 【00685L 右側第 2 批 (20%)】大盤帶量突破頸線 {d['neckline']:,.0f}！"
        spot_adv = f"大盤量能達均量 {d['vol_surge']}倍，建議買進最後 20% 資金 (${batch_cash:,.0f} 元) 00685L 順勢追擊主升段。"
        spot_col = "#FF1744"
    elif p > ma10 and d['no_new_low'] and d['vol_shrink'] <= TW_VOL_SHRINK and p < ma20:
        spot_sig = f"🟢 【00685L 右側第 1 批 (20%)】大盤價穩量縮＋回測前低 {d['support']:,.0f} 不破"
        spot_adv = f"近3日量縮至均量 {d['vol_shrink']}倍且站回10日線，建議投入右側首筆 20% (${batch_cash:,.0f} 元) 買進 00685L。"
        spot_col = "#00E676"
    else:
        is_left = (bias_20w <= -9.0) or (p <= ma60 and rsi <= 32) or (d['bias_20d'] <= -4.0 and rsi <= 36)
        if is_left and is_anomaly:
            spot_sig = "🛑 【非常態熔斷鎖定】大盤已達超賣區，但系統強制暫停買進 00685L！"
            spot_adv = "美股/VIX 處於黑天鵝劇烈波動期，請握緊高檔調節回收的 60% 現金，等待大盤「價穩量縮」右側訊號再進場。"
            spot_col = "#FF5252"
        elif bias_20w <= -9.0:
            spot_sig = f"🟠 【00685L 左側第 3 批 (20%)】大盤極端超賣黃金坑 (20週乖離 {bias_20w}%)"
            spot_adv = f"對應正2約回檔20%深水區！建議投入左側最後 20% (${batch_cash:,.0f} 元) 買進 00685L，之後停止接刀靜待築底。"
            spot_col = "#FF9100"
        elif p <= ma60 and rsi <= 32:
            spot_sig = f"🟣 【00685L 左側第 2 批 (20%)】大盤回測季線 ({ma60:,.0f}) 且 RSI={rsi}"
            spot_adv = f"觸及中期生命線支撐，建議低接第 2 筆 20% (${batch_cash:,.0f} 元) 買進 00685L。"
            spot_col = "#D500F9"
        elif d['bias_20d'] <= -4.0 and rsi <= 36:
            spot_sig = f"🔵 【00685L 左側第 1 批 (20%)】大盤跌破月線超賣 (月乖離 {d['bias_20d']}%)"
            spot_adv = f"對應正2約回檔8%~10%，啟動左側首筆試單 20% (${batch_cash:,.0f} 元) 買進 00685L。"
            spot_col = "#2979FF"
        else:
            dist_neck = (d['neckline'] - p) / p * 100
            spot_sig = "⏸️ 【00685L 趨勢續抱 / 耐心等待區間】未觸發調節或加碼點"
            spot_adv = f"距大盤右側突破頸線 ({d['neckline']:,.0f}) 差 {dist_neck:+.1f}% ｜ 單批建倉基準 ${batch_cash:,.0f} 元"
            spot_col = "#78909C"

    # --- B. 微台 (1口) 低頻率空方避險 (動態百分比停損 2.2% / 保本 +2.5% / 移動鎖盈 +5.0%) ---
    is_death_cross = ma20 < ma60
    is_bear_confirmed = (d['bias_60d'] <= -2.0) and is_death_cross and d['is_ma60_down'] and (bias_20w > -10.0)
    is_oversold_chase_lock = (d['bias_60d'] <= -2.0) and is_death_cross and (bias_20w <= -10.0)

    if has_short:
        unrealized_pts = entry_p - p
        unrealized_twd = unrealized_pts * 10
        max_fav_pct = (max_profit_pts / entry_p * 100) if entry_p > 0 else 0

        eff_stop = entry_p * (1 + TMF_STOP_PCT / 100)
        stop_note = f"硬性停損 {eff_stop:,.0f} (+{TMF_STOP_PCT}%)"
        if max_fav_pct >= TMF_TRAILING_PCT:
            eff_stop = entry_p - (max_profit_pts * 0.72)
            stop_note = f"移動鎖盈線 {eff_stop:,.0f} (保底72%獲利)"
        elif max_fav_pct >= TMF_BREAKEVEN_PCT:
            eff_stop = entry_p
            stop_note = f"已啟動保本單 ({entry_p:,.0f})"

        if p >= eff_stop:
            tmf_sig, tmf_adv, tmf_col = "⚪ 【微台空單平倉（停損／保本／鎖盈）】", f"指數觸及 {eff_stop:,.0f}，損益 {unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f}元)，立即平空解除避險。", "#B0BEC5"
        elif p > ma20 or (p > ma10 and d['no_new_low'] and d['vol_shrink'] <= TW_VOL_SHRINK):
            tmf_sig, tmf_adv, tmf_col = "🟢 【微台空單獲利平倉｜解除避險】", f"站回月線或量縮止穩！空單損益 {unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f}元)，平空鎖利。", "#00E676"
        else:
            tmf_sig, tmf_adv, tmf_col = f"🛡️ 【微台 1 口空單避險續抱中】損益 {unrealized_pts:+.0f} 點 ({unrealized_twd:+,.0f}元)", f"防守線：{stop_note} ｜ 解除避險線：站回月線 ({ma20:,.0f}) 或量縮不破低", "#FF9100"
    else:
        if is_anomaly and d['day_chg'] <= -2.8 and p < ma20:
            tmf_sig, tmf_adv, tmf_col = "🚨 【喚醒啟動：放空 1 口微台指】黑天鵝突襲警報！", f"美股異常且台股重挫 {d['day_chg']:.2f}% 破月線，建立 1 口微台空單 (合約價值約 {p*10:,.0f} 元) 避險。", "#FF1744"
        elif is_bear_confirmed:
            tmf_sig, tmf_adv, tmf_col = "🟠 【喚醒啟動：放空 1 口微台指】空方架構正式確立！", f"大盤破季線 {abs(d['bias_60d']):.1f}% 且月季線死叉、季線下彎，啟動 1 口微台波段避險。", "#FF9100"
        elif is_oversold_chase_lock:
            tmf_sig, tmf_adv, tmf_col = f"🔒 【維持空手（防追空保護鎖定）】", f"雖空方確立但 20週負乖離已達 {bias_20w:.1f}% 短線超跌，放棄放空微台，專注觀察現貨低接。", "#2979FF"
        else:
            tmf_sig, tmf_adv, tmf_col = "💤 【微台空手休眠中】未達黑天鵝或空方確立門檻", f"距季線 ({ma60:,.0f}) 緩衝：{d['bias_60d']:+.1f}% ｜ 20週乖離：{bias_20w:+.1f}%", "#37474F"

    return spot_sig, spot_adv, spot_col, tmf_sig, tmf_adv, tmf_col

# ================= 6. 美股費半 (^SOX) 指揮 SOXL 閉環引擎 (固定最佳參數：75%調節 + 60/40低接) =================
def get_soxl_strategy(sox_d, soxl_p, is_anomaly, budget_usd):
    if not sox_d:
        return "⚪ 費半數據載入中", "請點擊重新整理", "#888888"

    p = sox_d['price']
    ma10, ma20, ma60, ma20w = sox_d['ma10'], sox_d['ma20'], sox_d['ma60'], sox_d['ma20w']
    rsi = sox_d['rsi14']
    bias_20w = sox_d['bias_20w']
    batch_usd = budget_usd * 0.2
    est_shares = int(batch_usd // soxl_p) if (soxl_p and soxl_p > 0) else 0

    # --- 第一優先：SOXL 高檔 3 批動態調節 75% (25% + 25% + 25%，保留 25% 核心底倉) ---
    if p > ma20w and bias_20w >= 25.0 and rsi >= 78:
        return (
            f"🔥 【SOXL 高檔調節第 2 批：賣出 25%】費半20週正乖離達 {bias_20w:+.1f}% (RSI={rsi})",
            "半導體進入極端狂熱噴出區！建議再獲利了結 25% SOXL（累計回收 50% 美元現金），保留 50% 部位吃魚尾行情。",
            "#FF6D00"
        )
    elif p > ma20w and bias_20w >= 18.0 and rsi >= 74:
        return (
            f"💰 【SOXL 高檔調節第 1 批：賣出 25%】費半20週正乖離達 {bias_20w:+.1f}% (RSI={rsi})",
            "費半指數進入高檔過熱區，建議先獲利了結 25% SOXL 回收美元現金（保留 75% 部位），鎖住 3 倍槓桿複利。",
            "#FFD600"
        )
    elif p < ma20 and p > ma60 and bias_20w >= 8.0 and rsi < 48:
        return (
            f"🟠 【SOXL 高檔調節第 3 批：賣出 25%】費半跌破月線 ({ma20:,.1f}) 動能轉弱",
            "嚴防 3 倍槓桿盤跌耗損！建議打出最後一筆調節單賣出 25% SOXL（累計回收 75% 美元現金，僅留 25% 核心底倉）。",
            "#FF9100"
        )

    # --- 第二優先：右側 40% 確認買進 SOXL (每批 20% 回收資金) ---
    if p > sox_d['neckline'] and sox_d['vol_surge'] >= US_VOL_BREAK:
        return (
            f"🚀 【SOXL 右側第 2 批 (20%)】費半帶量突破頸線 {sox_d['neckline']:,.1f}！",
            f"費半量能達均量 {sox_d['vol_surge']}倍，建議買進最後 20% 資金 (${batch_usd:,.0f} USD / 約 {est_shares} 股 SOXL) 迎主升段。",
            "#FF1744"
        )
    elif p > ma10 and sox_d['no_new_low'] and sox_d['vol_shrink'] <= US_VOL_SHRINK and p < ma20:
        return (
            f"🟢 【SOXL 右側第 1 批 (20%)】費半價穩量縮＋回測前低 {sox_d['support']:,.1f} 不破",
            f"賣壓竭盡(量縮 {sox_d['vol_shrink']}倍)且站回10日線，建議投入右側首筆 20% (${batch_usd:,.0f} USD / 約 {est_shares} 股 SOXL)。",
            "#00E676"
        )

    # --- 第三優先：左側 60% 分批低接 SOXL (受黑天鵝熔斷鎖保護) ---
    is_sox_crash = sox_d['day_chg'] <= -4.2
    is_left = (bias_20w <= -13.0) or (p <= ma60 and rsi <= 32) or (sox_d['bias_20d'] <= -6.5 and rsi <= 36)
    if is_left and (is_anomaly or is_sox_crash):
        return (
            "🛑 【美股非常態熔斷鎖定】費半已達超賣區，但系統強制暫停買進 SOXL！",
            "VIX 飆升或半導體龍頭劇烈震盪中，3倍槓桿跳空風險極高，請握緊 75% 美元現金等待費半「價穩量縮」右側訊號。",
            "#FF5252"
        )

    if bias_20w <= -13.0:
        return (
            f"🟠 【SOXL 左側第 3 批 (20%)】費半極端恐慌黃金坑 (20週乖離 {bias_20w}%)",
            f"對應 SOXL 回檔逾 40% 深水區！建議投入左側最後 20% (${batch_usd:,.0f} USD / 約 {est_shares} 股 SOXL)，之後停止接刀。",
            "#FF9100"
        )
    elif p <= ma60 and rsi <= 32:
        return (
            f"🟣 【SOXL 左側第 2 批 (20%)】費半回測季線 ({ma60:,.1f}) 且 RSI={rsi}",
            f"觸及半導體中期生命線支撐，建議低接第 2 筆 20% (${batch_usd:,.0f} USD / 約 {est_shares} 股 SOXL)。",
            "#D500F9"
        )
    elif sox_d['bias_20d'] <= -6.5 and rsi <= 36:
        return (
            f"🔵 【SOXL 左側第 1 批 (20%)】費半跌破月線超賣 (月乖離 {sox_d['bias_20d']}%)",
            f"對應 SOXL 回檔約 18%~20%，啟動左側首筆試單 20% (${batch_usd:,.0f} USD / 約 {est_shares} 股 SOXL)。",
            "#2979FF"
        )

    dist_neck = (sox_d['neckline'] - p) / p * 100
    return (
        "⏸️ 【SOXL 趨勢續抱 / 耐心等待區間】未觸發調節或加碼點",
        f"距費半右側突破頸線 ({sox_d['neckline']:,.1f}) 差 {dist_neck:+.1f}% ｜ 單批預算 ${batch_usd:,.0f} USD (約 {est_shares} 股)",
        "#78909C"
    )

# ================= 7. 歷史回測引擎 (台股微台避險 vs 美股 SOXL 閉環) =================
@st.cache_data(ttl=3600)
def run_tw_tmf_backtest(years_back=20):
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
    entry_date, entry_price, entry_reason, max_fav_pct, hold_days = None, 0.0, "", 0.0, 0
    equity_curve = []
    cum_pts = 0.0

    for i in range(1, len(df)):
        row = df.iloc[i]
        date_str = df.index[i].strftime("%Y-%m-%d")
        close_p, high_p, low_p = row['Close'], row['High'], row['Low']

        if not in_position:
            cond_black_swan = (row['pct_chg'] <= -4.0) and (close_p < row['ma60']) and (row['bias_20w'] > -12.0)
            cond_bear = (row['bias_60d'] <= -2.8) and (row['ma5'] < row['ma20'] < row['ma60']) and (row['ma60'] < row['ma60_prev10']) and (row['bias_20w'] > -10.0)
            if cond_black_swan or cond_bear:
                in_position, entry_date, entry_price, max_fav_pct, hold_days = True, date_str, close_p, 0.0, 0
                entry_reason = "🚨黑天鵝重挫破季線" if cond_black_swan else "🟠均線空頭排列確立"
        else:
            hold_days += 1
            current_fav_pct = (entry_price - low_p) / entry_price * 100
            if current_fav_pct > max_fav_pct:
                max_fav_pct = current_fav_pct
            stop_price = entry_price * (1 + TMF_STOP_PCT / 100)
            exit_reason, exit_price = "", close_p
            if max_fav_pct >= TMF_TRAILING_PCT:
                stop_price = entry_price * (1 - (max_fav_pct * 0.72) / 100)
            elif max_fav_pct >= TMF_BREAKEVEN_PCT:
                stop_price = entry_price

            if high_p >= stop_price:
                exit_price = stop_price
                exit_reason = "💰移動鎖盈出場(保底72%利潤)" if max_fav_pct >= TMF_TRAILING_PCT else ("🛡️保本單平倉出場" if max_fav_pct >= TMF_BREAKEVEN_PCT else f"⚪觸及 {TMF_STOP_PCT}% 停損出場")
            elif close_p > row['ma20']:
                exit_reason = "🟢大盤重新站回月線平倉"
            elif hold_days >= TMF_MAX_HOLD_DAYS and max_fav_pct < TMF_BREAKEVEN_PCT:
                exit_reason = "⏳跌勢停滯超時平倉"

            if exit_reason:
                pnl_pts = entry_price - exit_price
                cum_pts += pnl_pts
                trades.append({
                    "進場日期": entry_date, "進場點位": round(entry_price, 1), "觸發原因": entry_reason,
                    "出場日期": date_str, "出場點位": round(exit_price, 1), "平倉原因": exit_reason,
                    "損益點數": round(pnl_pts, 1), "損益金額(台幣)": round(pnl_pts * 10, 0)
                })
                in_position = False
        equity_curve.append({"Date": df.index[i], "Cum_TWD": cum_pts * 10})
    return pd.DataFrame(trades), pd.DataFrame(equity_curve)

@st.cache_data(ttl=3600)
def run_soxl_historical_backtest():
    sox = yf.Ticker("^SOX").history(start="2010-01-01")
    soxl = yf.Ticker("SOXL").history(start="2010-03-11")
    if sox.empty or soxl.empty:
        return None, None

    sox.index = sox.index.tz_localize(None)
    soxl.index = soxl.index.tz_localize(None)

    sox['pct_chg'] = sox['Close'].pct_change() * 100
    sox['ma10'] = sox['Close'].rolling(10).mean()
    sox['ma20'] = sox['Close'].rolling(20).mean()
    sox['ma60'] = sox['Close'].rolling(60).mean()
    sox['ma100'] = sox['Close'].rolling(100).mean()
    sox['rsi14'] = calc_rsi(sox['Close'], 14)
    sox['bias_20d'] = (sox['Close'] - sox['ma20']) / sox['ma20'] * 100
    sox['bias_20w'] = (sox['Close'] - sox['ma100']) / sox['ma100'] * 100
    sox['vol_ma20'] = sox['Volume'].rolling(20).mean()
    sox['vol_3d'] = sox['Volume'].rolling(3).mean()
    sox['low_3d'] = sox['Low'].rolling(3).min()
    sox['prev_20d_low'] = sox['Low'].rolling(20).min().shift(1)
    sox['prev_20d_high'] = sox['High'].rolling(20).max().shift(1)

    df = sox.join(soxl[['Close']], rsuffix='_soxl', how='inner').dropna().copy()

    init_cap = 100000.0
    shares = init_cap / df['Close_soxl'].iloc[0]
    cash = 0.0
    bh_shares = shares

    trim_stage = 0
    buy_batches = 0
    logs = []
    curve = []

    for i in range(1, len(df)):
        r = df.iloc[i]
        d_str = df.index[i].strftime("%Y-%m-%d")
        p_sox = r['Close']
        p_soxl = r['Close_soxl']
        total_eq = cash + shares * p_soxl
        bh_eq = bh_shares * p_soxl
        is_crash = r['pct_chg'] <= -4.2

        if trim_stage == 0 and p_sox > r['ma100'] and r['bias_20w'] >= 18.0 and r['rsi14'] >= 74:
            sell_sh = shares * 0.25
            cash += sell_sh * p_soxl
            shares -= sell_sh
            trim_stage = 1
            buy_batches = 0
            logs.append({"日期": d_str, "動作": "💰高檔調節第1批(賣25%)", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})
        elif trim_stage == 1 and p_sox > r['ma100'] and r['bias_20w'] >= 25.0 and r['rsi14'] >= 78:
            sell_sh = shares * (1/3)
            cash += sell_sh * p_soxl
            shares -= sell_sh
            trim_stage = 2
            logs.append({"日期": d_str, "動作": "🔥高檔調節第2批(再賣25%)", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})
        elif trim_stage in [1, 2] and p_sox < r['ma20'] and p_sox > r['ma60'] and r['bias_20w'] >= 8.0 and r['rsi14'] < 48:
            target_sh = (total_eq * 0.25) / p_soxl
            if shares > target_sh:
                cash += (shares - target_sh) * p_soxl
                shares = target_sh
                trim_stage = 3
                buy_batches = 0
                logs.append({"日期": d_str, "動作": "🟠破月線調節至25%底倉", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})

        if cash > total_eq * 0.08:
            rem_slots = max(1, 5 - buy_batches)
            spend = cash / rem_slots
            if p_sox > r['prev_20d_high'] and r['Volume'] >= r['vol_ma20'] * US_VOL_BREAK and trim_stage > 0:
                shares += cash / p_soxl
                cash = 0.0
                trim_stage = 0
                buy_batches = 5
                logs.append({"日期": d_str, "動作": "🚀右側突破頸線全數買回", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})
            elif p_sox > r['ma10'] and r['low_3d'] >= r['prev_20d_low'] and r['vol_3d'] <= r['vol_ma20'] * US_VOL_SHRINK and p_sox < r['ma20'] and buy_batches < 4:
                shares += spend / p_soxl
                cash -= spend
                buy_batches += 1
                if cash < 500:
                    trim_stage = 0
                logs.append({"日期": d_str, "動作": "🟢右側價穩量縮低接買回", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})
            elif not is_crash and buy_batches < 3:
                if (r['bias_20w'] <= -13.0) or (p_sox <= r['ma60'] and r['rsi14'] <= 32) or (r['bias_20d'] <= -6.5 and r['rsi14'] <= 36):
                    shares += spend / p_soxl
                    cash -= spend
                    buy_batches += 1
                    logs.append({"日期": d_str, "動作": f"🔵左側超賣分批低接(第{buy_batches}批)", "費半點位": round(p_sox, 1), "SOXL價格": round(p_soxl, 2), "總資產(USD)": round(total_eq, 0)})

        curve.append({"Date": df.index[i], "Strategy_USD": total_eq, "BuyHold_USD": bh_eq})

    return pd.DataFrame(logs), pd.DataFrame(curve)

# ================= 8. 主畫面渲染與三大專屬分頁 =================
# ================= 8. 主畫面渲染與四大專屬分頁 =================
now_tw = datetime.now(TW_TZ)
st.title("🎯 台美雙核心策略指揮中心")
st.caption(f"台灣時間：{now_tw.strftime('%Y-%m-%d %H:%M:%S')} ｜ 🇹🇼 台股(00685L/微台) ＋ 🇺🇸 美股費半(SOXL) 最佳化參數鎖定版")

if st.button("🔄 即時更新台股大盤、美股費半 (^SOX) 與雙市場操作建議"):
    st.cache_data.clear()
    st.rerun()

# 全域黑天鵝熔斷燈號 (補回這段定義 is_anomaly_active)
alerts, us_metrics = check_anomaly_regime()
if manual_event_lock:
    alerts.insert(0, "🔒 已手動開啟「重大事件冷靜期」：強制凍結台美左側摸底買單")
is_anomaly_active = len(alerts) > 0

if is_anomaly_active:
    st.markdown(f"""
    <div style="background-color:#4A1010; border:2px solid #FF1744; border-radius:12px; padding:14px; margin-bottom:14px;">
        <div style="font-size:17px; font-weight:bold; color:#FF8A80;">🚨 【全域非常態熔斷觸發｜啟動黑天鵝保護】</div>
        <div style="font-size:13px; color:#FFFFFF; margin-top:5px;">{"<br>".join(alerts)}</div>
    </div>
    """, unsafe_allow_html=True)
else:
    nvda_s = f"NVDA: {us_metrics.get('NVDA',{}).get('chg','N/A')}%" if 'NVDA' in us_metrics else ""
    tsm_s = f"TSM: {us_metrics.get('TSM',{}).get('chg','N/A')}%" if 'TSM' in us_metrics else ""
    mu_s = f"MU: {us_metrics.get('MU',{}).get('chg','N/A')}%" if 'MU' in us_metrics else ""
    vix_s = f"VIX: {us_metrics.get('^VIX',{}).get('price','N/A')}" if '^VIX' in us_metrics else ""
    st.markdown(f"""
    <div style="background-color:#0D2818; border:1px solid #00E676; border-radius:10px; padding:10px 14px; margin-bottom:14px;">
        <span style="font-size:14px; font-weight:bold; color:#00E676;">✅ 雙市場波動常態（閉環調節與 60/40 策略正常運作）</span>
        <span style="font-size:12px; color:#B9F6CA; float:right;">{nvda_s} ｜ {tsm_s} ｜ {mu_s} ｜ {vix_s}</span>
    </div>
    """, unsafe_allow_html=True)

tab_live, tab_bt_tw, tab_bt_us, tab_charts = st.tabs([
    "🎯 台美即時操作建議",
    "🇹🇼 台股 20年微台避險回測",
    "🇺🇸 美股 SOXL 上市至今實戰回測",
    "📈 台美大盤防線圖"
])

# ==================== 分頁 1：純台美即時操作建議 (無圖表干擾) ====================
with tab_live:
    st.subheader("🇹🇼 台灣市場：加權指數監測 ➔ 00685L ＋ 微台避險建議")
    taiex_d = analyze_index("^TWII")
    
    if taiex_d:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("加權指數現價", f"{taiex_d['price']:,.0f}", f"{taiex_d['day_chg']:+.2f}%")
        c2.metric("20日月線 / 60日季線", f"{taiex_d['ma20']:,.0f} / {taiex_d['ma60']:,.0f}", f"季線乖離 {taiex_d['bias_60d']:+.1f}%")
        c3.metric("20週線 (百日防線)", f"{taiex_d['ma20w']:,.0f}", f"20週乖離 {taiex_d['bias_20w']:+.1f}%")
        c4.metric("RSI(14) / 3日量比", f"RSI {taiex_d['rsi14']}", f"量比 {taiex_d['vol_shrink']}x")

        spot_sig, spot_adv, spot_col, tmf_sig, tmf_adv, tmf_col = get_tw_strategies(
            taiex_d, is_anomaly_active, has_tmf_short, tmf_entry_price, tmf_max_profit_pts, tw_budget
        )

        st.markdown(f"""
        <div style="background-color:#161B22; border:2px solid {spot_col}; border-radius:12px; padding:16px; margin-top:10px; margin-bottom:12px;">
            <div style="font-size:13px; color:#90CAF9; font-weight:bold; margin-bottom:4px;">📈 【00685L 群益加權正2｜60%高檔調節＋60/40低接指令】</div>
            <div style="font-size:17px; font-weight:bold; color:{spot_col};">{spot_sig}</div>
            <div style="font-size:14px; color:#FFFFFF; margin-top:6px;">👉 {spot_adv}</div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown(f"""
        <div style="background-color:#1C2331; border:2px solid {tmf_col}; border-radius:12px; padding:16px; margin-bottom:12px;">
            <div style="font-size:13px; color:#FFD54F; font-weight:bold; margin-bottom:4px;">⚔️ 【微型臺指期貨 (1口)｜低頻率空方避險指令】</div>
            <div style="font-size:17px; font-weight:bold; color:{tmf_col};">{tmf_sig}</div>
            <div style="font-size:14px; color:#E0E0E0; margin-top:6px;">👉 {tmf_adv}</div>
        </div>
        """, unsafe_allow_html=True)

    st.divider()

    st.subheader("🇺🇸 美國市場：費半指數 (^SOX) 監測 ➔ SOXL 操作建議")
    sox_d = analyze_index("^SOX")
    soxl_d = analyze_index("SOXL")
    soxl_p = soxl_d['price'] if soxl_d else 0.0
    soxl_chg = soxl_d['day_chg'] if soxl_d else 0.0

    if sox_d:
        u1, u2, u3, u4 = st.columns(4)
        u1.metric("費半指數 (^SOX)", f"{sox_d['price']:,.1f}", f"{sox_d['day_chg']:+.2f}%")
        u2.metric("SOXL (3X費半現價)", f"${soxl_p:,.2f}", f"{soxl_chg:+.2f}%")
        u3.metric("費半 20日月線 / 60日季線", f"{sox_d['ma20']:,.1f} / {sox_d['ma60']:,.1f}", f"20週乖離 {sox_d['bias_20w']:+.1f}%")
        u4.metric("費半 RSI(14) / 量比", f"RSI {sox_d['rsi14']}", f"量比 {sox_d['vol_shrink']}x")

        soxl_sig, soxl_adv, soxl_col = get_soxl_strategy(sox_d, soxl_p, is_anomaly_active, us_budget_usd)

        st.markdown(f"""
        <div style="background-color:#161B22; border:2px solid {soxl_col}; border-radius:12px; padding:16px; margin-top:10px; margin-bottom:12px;">
            <div style="font-size:13px; color:#80D8FF; font-weight:bold; margin-bottom:4px;">🔥 【SOXL 3倍做多費半｜75%高檔調節＋60/40低接指令（無空方）】</div>
            <div style="font-size:17px; font-weight:bold; color:{soxl_col};">{soxl_sig}</div>
            <div style="font-size:14px; color:#FFFFFF; margin-top:6px;">👉 {soxl_adv}</div>
        </div>
        """, unsafe_allow_html=True)

with tab_bt_tw:
    st.subheader("🇹🇼 微台指 (1口) 低頻率空單避險：歷史真實回測驗證")
    bt_years = st.radio("選擇台股回測時間跨度：", [3, 5, 10, 15, 20], index=4, horizontal=True, format_func=lambda x: f"過去 {x} 年")
    with st.spinner("正在運算台股歷史回測數據..."):
        df_trades, df_eq = run_tw_tmf_backtest(years_back=bt_years)
        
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

        fig_eq = go.Figure()
        fig_eq.add_trace(go.Scatter(x=df_eq['Date'], y=df_eq['Cum_TWD'], mode='lines', name='微台 1 口累積避險損益', line=dict(color='#00E676', width=2.5), fill='tozeroy', fillcolor='rgba(0, 230, 118, 0.1)'))
        fig_eq.update_layout(title=f"過去 {bt_years} 年微台 1 口空單避險累積損益曲線 (台幣)", height=320, margin=dict(t=40, b=20, l=10, r=10), yaxis_title="累積損益 (元)")
        st.plotly_chart(fig_eq, use_container_width=True)
        st.dataframe(df_trades.iloc[::-1], use_container_width=True, hide_index=True)

with tab_bt_us:
    st.subheader("🇺🇸 美股 SOXL 上市至今 (2010～2026) 閉環策略實戰回測")
    st.caption("以費半指數 (^SOX) 指揮操作真實 SOXL 歷史價格：高檔 3 批調節 75% (保留25%底倉) ＋ 暴跌鎖定不接刀 ＋ 60/40 分批買回（初始資金 $100,000 USD）。")
    
    with st.spinner("正在運算 SOXL 上市 16 年真實歷史回測..."):
        df_soxl_logs, df_soxl_curve = run_soxl_historical_backtest()
        
    if df_soxl_curve is not None and not df_soxl_curve.empty:
        final_strat = df_soxl_curve['Strategy_USD'].iloc[-1]
        final_bh = df_soxl_curve['BuyHold_USD'].iloc[-1]
        strat_mdd = ((df_soxl_curve['Strategy_USD'] - df_soxl_curve['Strategy_USD'].cummax()) / df_soxl_curve['Strategy_USD'].cummax()).min() * 100
        bh_mdd = ((df_soxl_curve['BuyHold_USD'] - df_soxl_curve['BuyHold_USD'].cummax()) / df_soxl_curve['BuyHold_USD'].cummax()).min() * 100

        u_m1, u_m2, u_m3, u_m4 = st.columns(4)
        u_m1.metric("🏆 閉環策略期末資產", f"${final_strat:,.0f}", f"總報酬 {(final_strat/100000 - 1)*100:+,.0f}%")
        u_m2.metric("📦 死抱 Buy & Hold", f"${final_bh:,.0f}", f"總報酬 {(final_bh/100000 - 1)*100:+,.0f}%")
        u_m3.metric("🛡️ 閉環策略最大回撤", f"{strat_mdd:.1f}%", f"比死抱少跌 {abs(bh_mdd) - abs(strat_mdd):.1f}%")
        u_m4.metric("🔄 16年總調節/買回次數", f"{len(df_soxl_logs)} 次", "高賣低買全自動閉環")

        fig_us = go.Figure()
        fig_us.add_trace(go.Scatter(x=df_soxl_curve['Date'], y=df_soxl_curve['Strategy_USD'], mode='lines', name='閉環調節策略 (75%調節+60/40低接)', line=dict(color='#00E676', width=2.5)))
        fig_us.add_trace(go.Scatter(x=df_soxl_curve['Date'], y=df_soxl_curve['BuyHold_USD'], mode='lines', name='純死抱 SOXL (Buy & Hold)', line=dict(color='#888888', width=1.5, dash='dot')))
        fig_us.update_layout(
            title="SOXL 上市至今資產成長對比曲線（對數座標軸，更能看清多空波段抗跌力）",
            yaxis_type="log", height=360, margin=dict(t=40, b=20, l=10, r=10),
            yaxis_title="總資產 (USD, 對數刻度)", hovermode="x unified"
        )
        st.plotly_chart(fig_us, use_container_width=True)

        st.subheader("📜 SOXL 歷史高檔調節與低接買回明細（最新排序在最上方）")
        st.dataframe(df_soxl_logs.iloc[::-1], use_container_width=True, hide_index=True)
        
# ==================== 分頁 4：台美雙市場大盤防線線圖 ====================
with tab_charts:
    st.subheader("🇹🇼 臺灣加權指數 (^TWII) 頸線突破與均線防線圖")
    if taiex_d and taiex_d['hist'] is not None:
        plot_index_chart(taiex_d, "加權指數", up_col="#FF5252", down_col="#00E676")

    st.divider()

    st.subheader("🇺🇸 費城半導體指數 (^SOX) 頸線突破與均線防線圖")
    if sox_d and sox_d['hist'] is not None:
        plot_index_chart(sox_d, "費半指數", up_col="#00E676", down_col="#FF5252")
