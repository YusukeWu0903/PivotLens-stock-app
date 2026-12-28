"""Render the active screen's explanation, separately from the selected list row."""

from html import escape

import pandas as pd
import streamlit as st

from src.landscape import signal_banner, banner
from src.charts import price_change
from src.diagnostics import diagnose_stock
from src.strategies import filter_pool


def reset_lookup():
    st.session_state.diagnosis_id = ""


def show_funnel(raw, filters, formal, watch, updated):
    pattern, minimum, price, exclude = filters
    liquid = raw[raw["20日均量(張)"] >= minimum] if not raw.empty else raw
    pool = filter_pool(raw, minimum, price, exclude)
    steps = [("行情已更新", updated), ("通過均線條件", len(raw)), ("通過均量條件", len(liquid)), ("符合股價與市場", len(pool))]
    if "拉回支撐" in pattern:
        steps.append(("觀察中", len(watch)))
    steps.append(("正式入選", len(formal)))
    rows = "".join(f'<div><span>{label}</span><b>{count:,} 檔</b><i style="width:{100*count/max(updated,1):.3f}%"></i></div>' for label, count in steps)
    st.html(f'<div class="funnel"><h3>本次篩選</h3>{rows}</div>')


def show_diagnosis(sid, name, stocks, market_day, strategy, filters, formal, watch):
    report = diagnose_stock(sid, stocks, market_day, strategy, *filters)
    valid = report.status != "格式不符"
    title = f"{escape(name)}　{escape(sid)}" if valid else "個股入選診斷"
    if report.message:
        st.subheader(title, anchor=False)
        st.warning(f"{report.status}。{report.message}")
        return

    # Detect any disagreement with the displayed snapshot instead of inventing a reason.
    listed = not formal.empty and sid in formal["股票代號"].values
    pending = not watch.empty and sid in watch["股票代號"].values
    expected = "正式入選" if listed else "觀察中" if pending else "未入選"
    if report.status != expected:
        st.error("個股判定和本次市場名單不一致，請重新整理資料後再查詢。")
        return
    failed = [label for label, ok, _, _ in report.checks if ok is not None and not ok]
    short = "空" in strategy
    data = stocks[sid]
    change, tone = price_change(data.Close)
    if listed or pending:
        st.html(signal_banner(name, sid, data, change, tone, filters[0], pending, short=short))
    else:
        reasons = escape(failed[0]) if failed else "型態條件"
        others = f"另有 {len(failed)-1} 項未通過" if len(failed)>1 else "展開條件查看細節"
        st.html(banner("miss", name, sid, data.Close.iloc[-1], change, tone,
                       f"未通過　{reasons}<small>{others}</small>", short=short))
        for label, ok, actual, criterion in report.checks:
            if ok is not None and not ok:
                st.html(f'<div class="reason"><b>{escape(label)}</b>　{escape(actual)}'
                        f'<small>條件　{escape(criterion)}</small></div>')
                break
    html = [f"""
        <div class="checklist"><div class="check-head"><span>檢查項目</span><span>實際數值</span><span>通過條件</span></div>"""]
    for label, ok, observed, rule in report.checks:
        if ok is None:
            state, tone = "待前一步", "waiting"
        elif ok:
            state, tone = "通過", "passed"
        else:
            state, tone = "未通過", "failed"
        html.append(f"""<div class="check-row">
          <div><b>{escape(label)}</b><small class="{tone}">{state}</small></div>
          <span>{escape(observed)}</span><span>{escape(rule)}</span></div>""")
    html.append("</div>")
    passed = sum(bool(ok) for _, ok, _, _ in report.checks)
    with st.expander(f"入選條件　{passed} / {len(report.checks)} 項通過", expanded=False):
        st.html("".join(html))
    if report.events:
        with st.expander("逐日核對突破、拉回與轉強"):
            st.caption("從 20 個交易日前到行情日，依時間先後判斷。量比為當日量除以含當日的 20 日均量。曾轉強或跌破長均線後，需重新出現突破。")
            st.dataframe(pd.DataFrame(report.events).iloc[::-1], hide_index=True)
    if "周K" in strategy:
        st.caption("週 K 交叉從該週最後一筆已知日線起算，按後續交易日計數。成交量門檻使用日線，型態量比使用週線。")
