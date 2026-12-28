"""PivotLens 台股選股工作台。"""

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from src.config_manager import get_strategy_config, get_strategy_names, I18N, get_stock_name_map
from src.strategies import filter_scan_results, run_market_scanner
from src.landscape import banner, state_guide
from src.charts import render_kline_chart, price_change
from src.diagnosis_view import reset_lookup, show_diagnosis, show_funnel

t = I18N["ZH"]
st.set_page_config(page_title="PivotLens｜" + t["page_title"], page_icon="📈", layout="wide")
root = Path(__file__).resolve().parent
st.html("<style>" + (root / "src" / "workbench.css").read_text(encoding="utf-8") + "</style>")

# The radio's key is populated before each rerun, including the header.
short = st.session_state.get("trade_side", "做多") == "放空"
with st.container(key="masthead"):
    brand, guide, updates = st.columns([5, 1, 1])
    with brand:
        st.html(f"""
        <h1 class="brand {'ocean-mode' if short else 'mountain-mode'}"><span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>
        PivotLens <span class="subtitle">台股均線轉折選股系統</span></h1>
        """)
    with guide:
        with st.popover("圖例"):
            st.html(state_guide(short))
            if short:
                st.caption("放空策略目前直接判定入選，觀察中僅供圖例預覽。")
            else:
                st.caption("拉回支撐先觀察，收盤轉強才正式入選。")
    with updates:
        with st.popover("開發日誌"):
            try:
                st.markdown((root / "CHANGELOG.md").read_text(encoding="utf-8"))
            except FileNotFoundError:
                st.info("目前尚無開發日誌。")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, "market_cache")


def get_market_cache_key(cache_dir: str) -> str:
    """遞迴掃描所有 .parquet 檔案的 mtime，取最大值作為快取金鑰"""
    if not os.path.exists(cache_dir):
        return "0"
    try:
        mtimes = []
        for root, dirs, files in os.walk(cache_dir):
            for f in files:
                if f.endswith('.parquet'):
                    filepath = os.path.join(root, f)
                    mtimes.append(os.path.getmtime(filepath))
        return str(max(mtimes)) if mtimes else "0"
    except Exception:
        return "0"


# 加上 ttl=3600 (1小時自動輪替)
@st.cache_data(ttl=3600)
def load_market_data(cache_key: str):
    """載入市場資料並轉為字典引擎 (O(1) 查詢)"""
    try:
        df = pd.read_parquet(CACHE_DIR)
        df["Date"] = pd.to_datetime(df["Date"])
        df["Stock_ID"] = df["Stock_ID"].astype(str)
        df = df.drop_duplicates(subset=["Stock_ID", "Date"], keep="last")

        grouped = df.groupby("Stock_ID")
        stock_dict = {
            stock_id: group.set_index("Date").sort_index()
            for stock_id, group in grouped
        }
        return stock_dict
    except Exception as e:
        st.error(f"❌ 無法讀取本地快取檔，請確認 market_cache/ 目錄是否存在。錯誤: {e}")
        return {}


if not os.path.isdir(CACHE_DIR) and os.path.isdir(CACHE_DIR + ".previous"):
    CACHE_DIR += ".previous"
current_mtime_key = CACHE_DIR + ":" + get_market_cache_key(CACHE_DIR)
stock_dict = load_market_data(cache_key=current_mtime_key)

if not stock_dict:
    st.warning(
        "⚠️ 目前讀取不到市場數據，請確認 market_cache/ 目錄已成功建立。"
    )
    st.stop()

stock_name_map = get_stock_name_map()


def get_stock_name(stock_id: str) -> str:
    return stock_name_map.get(str(stock_id), "未命名")


# ==========================================
# 掃描器包裝函式 (帶快取)
# ==========================================
@st.cache_data(ttl=3600)
def run_scanner_cached(_stock_dict, strategy_name, cache_key: str, market_day):
    """只快取「基礎大掃描」的結果，當 cache_key 改變時自動重算"""
    return run_market_scanner(
        stock_dict={sid: data for sid, data in _stock_dict.items() if data.index[-1].normalize() == market_day},
        strategy_name=strategy_name
    )



dates = [group.index[-1].normalize() for group in stock_dict.values()]
latest_data_day = max(dates)
updated = dates.count(latest_data_day)
st.html(f"""
<div class="market">
  <h2>選股工作台</h2>
  <div><span>行情日期</span> <b>{latest_data_day:%Y.%m.%d}</b>
  <span>已更新</span> <b>{updated:,} / {len(dates):,}</b> 筆代碼</div>
</div>""")
if (pd.Timestamp.today().normalize() - latest_data_day).days > 7:
    st.warning("市場資料已超過 7 天未更新，請留意行情日期。")

def strategy_label(name: str) -> str:
    config = get_strategy_config(name)
    unit = "週" if config["timeframe"] == "W" else "日"
    return f"{name[:2]} · {config['short_ma']}/{config['long_ma']} {unit}"


with st.container(key="filters"):
    direction, mode, pattern, price, extras = st.columns([1.05, 1.65, 1.5, 1.14, 1])
    with direction:
        st.radio("交易方向", ["做多", "放空"], horizontal=True, key="trade_side",
                 label_visibility="collapsed")
    with mode:
        strategy_name = st.selectbox("選股模式", get_strategy_names(is_short=short),
                                     format_func=strategy_label,
                                     label_visibility="collapsed")
    with pattern:
        patterns = (["反彈遇壓 (量縮潛伏)", "弱勢破底 (帶量下殺)"] if short else
                    ["拉回支撐 (轉強確認)", "強勢創高 (帶量突破)"])
        entry_pattern = st.selectbox("進場型態", patterns, format_func=lambda name: name.split()[0],
                                     label_visibility="collapsed")
    with price:
        prices = {"高價股(100元以上)": "股價 ≥ 100 元", "低價股(100元以下)": "股價 < 100 元"}
        price_range = st.selectbox("股價區間", list(prices), format_func=prices.get,
                                   label_visibility="collapsed")
    with extras:
        with st.popover("更多篩選"):
            filter_high_vol = st.checkbox("20 日均量 ≥ 1,000 張", value=True)
            exclude_emerging = st.checkbox("排除興櫃與創櫃板", value=True)
            st.caption("僅掃描行情日期與市場最新資料一致的標的。每天 17:35 起分五輪更新，最後一輪於次日 01:35 啟動。")

cfg = get_strategy_config(strategy_name)
min_vol = 1000 if filter_high_vol else 0
pullback = "拉回支撐" in entry_pattern
filters = (entry_pattern, min_vol, price_range, exclude_emerging)
with st.spinner(f"正在掃描{strategy_name[:2]}訊號…"):
    raw = run_scanner_cached(stock_dict, strategy_name, current_mtime_key, latest_data_day)
formal = filter_scan_results(raw, *filters)
watch = filter_scan_results(raw, *filters, watch_only=True) if pullback else pd.DataFrame()


def ticker_label(sid: str) -> str:
    data = stock_dict[sid]
    change, tone = price_change(data["Close"])
    name = get_stock_name(sid).replace("*", r"\*")
    return f"**{name}**  `{sid}`  *{data['Close'].iloc[-1]:,.2f}*  :{tone}[{change}]"


def choose_stock() -> tuple[str | None, bool]:
    """Prefer a nonempty list when filters change, then respect explicit tab choices."""
    watching = False
    if pullback:
        context = (strategy_name, filters, current_mtime_key)
        if "pool" not in st.session_state or st.session_state.get("pool_context") != context:
            st.session_state.pool_context = context
            st.session_state.pool = "觀察名單" if formal.empty and not watch.empty else "正式入選"
        counts = {"正式入選": len(formal), "觀察名單": len(watch)}
        tab = st.radio("名單", list(counts), key="pool", horizontal=True,
                       format_func=lambda name: f"{name}  {counts[name]}",
                       label_visibility="collapsed")
        watching = tab == "觀察名單"
    else:
        st.markdown(f"**正式入選　{len(formal)} 檔**")
    results = watch if watching else formal
    if results.empty:
        st.caption("目前沒有待確認的標的。" if watching else "目前沒有正式入選標的。")
        return None, watching
    results = results.sort_values(["Is_New", "距長均線(%)"], ascending=[False, True])
    ids = results["股票代號"].astype(str).tolist()
    if len(ids) > 6:
        query = st.text_input("搜尋名單", placeholder="搜尋代號或名稱", label_visibility="collapsed").strip()
        ids = [sid for sid in ids if query.casefold() in (sid + get_stock_name(sid)).casefold()]
        if not ids:
            st.caption("找不到符合搜尋的股票，請清除或修改關鍵字。")
            return None, watching
    st.html('<div class="list-head"><span>股票</span><span>收盤價　　日漲跌</span></div>')
    with st.container(key="tickers"):
        sid = st.radio("選擇股票", ids, format_func=ticker_label, label_visibility="collapsed",
                       key="watch_stock" if watching else "selected_stock")
    return sid, watching


with st.container(key="workspace"):
    left, right = st.columns([1, 2.35], gap="medium")
    with left:
        with st.container(key="results"):
            lookup = st.text_input("個股入選診斷", key="diagnosis_id",
                                   placeholder="輸入股號後按 Enter，例如 2330").strip()
            if lookup:
                st.button("返回選股名單", on_click=reset_lookup)
            else:
                stock_id, watching = choose_stock()
        with st.container(key="rules"):
            show_funnel(raw, filters, formal, watch, updated)
            unit = "週" if cfg["timeframe"] == "W" else "日"
            cross = "死亡交叉" if short else "黃金交叉"
            volume = "20 日均量 ≥ 1,000 張" if filter_high_vol else "不限成交量"
            market = "排除興櫃與創櫃板" if exclude_emerging else "含興櫃與創櫃板"
            rules = {
                "拉回支撐": "近 20 個交易日帶量突破，量縮拉回守住長均線，收盤高於前日高點才入選。",
                "反彈遇壓": "成交量低於 20 期均量，收盤在長均線下方 0～8%。",
                "強勢創高": "量達 20 期均量 1.2 倍，收盤達前 20 期高點且位於當期振幅上方 40%。",
                "弱勢破底": "量達 20 期均量 1.2 倍，收盤達前 20 期低點或更低，且位於振幅下方 40%。",
            }
            with st.expander("策略細節"):
                st.write(rules[entry_pattern.split()[0]])
                st.write(f"{cross}後經過至多 {cfg['n_days']} 個交易日（交叉當日算第 0 日），且長均線較 3 期前{'下彎' if short else '上揚'}。")
                st.write(f"{volume}，{market}。")
                st.caption("排除近 20 期均線交叉至少 3 次的標的。交叉後 3 個交易日內優先，再依距長均線的百分比排序。")
                if pullback:
                    st.caption("突破當日成交量須達 20 日均量 1.2 倍，拉回時量低於均量且收低，收盤在長均線上方 0～8%。收平前高仍觀察。")
    with right:
        if lookup:
            with st.container(key="report"):
                show_diagnosis(lookup, get_stock_name(lookup), stock_dict, latest_data_day,
                               strategy_name, filters, formal, watch)
        elif stock_id:
            selected = (watch if watching else formal).set_index("股票代號").loc[stock_id]
            render_kline_chart(stock_id, strategy_name, stock_dict, stock_name_map, t,
                               *filters, watching=watching, recent=bool(selected["Is_New"]))
        else:
            with st.container(key="empty"):
                st.html(banner("empty", "暫無符合項目" if formal.empty and watch.empty else
                               "尚無觀察標的" if watching and watch.empty else
                               "尚無正式入選" if not watching and formal.empty else "查無符合的股票", short=short))
                if formal.empty and watch.empty:
                    st.write("可切換股價區間、進場型態，或在「更多篩選」調整成交量與市場。")
                elif not watching and formal.empty:
                    st.write(f"觀察名單有 {len(watch)} 檔等待轉強。收盤高於前日高點後，才會列入正式入選和回測。")
                elif watching and watch.empty:
                    st.write("切換至正式入選即可查看已確認的股票。")
                else:
                    st.write("清除搜尋條件後即可查看個股圖表。")
