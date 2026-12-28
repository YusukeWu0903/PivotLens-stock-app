"""Trading-day boundaries for scans, diagnostics and historical entries."""

import pandas as pd
import pytest

from src.config_manager import I18N, get_strategy_config, get_strategy_names
from src.diagnostics import diagnose_stock
from src.strategies import calculate_screen_win_rate, evaluate_stock
from tests.test_screening import confirmed_history, make_trend


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("age", [0, 1, 3, 4, 10, 11])
def test_cross_age_uses_sessions_across_weekends_and_holidays(direction, age):
    data = make_trend(direction, future_bars=7).iloc[:86 + age].copy()
    friday = pd.Timestamp("2026-01-16")
    before = pd.bdate_range(end=friday, periods=86)
    # One Monday bar, then a gap with no bars before trading resumes.
    after = pd.DatetimeIndex(["2026-01-19"]).append(pd.bdate_range("2026-02-02", periods=10))
    data.index = before.append(after[:age])
    strategy = get_strategy_names(direction < 0)[0]
    trace = {}
    row = evaluate_stock("2330", data, strategy, get_strategy_config(strategy), trace=trace)
    assert trace["last_cross"] == friday
    assert trace["cross_age"] == age
    assert (row is not None) == (age <= 10)
    if row is not None:
        assert row["Is_New"] == (age <= 3)


def test_weekly_cross_uses_actual_last_daily_bar_even_if_friday_is_missing():
    dates = pd.bdate_range("2024-01-01", periods=62 * 5 + 4)
    dates = dates.append(pd.bdate_range(dates[-1] + pd.Timedelta(days=11), periods=2))
    close = pd.Series([100.] * 310 + [99.] * 4 + [98.] * 2, index=dates)
    data = pd.DataFrame(dict(Open=close, High=close + 1, Low=close - 1, Close=close, Volume=1000000))
    strategy = get_strategy_names(True)[-1]
    cfg = get_strategy_config(strategy)
    assert cfg["timeframe"] == "W"
    for count in (0, 1, 2):
        trace = {}
        evaluate_stock("2330", data.iloc[:314+count], strategy, cfg, trace=trace)
        assert trace["last_cross"] == dates[313]
        assert trace["last_cross"].weekday() == 3
        assert trace["cross_age"] == count


def test_long_holiday_does_not_remove_an_entry_from_diagnosis_or_replay():
    data = confirmed_history()
    data.index = data.index[:86].append(data.index[86:] + pd.Timedelta(days=14))
    strategy = get_strategy_names()[0]
    filters = ("拉回支撐 (轉強確認)", 1000, "高價股(100元以上)", True)
    report = diagnose_stock("2330", {"2330": data.iloc[:89]}, data.index[88], strategy, *filters)
    assert report.status == "正式入選"
    assert any("距行情日 3 個交易日" in check[2] for check in report.checks)
    stats, logs = calculate_screen_win_rate(data, "2330", strategy, *filters, I18N["ZH"])
    assert stats["total_signals"] == 1
    assert logs.iloc[0][I18N["ZH"]["log_entry_date"]] == data.index[88].strftime("%Y-%m-%d")
    assert logs.iloc[0]["10日後結算日"] == data.index[98].strftime("%Y-%m-%d")
