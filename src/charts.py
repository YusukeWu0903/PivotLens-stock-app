"""個股價格、量價條件與正式入選統計。"""

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.landscape import signal_banner
from src.config_manager import get_strategy_config
from src.strategies import calculate_screen_win_rate, process_timeframe_and_ma

UP = "#d44254"
DOWN = "#09856d"
FAST = "#dc8614"
SLOW = "#3466d8"


def price_change(closes: pd.Series) -> tuple[str, str]:
    previous, current = closes.iloc[-2:]
    if pd.isna(previous) or previous == 0 or pd.isna(current):
        return "—", "gray"
    pct = (current - previous) / previous * 100
    if pct == 0:
        return "0.00%", "gray"
    return f"{pct:+.2f}%", "red" if pct > 0 else "green"


def make_chart(data, cfg, periods, unit):
    frame = data.tail(periods)
    dates = frame.index.strftime("%Y-%m-%d").tolist()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                        vertical_spacing=0.055, row_heights=[0.78, 0.22])
    hover = [
        f"<b>{date}</b><br>開 {row.Open:,.2f}　高 {row.High:,.2f}"
        f"<br>低 {row.Low:,.2f}　收 {row.Close:,.2f}"
        f"<br>MA{cfg['short_ma']}　{row.MA_short:,.2f}"
        f"<br>MA{cfg['long_ma']}　{row.MA_long:,.2f}"
        f"<br>成交量 {row.Volume // 1000:,.0f} 張"
        for date, row in zip(dates, frame.itertuples())
    ]
    fig.add_trace(go.Candlestick(
        x=dates, open=frame.Open, high=frame.High, low=frame.Low, close=frame.Close,
        increasing=dict(line=dict(color=UP, width=1.2), fillcolor=UP),
        decreasing=dict(line=dict(color=DOWN, width=1.2), fillcolor=DOWN),
        name=f"{unit} K", text=hover, hoverinfo="text",
    ), row=1, col=1)
    for series, color, period in (("MA_short", FAST, cfg["short_ma"]),
                                  ("MA_long", SLOW, cfg["long_ma"])):
        fig.add_trace(go.Scatter(
            x=dates, y=frame[series], mode="lines", name=f"MA{period}",
            line=dict(color=color, width=1.8), hoverinfo="skip",
        ), row=1, col=1)

    spread = data.MA_short - data.MA_long
    bullish = spread.iloc[-1] > 0
    crossing = ((spread > 0) & (spread.shift() <= 0) if bullish else
                (spread < 0) & (spread.shift() >= 0))
    points = frame.loc[crossing.reindex(frame.index)]
    if not points.empty:
        label = "黃金交叉" if bullish else "死亡交叉"
        fig.add_trace(go.Scatter(
            x=points.index.strftime("%Y-%m-%d").tolist(),
            y=points.Low * 0.985 if bullish else points.High * 1.015,
            mode="markers", name=label, hovertemplate=label + "<extra></extra>",
            marker=dict(symbol="triangle-up" if bullish else "triangle-down",
                        size=11, color="#253b66"),
        ), row=1, col=1)
    colors = [UP if c >= o else DOWN for c, o in zip(frame.Close, frame.Open)]
    fig.add_trace(go.Bar(
        x=dates, y=frame.Volume // 1000, marker_color=colors, opacity=0.65,
        name="成交量", hovertemplate="%{x}<br>成交量 %{y:,.0f} 張<extra></extra>",
    ), row=2, col=1)
    fig.update_layout(
        template="plotly_white", showlegend=False, height=338, hovermode="x",
        xaxis_rangeslider_visible=False, margin=dict(l=5, r=5, t=8, b=8),
        font=dict(family="Inter, Microsoft JhengHei, sans-serif", size=12, color="#526781"),
        hoverlabel=dict(bgcolor="#132947", font_color="white"),
        paper_bgcolor="white", plot_bgcolor="white", bargap=0.32,
    )
    fig.update_yaxes(side="right", gridcolor="#e9eff5", zeroline=False, nticks=6)
    fig.update_yaxes(nticks=3, row=2, col=1)
    fig.update_xaxes(type="category", showgrid=False, showspikes=True, spikethickness=1,
                     spikemode="across", spikedash="dot", spikecolor="#69809a")
    step = max(1, len(dates) // 5)
    ticks = dates[::step][:5]
    fig.update_xaxes(tickmode="array", tickvals=ticks,
                     ticktext=[date[5:].replace("-", "/") for date in ticks], row=2, col=1)
    return fig


def signal_detail(data, pattern, watching, long_ma):
    last = data.iloc[-1]
    if "拉回支撐" in pattern:
        threshold = data.High.iloc[-2]
        status = "尚未高於" if watching else "已高於"
        note = (f"下個交易日收盤須高於今日高點 {last.High:,.2f} 元，並持續符合策略。"
                if watching else "本次回測從今日收盤價起算。")
        return (f"收盤 {last.Close:,.2f} 元{status}前日高點 {threshold:,.2f} 元。{note}")
    if "反彈遇壓" in pattern:
        return f"成交量低於 20 期均量，收盤低於 MA{long_ma} 或與其持平，距離在 8% 以內。"
    high = "強勢創高" in pattern
    level = data.High.iloc[-21:-1].max() if high else data.Low.iloc[-21:-1].min()
    return f"收盤{'達到或高於' if high else '達到或低於'}前 20 期{'高' if high else '低'}點 {level:,.2f} 元，成交量達 20 期均量的 1.2 倍以上。"


@st.cache_data(max_entries=128, ttl=3600, show_spinner=False)
def replay(data, stock_id, strategy, pattern, min_vol, price, exclude, i18n):
    return calculate_screen_win_rate(data, stock_id, strategy, pattern, min_vol, price, exclude, i18n)


def show_history(stats, logs, unit, watching):
    total = stats["total_signals"] if stats else 0
    items = []
    for n in (5, 10, 20):
        count = stats[f"samples_{n}d"] if stats else 0
        rate = f"{stats[f'win_rate_{n}d']:.1f}%" if count else "—"
        note = (f"{count} 筆結算 · 平均 {stats[f'avg_ret_{n}d']:+.2f}%" if count else "尚無已結算樣本")
        items.append(f"<div>{n} {unit}勝率<b>{rate}</b><small>{note}</small></div>")
    st.html(f"""
    <div class="history-head"><h3>歷史勝率</h3><span>近一年 · 正式入選 {total} 次</span></div>
    <div class="rates">{''.join(items)}</div>""")
    if watching:
        st.caption("觀察期間不計入勝率，僅統計相同條件下過去正式入選的紀錄。")
    if logs is not None and not logs.empty:
        with st.expander("歷史入選與報酬明細"):
            st.dataframe(logs, hide_index=True)


def render_kline_chart(stock_id, strategy_name, stock_dict, stock_name_map, i18n,
                       entry_pattern, min_volume_sheets, price_range, exclude_emerging,
                       *, watching=False, recent=False):
    cfg = get_strategy_config(strategy_name)
    raw = stock_dict[stock_id]
    unit = "週" if cfg["timeframe"] == "W" else "日"
    data = process_timeframe_and_ma(raw, cfg["timeframe"], cfg["short_ma"], cfg["long_ma"])
    last = data.iloc[-1]
    change, tone = price_change(data.Close)
    name = stock_name_map.get(stock_id, "未命名")
    detail = signal_detail(data, entry_pattern, watching, cfg["long_ma"])
    with st.container(key="analysis"):
        st.html(signal_banner(name, stock_id, data, change, tone, entry_pattern, watching,
                              short="空" in strategy_name))
        st.html(f"""<div class="ohlc">
            <span>開 <b>{last.Open:,.2f}</b></span><span>高 <b>{last.High:,.2f}</b></span>
            <span>低 <b>{last.Low:,.2f}</b></span><span>成交量 <b>{last.Volume // 1000:,.0f} 張</b></span>
          </div>""")
        with st.container(key="chartbar"):
            legend, range_picker = st.columns([2.2, 1])
            with legend:
                st.html(f"""<div class="legend"><b>{unit} K</b>
                  <span style="--line:{FAST}">MA{cfg['short_ma']}　{last.MA_short:,.2f}</span>
                  <span style="--line:{SLOW}">MA{cfg['long_ma']}　{last.MA_long:,.2f}</span></div>""")
            with range_picker:
                periods = st.radio("顯示期數", [30, 60, 90], index=1,
                                   format_func=lambda n: f"{n}{unit}", horizontal=True,
                                   label_visibility="collapsed")
        fig = make_chart(data, cfg, periods, unit)
        if watching:
            fig.add_hline(y=last.High, row=1, col=1, line_dash="dot", line_color="#bf7416",
                          annotation_text=f"轉強門檻 {last.High:,.2f}", annotation_position="bottom left",
                          annotation_bgcolor="#fff2d5", annotation_font_color="#874c00")
        st.plotly_chart(fig, theme=None, use_container_width=True,
                        config={"displaylogo": False, "scrollZoom": False, "displayModeBar": "hover"})
        cross = "黃金交叉" if "多" in strategy_name else "死亡交叉"
        timing = "近 3 個交易日" if recent else ""
        volume = f"{last.Volume / last.Vol_MA20:.2f} 倍" if last.Vol_MA20 > 0 else "—"
        with st.expander("入選條件與量價細節"):
            st.write(detail)
            st.caption(f"{timing}{cross}　·　{unit}漲跌 {change}　·　量為 20 期均量的 {volume}")
    with st.container(key="history"):
        with st.spinner("正在回算近一年正式入選紀錄…"):
            stats, logs = replay(raw, stock_id, strategy_name, entry_pattern, min_volume_sheets,
                                 price_range, exclude_emerging, i18n)
        show_history(stats, logs, unit, watching)
