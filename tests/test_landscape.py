import base64
from xml.etree import ElementTree
import pandas as pd
import pytest
from src.landscape import banner, signal_banner, scene

@pytest.mark.parametrize("state", ["empty", "miss", "watch", "formal"])
def test_state_art_is_valid_and_escaped(state):
    img = scene(state)
    svg = base64.b64decode(img.split("base64,")[1].split('"')[0])
    assert ElementTree.fromstring(svg).tag.endswith("svg")
    assert len({scene(s) for s in ("empty", "miss", "watch", "formal")}) == 4
    assert "<script>" not in banner(state, "<script>")


def test_threshold_uses_today_high_only_for_watching():
    data = pd.DataFrame({"Close": [206,204], "High": [211,210]})
    watch = signal_banner("原相", "3227", data, "-0.97%", "green", "拉回支撐", True)
    assert "210.00" in watch and "211.00" not in watch and "等待轉強" in watch
    data.loc[1, "Close"] = 212
    data.loc[1, "High"] = 213
    formal = signal_banner("原相", "3227", data, "+2.91%", "red", "拉回支撐", False)
    assert "211.00" in formal and "213.00" not in formal and "收盤轉強" in formal
    breakout = signal_banner("原相", "3227", data, "+2.91%", "red", "強勢創高", False)
    assert "強勢創高" in breakout and "量縮拉回" not in breakout
