import datetime
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'dags'))

from scripts.extract_crypto_data_script import (  # noqa: E402
    INTERVAL_MS,
    clean_data,
    close_time_to_next_open_ms,
    fetch_klines,
    get_end_ms,
)


def test_get_end_ms_excludes_the_open_candle():
    # 12:07:30 UTC is inside the 12:05-12:10 candle, so the last closed candle ends at 12:04:59.999
    now = datetime.datetime(2026, 12, 20, 12, 7, 30, tzinfo=datetime.timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    end_ms = get_end_ms(now_ms)
    end = datetime.datetime.fromtimestamp(end_ms / 1000, tz=datetime.timezone.utc)
    assert end == datetime.datetime(2026, 12, 20, 12, 4, 59, 999000, tzinfo=datetime.timezone.utc)


def test_close_time_to_next_open_ms():
    last_close = datetime.datetime(2026, 12, 20, 12, 4, 59)
    nxt = close_time_to_next_open_ms(last_close)
    opened = datetime.datetime.fromtimestamp(nxt / 1000, tz=datetime.timezone.utc)
    assert opened == datetime.datetime(2026, 12, 20, 12, 5, 0, tzinfo=datetime.timezone.utc)


def test_clean_data_converts_types_and_drops_ignore():
    raw = pd.DataFrame([{
        'open_time': 1_767_000_000_000,
        'open': '1.1',
        'high': '1.2',
        'low': '1.0',
        'close': '1.15',
        'volume': '10',
        'close_time': 1_767_000_000_000 + INTERVAL_MS - 1,
        'quote_av': '11',
        'trades': '7',
        'tb_base_av': '4',
        'tb_quote_av': '5',
        'ignore': '0',
        'crypto': 'BTCEUR',
    }])
    cleaned = clean_data(raw)
    assert 'ignore' not in cleaned.columns
    assert cleaned.loc[0, 'close'] == 1.15
    assert cleaned.loc[0, 'trades'] == 7
    assert str(cleaned.loc[0, 'open_time']) == '2025-12-29 09:20:00'


def test_fetch_klines_paginates_until_the_end():
    start = 1_000_000
    candles = [[start + i * INTERVAL_MS] + [0] * 11 for i in range(1005)]

    class FakeClient:
        def get_klines(self, symbol, interval, startTime, endTime, limit):
            return [row for row in candles if startTime <= row[0] <= endTime][:limit]

    rows = fetch_klines(FakeClient(), 'BTCEUR', start, candles[-1][0])
    assert len(rows) == 1005
    assert rows[0][0] == start
    assert rows[-1][0] == candles[-1][0]
