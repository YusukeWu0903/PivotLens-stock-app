"""依工作台的策略與股票池條件，說明單一代號當日的篩選結果。"""

from dataclasses import dataclass, field

import pandas as pd

from src.config_manager import get_strategy_config
from src.strategies import evaluate_stock, filter_scan_results, pool_conditions


@dataclass
class Report:
    status: str
    message: str = ""
    checks: list = field(default_factory=list)
    events: list = field(default_factory=list)

    def check(self, name, passed, observed, rule):
        self.checks.append((name, passed, observed, rule))


def pullback_checks(report, trace):
    events = trace["events"]
    report.events = events
    latest = events[-1]
    # Only the last breakout that survived any subsequent reset can be active.
    start = retreat = reset = None
    for day in events:
        if day["事件"] == "帶量突破":
            start, retreat, reset = day, None, None
        elif day["事件"] in ("先前已轉強", "跌破長均線"):
            start, retreat, reset = None, None, day
        elif day["事件"] == "量縮拉回" and retreat is None:
            retreat = day

    if start:
        detail = (f"{start['日期']} 收 {start['收盤']:,.2f}，前高 {start['前20日高點']:,.2f}，"
                  f"量比 {start['量比']:.3f} 倍" if start["量比"] is not None else
                  f"{start['日期']} 觸發，均量為零")
    elif reset:
        detail = f"{reset['日期']} {reset['事件']}，該輪結束"
    else:
        highs = sum(d["收盤"] > d["前20日高點"] for d in events)
        detail = f"檢查期間有 {highs} 天收盤創高，符合量價條件 0 天"
    report.check("有效帶量突破", start is not None, detail,
                 "距行情日 0～20 個交易日，收盤 > 前 20 日高點且量 ≥ 20 日均量 1.2 倍")
    if retreat:
        detail = (f"{retreat['日期']} 收 {retreat['收盤']:,.2f}，前收 {retreat['前收']:,.2f}，"
                  f"量比 {retreat['量比']:.3f} 倍，長均線 {retreat['長均線']:,.2f}")
    elif start:
        detail = "突破後尚未出現合格拉回"
    else:
        detail = "等待有效突破"
    report.check("量縮拉回", retreat is not None if start else None, detail,
                 "突破後收低、量低於 20 日均量，收盤在長均線上方 0～8%")
    confirmed = trace["row"]["Pullback_State"] == "正式入選"
    detail = f"收盤 {latest['收盤']:,.2f}，前日高點 {latest['前日高點']:,.2f}"
    if retreat and retreat["日期"] == latest["日期"]:
        detail += "，本日才完成拉回"
    report.check("收盤轉強", confirmed if retreat else None, detail,
                 "進入觀察後，首次收盤 > 前日高點，等於仍觀察")


def diagnose_stock(sid, stocks, market_day, strategy, pattern, minimum, price_range, exclude):
    if not (sid.isascii() and sid.isdigit() and len(sid) == 4):
        return Report("格式不符", "請輸入四位數字股號，例如 2330。")
    data = stocks.get(sid)
    if data is None or data.empty:
        return Report("查無行情", "本機市場快取沒有這個代號的行情，無法判定選股條件。")
    last = data.index[-1].normalize()
    if last != market_day:
        return Report("行情未更新", f"此股行情到 {last:%Y-%m-%d}，市場資料到 {market_day:%Y-%m-%d}。本次掃描只納入同日資料。")

    cfg = get_strategy_config(strategy)
    trace = {}
    candidate = evaluate_stock(sid, data, strategy, cfg, trace=trace)
    if "error" in trace:
        return Report("資料不足", trace["error"])

    row = trace["row"]
    frame = pd.DataFrame([row])
    report = Report("未入選")
    if candidate is not None:
        args = (frame, pattern, minimum, price_range, exclude)
        if not filter_scan_results(*args).empty:
            report.status = "正式入選"
        elif "拉回支撐" in pattern and not filter_scan_results(*args, watch_only=True).empty:
            report.status = "觀察中"

    short = "空" in strategy or "死" in strategy
    cross = "死亡交叉" if short else "黃金交叉"
    operator = "<" if short else ">"
    last_cross = trace["last_cross"]
    when = "計算範圍內沒有交叉紀錄"
    if last_cross is not None:
        days = trace["cross_age"]
        when = f"{last_cross:%Y-%m-%d}，距行情日 {days} 個交易日"
    report.check("均線糾結", trace["crosses"] < 3, f"近 20 期交叉 {trace['crosses']} 次", "金叉與死叉合計 < 3 次")
    report.check(cross, trace["recent"], when, f"距行情日 ≤ {cfg['n_days']} 個交易日")
    report.check("均線排列", trace["aligned"], f"短均 {trace['short']:.4f}，長均 {trace['long']:.4f}",
                 f"MA{cfg['short_ma']} {operator} MA{cfg['long_ma']}")
    report.check("長均線方向", trace["trending"], f"本期 {trace['long']:.4f}，3 期前 {trace['previous']:.4f}",
                 f"本期長均線 {operator} 3 期前長均線")

    pool = pool_conditions(frame, minimum, price_range, exclude)
    report.check("20 日均量", pool["20 日均量"].iloc[0], f"{row['20日均量(張)']:,} 張",
                 f"≥ {minimum:,} 張" if minimum else "不限成交量")
    report.check("股價區間", pool["股價區間"].iloc[0], f"收盤 {row['最新收盤價']:,.2f} 元",
                 "≥ 100 元" if price_range.startswith("高價") else "< 100 元")
    report.check("交易市場", not exclude or pool["交易市場"].iloc[0],
                 "符合興櫃排除規則" if row["Is_Emerging"] else "未觸發興櫃排除規則",
                 "排除興櫃與創櫃板" if exclude else "不限市場")

    if "拉回支撐" in pattern:
        pullback_checks(report, trace)
    else:
        average = trace["average"]
        ratio = f"{trace['volume'] / average:.4f} 倍" if average > 0 else "均量為零或不足"
        bias = row["Bias_Rate"]
        if "反彈遇壓" in pattern:
            report.check("量縮", row["Vol_Shrink"], ratio, "本期量 < 20 期均量")
            report.check("反彈位置", 0 <= bias <= 0.08, f"（長均線 − 收盤）÷ 長均線 = {bias:.3%}", "長均線下方 0～8%")
        else:
            report.check("均線位置", row["Support_Holds"], f"收盤 {row['最新收盤價']:,.2f}，長均線 {trace['long']:.4f}",
                         "收盤 ≤ 長均線 × 1.01" if short else "收盤 ≥ 長均線 × 0.99")
            report.check("帶量", row["Vol_Surge"], ratio, "本期量 ≥ 20 期均量 1.2 倍")
            report.check("收盤破底" if short else "收盤創高", trace["broke"], f"收盤 {row['最新收盤價']:,.2f}",
                         f"收盤 {'≤' if short else '≥'} 前 20 期{'低' if short else '高'}點 {trace['level']:,.2f}")
            position = trace["position"]
            report.check("收盤位置", trace["candle"], f"由低至高 {position:.2%}" if position is not None else "無振幅，依規則通過",
                         "振幅位置 ≤ 40%" if short else "振幅位置 ≥ 60%")
    return report
