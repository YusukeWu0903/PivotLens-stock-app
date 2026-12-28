"""
src/strategies.py
核心策略運算邏輯模組

純 Pandas 運算，無 Streamlit 依賴，易於單元測試。
"""

import os
import pandas as pd


# ==========================================
# 興櫃股票清單快取（離線讀取，零 API 成本）
# ==========================================
_EMERGING_STOCKS_CACHE = None


def _load_emerging_stocks() -> set:
    """讀取本地 emerging_stocks.txt 中的興櫃股票代號"""
    global _EMERGING_STOCKS_CACHE
    if _EMERGING_STOCKS_CACHE is not None:
        return _EMERGING_STOCKS_CACHE

    file_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "emerging_stocks.txt")
    try:
        with open(file_path, "r") as f:
            _EMERGING_STOCKS_CACHE = set(f.read().splitlines())
    except FileNotFoundError:
        print("⚠️ 找不到 emerging_stocks.txt，興櫃過濾可能不精準。")
        _EMERGING_STOCKS_CACHE = set()
    return _EMERGING_STOCKS_CACHE


def is_emerging_stock(stock_id: str) -> bool:
    """
    判斷是否為興櫃/創櫃股。
    優先使用本地 emerging_stocks.txt 清單，檔案遺失時退回代號前綴備用邏輯。
    """
    emerging_set = _load_emerging_stocks()
    if str(stock_id) in emerging_set:
        return True
    # 容錯備用：若清單遺失，退回最基本的防護（僅過濾 74, 75）
    return str(stock_id).startswith(("74", "75"))


# ==========================================
# 量價門檻與畫面篩選共用規則
# ==========================================
VOLUME_SHRINK_RATIO = 1.0
VOLUME_SURGE_RATIO = 1.2


def pool_conditions(scan_df, min_volume_sheets, price_range, exclude_emerging):
    """Share the exact per-stock gates between filtering and the diagnostic report."""
    checks = {"20 日均量": scan_df["20日均量(張)"] >= min_volume_sheets}
    if price_range == "高價股(100元以上)":
        checks["股價區間"] = scan_df["最新收盤價"] >= 100
    elif price_range == "低價股(100元以下)":
        checks["股價區間"] = scan_df["最新收盤價"] < 100
    else:
        raise ValueError(f"未知的股價區間: {price_range}")
    if exclude_emerging:
        checks["交易市場"] = ~scan_df["Is_Emerging"]
    return checks


def filter_pool(scan_df, min_volume_sheets, price_range, exclude_emerging):
    if scan_df.empty:
        return scan_df.copy()
    checks = pool_conditions(scan_df, min_volume_sheets, price_range, exclude_emerging)
    return scan_df[pd.DataFrame(checks).all(axis=1)]


def filter_scan_results(
    scan_df: pd.DataFrame,
    entry_pattern: str,
    min_volume_sheets: int,
    price_range: str,
    exclude_emerging: bool,
    *, watch_only: bool = False,
) -> pd.DataFrame:
    """Apply the same visible filters to today's scan and historical signals."""
    if scan_df.empty:
        return scan_df.copy()

    filtered = filter_pool(scan_df, min_volume_sheets, price_range, exclude_emerging)

    if "強勢創高" in entry_pattern or "弱勢破底" in entry_pattern:
        return filtered[
            filtered["Support_Holds"]
            & filtered["Momentum_Breakout"]
            & filtered["Vol_Surge"]
        ].copy()
    if "拉回支撐" in entry_pattern:
        state = "觀察中" if watch_only else "正式入選"
        return filtered[filtered["Pullback_State"] == state].copy()
    if watch_only:
        return filtered.iloc[0:0].copy()
    if "反彈遇壓" in entry_pattern:
        return filtered[
            filtered["Support_Holds"]
            & filtered["Vol_Shrink"]
            & filtered["Bias_Rate"].between(0.0, 0.08)
        ].copy()
    raise ValueError(f"未知的買賣點型態: {entry_pattern}")


# ==========================================
# 核心運算函式
# ==========================================
def process_timeframe_and_ma(
    df: pd.DataFrame,
    timeframe: str,
    short_ma: int,
    long_ma: int
) -> pd.DataFrame:
    """
    根據指定週期進行重採樣與均線計算

    Args:
        df: 原始日線資料 (需包含 Date index, Open, High, Low, Close, Volume)
        timeframe: "D" (日線) 或 "W" (周線)
        short_ma: 短均線週期
        long_ma: 長均線週期

    Returns:
        處理後的 DataFrame (含 MA_short, MA_long, Vol_MA20)
    """
    if timeframe == "W":
        df_resampled = df.resample("W-FRI").agg({
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }).dropna()
    else:
        df_resampled = df.copy()

    df_resampled["MA_short"] = df_resampled["Close"].rolling(window=short_ma).mean()
    df_resampled["MA_long"] = df_resampled["Close"].rolling(window=long_ma).mean()
    df_resampled["Vol_MA20"] = df_resampled["Volume"].rolling(window=20).mean()
    return df_resampled


def calculate_historical_win_rate(
    df: pd.DataFrame,
    short_ma: int,
    long_ma: int,
    signal_type: str = "多方",
    n_days: int = 15,
    threshold: float = 0.04,
    i18n: dict | None = None
) -> tuple[dict | None, pd.DataFrame | None]:
    """
    計算歷史勝率與交易明細

    Args:
        df: 已計算好均線的 DataFrame
        short_ma: 短均線週期
        long_ma: 長均線週期
        signal_type: "多方" 或 "空方"
        n_days: 交叉後最多經過幾根日 K，交叉當日為第 0 日
        threshold: 均線容錯極限 (%)
        i18n: 語言包字典 (用於日誌欄位名稱)

    Returns:
        (summary_dict, trade_logs_df) 或 (None, None) 若無樣本
    """
    df_calc = df.copy()

    # 根據 signal_type 決定交叉方向、排列條件與勝率判定
    if signal_type == "空方":
        # 空方：死叉 + 空頭排列 (短均線 < 長均線)
        cross = (
            (df_calc["MA_short"] < df_calc["MA_long"])
            & (df_calc["MA_short"].shift(1) >= df_calc["MA_long"].shift(1))
        )
        order = df_calc["MA_short"] < df_calc["MA_long"]
        win_condition = lambda ret: ret < 0  # 做空獲利：價格下跌算贏
    else:
        # 多方：金叉 + 多頭排列 (短均線 > 長均線)
        cross = (
            (df_calc["MA_short"] > df_calc["MA_long"])
            & (df_calc["MA_short"].shift(1) <= df_calc["MA_long"].shift(1))
        )
        order = df_calc["MA_short"] > df_calc["MA_long"]
        win_condition = lambda ret: ret > 0  # 做多獲利：價格上漲算贏

    recent_cross = cross.rolling(window=n_days + 1, min_periods=1).max() > 0
    price_near = (abs(df_calc["Close"] - df_calc["MA_long"]) / df_calc["MA_long"]) <= threshold
    signal_mask = recent_cross & order & price_near
    entry_signals = signal_mask & (~signal_mask.shift(1, fill_value=False))
    signal_dates = df_calc[entry_signals].index

    if i18n is None:
        i18n = {
            "log_entry_date": "訊號觸發(進場)日",
            "log_entry_price": "進場價格",
            "log_exit_date": "{days}日後結算日",
            "log_ret": "{days}日報酬(%)",
        }

    results, trade_logs = [], []
    for date in signal_dates:
        loc = df_calc.index.get_loc(date)
        entry_price = df_calc.loc[date, "Close"]
        log_entry = {
            i18n["log_entry_date"]: date.strftime("%Y-%m-%d"),
            i18n["log_entry_price"]: round(entry_price, 2),
        }
        res = {}
        for hold_days in [5, 10, 20]:
            if loc + hold_days < len(df_calc):
                exit_date = df_calc.index[loc + hold_days]
                future_price = df_calc["Close"].iloc[loc + hold_days]
                ret = (future_price - entry_price) / entry_price
                res[f"ret_{hold_days}d"] = ret
                res[f"win_{hold_days}d"] = 1 if win_condition(ret) else 0
                log_entry[i18n["log_exit_date"].format(days=hold_days)] = exit_date.strftime("%Y-%m-%d")
                log_entry[i18n["log_ret"].format(days=hold_days)] = f"{round(ret * 100, 2)}%"
        if res:
            results.append(res)
            trade_logs.append(log_entry)

    if not results:
        return None, None

    df_res, df_logs = pd.DataFrame(results), pd.DataFrame(trade_logs)
    summary = {"total_signals": len(df_res)}
    for hold_days in [5, 10, 20]:
        if f"win_{hold_days}d" in df_res.columns:
            summary[f"win_rate_{hold_days}d"] = round(df_res[f"win_{hold_days}d"].mean() * 100, 1)
            summary[f"avg_ret_{hold_days}d"] = round(df_res[f"ret_{hold_days}d"].mean() * 100, 2)
    return summary, df_logs


def long_pullback_state(df: pd.DataFrame, events: list | None = None) -> str:
    """Trace the same ordered events used for scanning, only when requested."""
    close, high, volume = df["Close"], df["High"], df["Volume"]
    prior_high = high.shift().rolling(20).max()
    breakout = (close > prior_high) & (volume >= VOLUME_SURGE_RATIO * df["Vol_MA20"])
    pullback = (
        (close < close.shift()) & (volume < df["Vol_MA20"])
        & ((close / df["MA_long"] - 1).between(0, 0.08))
    )
    armed = watching = False
    for pos in range(max(1, len(df) - 21), len(df)):
        confirmed = watching and close.iloc[pos] > high.iloc[pos - 1]
        if confirmed and pos == len(df) - 1:
            event = "轉強確認"
        elif breakout.iloc[pos]:
            armed, watching = True, False
            event = "帶量突破"
        elif confirmed or close.iloc[pos] < df["MA_long"].iloc[pos]:
            event = "先前已轉強" if confirmed else ("跌破長均線" if armed else "")
            armed = watching = False
        elif armed and pullback.iloc[pos]:
            watching = True
            event = "量縮拉回"
        else:
            event = ""
        if events is not None:
            average = df["Vol_MA20"].iloc[pos]
            events.append({
                "日期": df.index[pos].strftime("%Y-%m-%d"), "事件": event,
                "收盤": close.iloc[pos], "前收": close.iloc[pos - 1],
                "前日高點": high.iloc[pos - 1], "前20日高點": prior_high.iloc[pos],
                "量比": volume.iloc[pos] / average if average > 0 else None,
                "長均線": df["MA_long"].iloc[pos],
            })
        if confirmed and pos == len(df) - 1:
            return "正式入選"
    return "觀察中" if watching else ""


def run_market_scanner(
    stock_dict: dict,
    strategy_name: str,
    strategy_config: dict | None = None,
) -> pd.DataFrame:
    """Only publish rows that pass all base gates."""
    if strategy_config is None:
        from src.config_manager import get_strategy_config
        strategy_config = get_strategy_config(strategy_name)

    results = []
    for stock_id, df_raw in stock_dict.items():
        row = evaluate_stock(stock_id, df_raw, strategy_name, strategy_config)
        if row is not None:
            results.append(row)
    return pd.DataFrame(results)


def evaluate_stock(stock_id, df_raw, strategy_name, cfg, *, trace=None):
    """Capture rejected candidates for inspection without adding them to the scan."""
    timeframe = cfg["timeframe"]
    short_ma, long_ma = cfg["short_ma"], cfg["long_ma"]
    n_days = cfg["n_days"]
    is_short_strategy = "空" in strategy_name or "死" in strategy_name

    if not (str(stock_id).isdigit() and len(str(stock_id)) == 4):
        if trace is not None:
            trace["error"] = "選股器僅掃描四位數字代號。"
        return None

    lookback_bars = 350 if timeframe == "W" else 120
    df_slice = df_raw.tail(lookback_bars).copy()
    if len(df_slice) < 40:
        if trace is not None:
            trace["error"] = f"僅有 {len(df_slice)} 筆日線，基本掃描至少需要 40 筆。"
        return None

    raw_avg_vol = (df_slice["Volume"] // 1000).tail(20).mean()
    df = process_timeframe_and_ma(df_slice, timeframe, short_ma, long_ma)
    if len(df) < long_ma + 5:
        if trace is not None:
            unit = "週" if timeframe == "W" else "日"
            trace["error"] = f"現有 {len(df)} 根{unit} K，策略至少需要 {long_ma + 5} 根。"
        return None

    golden_cross = (
        (df["MA_short"] > df["MA_long"])
        & (df["MA_short"].shift(1) <= df["MA_long"].shift(1))
    )
    death_cross = (
        (df["MA_short"] < df["MA_long"])
        & (df["MA_short"].shift(1) >= df["MA_long"].shift(1))
    )

    entangled_crosses = (golden_cross | death_cross).tail(20).sum()
    if entangled_crosses >= 3 and trace is None:
        return None

    current_ma_long = df["MA_long"].iloc[-1]
    ma_long_prev = df["MA_long"].iloc[-4] if len(df) >= 4 else current_ma_long

    if pd.isna(current_ma_long) or current_ma_long == 0 or pd.isna(raw_avg_vol):
        if trace is not None:
            trace["error"] = "長均線或成交量無法計算，無法可靠判定。"
        return None

    close_price = df["Close"].iloc[-1]
    current_vol = df["Volume"].iloc[-1]
    vol_ma20 = df["Volume"].rolling(20).mean().iloc[-1]

    # 交叉當日為第 0 日。週 K 的週五標記可能落在休市日或尚未到來，
    # 先對回該週最後一筆已知日線，再按後續日 K 根數計算。
    cross_mask = death_cross if is_short_strategy else golden_cross
    cross_indices = df.index[cross_mask]
    last_cross_date = None
    cross_age = None
    if len(cross_indices):
        end_pos = df_slice.index.searchsorted(cross_indices[-1], side="right")
        last_cross_date = df_slice.index[end_pos - 1]
        cross_age = len(df_slice) - end_pos
    recent_cross_signal = cross_age is not None and cross_age <= n_days

    # ==========================================
    # 📈 雙引擎指標計算
    # ==========================================
    if not is_short_strategy:
        ma_alignment = df["MA_short"].iloc[-1] > df["MA_long"].iloc[-1]
        ma_trend = current_ma_long > ma_long_prev

        bias_rate = (close_price - current_ma_long) / current_ma_long
        support_holds = bias_rate >= -0.01  # 支撐不破

        # 1. 抓取「昨天以前」近 20 日的最高價 (排除今天)
        prev_high_20 = df["High"].iloc[:-1].tail(20).max()

        # 2. 實質突破：今日收盤價必須「大於等於」前 20 日最高價 (無折扣)
        is_real_breakout = close_price >= prev_high_20

        # 3. K 棒實體強度：收盤價需位於今日高低振幅的上半部 60% 以上 (避免長上影線)
        day_range = df["High"].iloc[-1] - df["Low"].iloc[-1]
        is_strong_close = (close_price - df["Low"].iloc[-1]) >= (day_range * 0.6) if day_range > 0 else True

        momentum_breakout = is_real_breakout and is_strong_close

    else:
        # ==========================================
        # 📉 做空破底邏輯
        # ==========================================
        ma_alignment = df["MA_short"].iloc[-1] < df["MA_long"].iloc[-1]
        ma_trend = current_ma_long < ma_long_prev

        bias_rate = (current_ma_long - close_price) / current_ma_long
        support_holds = bias_rate >= -0.01  # 壓力不破

        # 抓取「昨天以前」近 20 日的最低價
        prev_low_20 = df["Low"].iloc[:-1].tail(20).min()

        # 實質跌破：收盤價小於等於前 20 日最低價
        is_real_breakdown = close_price <= prev_low_20

        # K 棒收在低點附近 (收在振幅下半部 40% 以下)
        day_range = df["High"].iloc[-1] - df["Low"].iloc[-1]
        is_weak_close = (close_price - df["Low"].iloc[-1]) <= (day_range * 0.4) if day_range > 0 else True

        momentum_breakout = is_real_breakdown and is_weak_close

    # 基礎門檻：連訊號或趨勢都沒有的，直接淘汰以省記憶體
    eligible = entangled_crosses < 3 and recent_cross_signal and ma_alignment and ma_trend
    if not eligible and trace is None:
        return None

    vol_shrink = current_vol < (vol_ma20 * VOLUME_SHRINK_RATIO)
    vol_surge = current_vol >= (vol_ma20 * VOLUME_SURGE_RATIO)

    is_new_signal = cross_age is not None and cross_age <= 3

    events = [] if trace is not None else None
    row = {
        "股票代號": stock_id,
        "股票名稱": stock_id,
        "最新收盤價": round(close_price, 2),
        "20日均量(張)": int(raw_avg_vol),
        "距長均線(%)": round(bias_rate * 100, 2),
        "Bias_Rate": bias_rate,
        "Support_Holds": support_holds,
        "Momentum_Breakout": momentum_breakout,
        "Vol_Shrink": vol_shrink,
        "Pullback_State": "" if is_short_strategy else long_pullback_state(
            df if timeframe == "D" else process_timeframe_and_ma(df_slice, "D", short_ma, long_ma), events
        ),
        "Vol_Surge": vol_surge,
        "Is_New": is_new_signal,
        "Is_Emerging": is_emerging_stock(str(stock_id)),
        "週期形態": "周K" if timeframe == "W" else "日K",
        "資料日期": df_raw.index[-1].strftime("%Y-%m-%d"),
    }
    if trace is not None:
        trace.update(
            row=row, events=events, crosses=int(entangled_crosses),
            last_cross=last_cross_date, cross_age=cross_age,
            recent=recent_cross_signal, aligned=ma_alignment, trending=ma_trend,
            short=df["MA_short"].iloc[-1], long=current_ma_long, previous=ma_long_prev,
            volume=current_vol, average=vol_ma20,
            level=prev_low_20 if is_short_strategy else prev_high_20,
            broke=is_real_breakdown if is_short_strategy else is_real_breakout,
            candle=is_weak_close if is_short_strategy else is_strong_close,
            position=(close_price - df["Low"].iloc[-1]) / day_range if day_range > 0 else None,
        )
    return row if eligible else None

def calculate_screen_win_rate(
    df_raw: pd.DataFrame,
    stock_id: str,
    strategy_name: str,
    entry_pattern: str,
    min_volume_sheets: int,
    price_range: str,
    exclude_emerging: bool,
    i18n: dict,
) -> tuple[dict | None, pd.DataFrame | None]:
    """Replay the selected screen at each historical close over the last year.

    Consecutive matching bars form one entry. Returns are measured after 5, 10,
    and 20 trading bars for daily strategies or completed weekly bars for weekly
    strategies. An entry contributes only to horizons with a known exit price.
    """
    from src.config_manager import get_strategy_config

    cfg = get_strategy_config(strategy_name)
    daily = df_raw.copy()
    if not isinstance(daily.index, pd.DatetimeIndex):
        daily.index = pd.to_datetime(daily.index)
    daily = daily.sort_index()
    daily = daily[~daily.index.duplicated(keep="last")]
    if daily.empty:
        return None, None

    if cfg["timeframe"] == "W":
        candidate_dates = daily.groupby(pd.Grouper(freq="W-FRI")).tail(1).index
        unit = "週"
    else:
        candidate_dates = daily.index
        unit = "日"

    cutoff = daily.index[-1] - pd.Timedelta(days=365)
    first_recent = candidate_dates.searchsorted(cutoff)
    if first_recent == len(candidate_dates):
        return None, None

    # Replay one bar before the window so an existing matching run is not
    # incorrectly counted as a new entry at the one-year boundary.
    replay_start = max(0, first_recent - 1)
    previous_match = False
    entries = []
    for candidate_index in range(replay_start, len(candidate_dates)):
        date = candidate_dates[candidate_index]
        daily_position = daily.index.get_loc(date)
        snapshot = run_market_scanner(
            {str(stock_id): daily.iloc[:daily_position + 1]}, strategy_name
        )
        match = not filter_scan_results(
            snapshot, entry_pattern, min_volume_sheets, price_range,
            exclude_emerging,
        ).empty
        if candidate_index >= first_recent and match and not previous_match:
            entries.append(candidate_index)
        previous_match = match

    if not entries:
        return None, None

    closes = daily.loc[candidate_dates, "Close"]
    is_short = "空" in strategy_name or "死" in strategy_name
    summary = {"total_signals": len(entries)}
    logs = []
    horizon_results = {5: [], 10: [], 20: []}
    for entry_index in entries:
        entry_date = candidate_dates[entry_index]
        entry_price = float(closes.iloc[entry_index])
        log = {
            i18n["log_entry_date"]: entry_date.strftime("%Y-%m-%d"),
            i18n["log_entry_price"]: round(entry_price, 2),
        }
        for hold_bars in horizon_results:
            exit_index = entry_index + hold_bars
            if exit_index >= len(candidate_dates):
                continue
            exit_price = float(closes.iloc[exit_index])
            ret = (exit_price - entry_price) / entry_price
            if is_short:
                ret = -ret
            horizon_results[hold_bars].append(ret)
            log[f"{hold_bars}{unit}後結算日"] = candidate_dates[exit_index].strftime("%Y-%m-%d")
            log[f"{hold_bars}{unit}報酬(%)"] = f"{ret * 100:.2f}%"
        logs.append(log)

    for hold_bars, returns in horizon_results.items():
        summary[f"samples_{hold_bars}d"] = len(returns)
        if returns:
            summary[f"win_rate_{hold_bars}d"] = round(
                sum(ret > 0 for ret in returns) / len(returns) * 100, 1
            )
            summary[f"avg_ret_{hold_bars}d"] = round(
                sum(returns) / len(returns) * 100, 2
            )
    return summary, pd.DataFrame(logs)
