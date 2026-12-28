from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.config_manager import get_strategy_names
from src.diagnostics import diagnose_stock
from tests.test_screening import confirmed_history, make_trend


def report_for(data, pattern="拉回支撐", minimum=1000, high=True, short=False):
    return diagnose_stock(
        "2330", {"2330": data}, data.index[-1], get_strategy_names(short)[0],
        pattern, minimum, "高價股(100元以上)" if high else "低價股(100元以下)", True,
    )


@pytest.mark.parametrize("length,status,event", [
    (86, "未入選", "帶量突破"),
    (87, "觀察中", "量縮拉回"),
    (88, "觀察中", ""),
    (89, "正式入選", "轉強確認"),
    (90, "未入選", ""),
])
def test_report_follows_pullback_order(length, status, event):
    report = report_for(confirmed_history().iloc[:length])
    assert report.status == status
    assert report.events[-1]["事件"] == event
    if length == 88:
        assert report.events[-1]["收盤"] == report.events[-1]["前日高點"]
        assert not report.checks[-1][1]
    if length == 90:
        assert "先前已轉強" in report.checks[-3][2]


def test_failed_base_gates_do_not_hide_pool_failures():
    report = report_for(make_trend(-1), minimum=5000)
    failures = {name for name, ok, _, _ in report.checks if ok is not None and not ok}
    assert {"黃金交叉", "均線排列", "長均線方向", "20 日均量", "股價區間"} <= failures
    assert report.checks[-1][1] is None


@pytest.mark.parametrize("short,pattern,volume", [
    (False, "強勢創高", 1300000), (True, "弱勢破底", 1300000), (True, "反彈遇壓", 800000),
])
def test_other_patterns_use_their_own_gates(short, pattern, volume):
    report = report_for(make_trend(-1 if short else 1, volume=volume), pattern, 0, not short, short)
    assert report.status == "正式入選"
    assert all(ok for _, ok, _, _ in report.checks)
    assert not report.events


def test_query_from_app_can_change_filters_and_exit(monkeypatch):
    history = confirmed_history().iloc[:89]
    watch = history.iloc[:88].copy()
    watch.index = history.index[-88:]
    market = pd.concat([history.assign(Stock_ID="2330"), watch.assign(Stock_ID="2317"),
                        history.iloc[:-1].assign(Stock_ID="1101"),
                        history.tail(10).assign(Stock_ID="1102")]).reset_index()
    monkeypatch.setattr(pd, "read_parquet", lambda *_a, **_kw: market.copy())
    st.cache_data.clear()
    try:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=30)
        for sid, expected in [("23x", "格式不符"), ("0000", "查無行情"), ("1101", "行情未更新"),
                              ("1102", "資料不足"), ("2317", "觀察中"), (" 2330 ", "正式入選")]:
            app.text_input(key="diagnosis_id").set_value(sid).run(timeout=30)
            assert not app.exception
            assert any(expected in item.value for item in app.warning) or any(
                f">{expected}</strong>" in block.proto.body for block in app.get("html"))
        app.selectbox[2].select("低價股(100元以下)").run(timeout=30)
        assert any("未通過　股價區間" in b.proto.body for b in app.get("html"))
        app.button[0].click().run(timeout=30)
        assert app.text_input(key="diagnosis_id").value == ""
        assert not app.exception
    finally:
        st.cache_data.clear()
