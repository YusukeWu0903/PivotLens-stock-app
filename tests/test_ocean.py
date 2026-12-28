"""Visuals reflect the mode without adding new trading states."""
import base64
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.landscape import scene, state_guide
from tests.test_screening import make_trend


@pytest.mark.parametrize("state", ["empty", "miss", "watch", "formal"])
def test_illustrations_are_paired_and_self_contained(state):
    sea = scene(state, True)
    assert scene(state) != sea
    assert state_guide(True).count(sea) == 1
    assert sea not in state_guide(False)
    svg = ElementTree.fromstring(base64.b64decode(sea.split("base64,")[1].split('"')[0]))
    assert svg.get("viewBox") == "0 0 430 180"
    assert not any("href" in attr for node in svg.iter() for attr in node.attrib)


def test_short_and_long_rerun_without_stale_illustrations(monkeypatch):
    data = make_trend(-1)
    data[["Open", "High", "Low", "Close"]] += 60
    data["Volume"] *= 2
    market = data.assign(Stock_ID="4904").rename_axis("Date").reset_index()
    monkeypatch.setattr(pd, "read_parquet", lambda *a, **kw: market.copy())
    st.cache_data.clear()
    try:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py")).run(timeout=30)

        def check(kind, state):
            assert not app.exception and not app.error
            body = "".join(item.proto.body for item in app.get("html"))
            assert f'class="brand {kind}-mode"' in body
            assert f'class="landscape {state} {kind}"' in body
            assert body.count('class="landscape ') == 1

        check("mountain", "empty")
        app.radio(key="trade_side").set_value("放空").run(timeout=30)
        check("ocean", "formal")
        assert app.radio(key="selected_stock").value == "4904"
        assert all(widget.key != "pool" for widget in app.radio)
        app.text_input(key="diagnosis_id").set_value("4904").run(timeout=30)
        check("ocean", "formal")
        app.radio(key="trade_side").set_value("做多").run(timeout=30)
        check("mountain", "miss")
        app.radio(key="trade_side").set_value("放空").run(timeout=30)
        check("ocean", "formal")
        app.selectbox[1].select("弱勢破底 (帶量下殺)").run(timeout=30)
        check("ocean", "miss")
        app.button[0].click().run(timeout=30)
        check("ocean", "empty")
    finally:
        st.cache_data.clear()
