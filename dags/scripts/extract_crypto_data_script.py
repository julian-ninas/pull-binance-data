"""Pull 5-minute candles (klines) for every trading EUR pair on Binance and
append the new ones to Postgres.

All timestamps are UTC (stored as naive `timestamp` columns).
Credentials/hosts come from environment variables (see `env_template`).
"""
import datetime
import logging
import os
import time

import pandas as pd
from binance.client import Client
from sqlalchemy import create_engine, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import URL

from scripts.create_crypto_table import create_table_query

log = logging.getLogger(__name__)

TABLE = 'crypto_prices'
SCHEMA = 'public'
QUOTE_ASSET = os.getenv('QUOTE_ASSET', 'EUR')
INTERVAL = '5m'
INTERVAL_MS = 5 * 60 * 1000
KLINES_PER_REQUEST = 1000  # Binance maximum
REQUEST_PAUSE_S = float(os.getenv('BINANCE_REQUEST_PAUSE_S', '0.05'))
INITIAL_LOOKBACK_HOURS = int(os.getenv('INITIAL_LOOKBACK_HOURS', '24'))
MAX_RETRIES = 4

KLINE_COLUMNS = ['open_time', 'open', 'high', 'low', 'close', 'volume', 'close_time',
                 'quote_av', 'trades', 'tb_base_av', 'tb_quote_av', 'ignore']
FLOAT_COLUMNS = ['open', 'high', 'low', 'close', 'volume', 'quote_av', 'tb_base_av', 'tb_quote_av']


def get_client():
    """Create the Binance client lazily (it calls the API on creation, so it must
    not happen while Airflow merely parses the DAG file).

    Public market data needs no API keys; empty values are treated as "no keys".
    """
    return Client(api_key=os.getenv('BINANCE_API_KEY') or None,
                  api_secret=os.getenv('BINANCE_API_SECRET') or None,
                  requests_params={'timeout': 30})


def get_engine():
    """SQLAlchemy engine for the crypto database.

    Uses CON_STRING if set, otherwise builds the URL from the CRYPTO_DB_* variables
    (this also handles special characters in the password).
    """
    con_string = os.getenv('CON_STRING')
    if con_string:
        return create_engine(con_string, pool_pre_ping=True)
    url = URL.create('postgresql+psycopg2',
                     username=os.environ['CRYPTO_DB_USER'],
                     password=os.environ['CRYPTO_DB_PASSWORD'],
                     host=os.getenv('CRYPTO_DB_HOST', 'postgresdb'),
                     port=int(os.getenv('CRYPTO_DB_PORT', '5432')),
                     database=os.environ['CRYPTO_DB_NAME'])
    return create_engine(url, pool_pre_ping=True)


def ensure_table(engine):
    with engine.begin() as con:
        con.execute(text(create_table_query))


def call_with_retries(fn, *args, **kwargs):
    """Retry transient Binance/network failures with exponential backoff."""
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # python-binance raises several request/API errors
            last_error = exc
            if attempt == MAX_RETRIES:
                break
            wait_s = 2 ** (attempt - 1)
            log.warning('Binance call failed (%s/%s): %s; retrying in %ss',
                        attempt, MAX_RETRIES, exc, wait_s)
            time.sleep(wait_s)
    raise last_error


def get_binance_symbols(client):
    """All quote-asset pairs that are currently trading (delisted/halted ones return nothing)."""
    info = call_with_retries(client.get_exchange_info)
    return sorted(s['symbol'] for s in info['symbols']
                  if s['quoteAsset'] == QUOTE_ASSET and s['status'] == 'TRADING')


def close_time_to_next_open_ms(last_close):
    """close_time is stored truncated to the second (e.g. 12:04:59), so +1s is the next open."""
    last_close_ms = int(last_close.replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)
    return last_close_ms + 1000


def get_symbol_start_ms(engine, symbols, now_ms):
    """First candle to fetch for each symbol.

    A global max(close_time) would skip a pair that lagged behind the others.
    New pairs, and an empty table, start INITIAL_LOOKBACK_HOURS back.
    """
    default_start = now_ms - INITIAL_LOOKBACK_HOURS * 60 * 60 * 1000
    starts = {symbol: default_start for symbol in symbols}
    with engine.connect() as con:
        rows = con.execute(text(
            f'select crypto, max(close_time) from {SCHEMA}.{TABLE} group by crypto'
        ))
        for crypto, last_close in rows:
            if crypto in starts and last_close is not None:
                starts[crypto] = close_time_to_next_open_ms(last_close)
    missing = [symbol for symbol, start in starts.items() if start == default_start]
    if missing and len(missing) == len(symbols):
        log.info('No previous records found, starting %s hours back', INITIAL_LOOKBACK_HOURS)
    elif missing:
        log.info('No history yet for %s; starting those %s hours back',
                 ', '.join(missing), INITIAL_LOOKBACK_HOURS)
    return starts


def get_end_ms(now_ms):
    """Last millisecond before the current (still open) candle, so only closed candles are stored."""
    return (now_ms // INTERVAL_MS) * INTERVAL_MS - 1


def fetch_klines(client, symbol, start_ms, end_ms):
    """All candles of one symbol with open time in [start_ms, end_ms], paginated."""
    rows = []
    cursor = start_ms
    while cursor <= end_ms:
        batch = call_with_retries(
            client.get_klines,
            symbol=symbol,
            interval=INTERVAL,
            startTime=cursor,
            endTime=end_ms,
            limit=KLINES_PER_REQUEST,
        )
        if REQUEST_PAUSE_S:
            time.sleep(REQUEST_PAUSE_S)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < KLINES_PER_REQUEST:
            break
        cursor = batch[-1][0] + INTERVAL_MS
    return rows


def pull_data(engine, client=None):
    client = client or get_client()
    now_ms = call_with_retries(client.get_server_time)['serverTime']
    end_ms = get_end_ms(now_ms)
    symbols = get_binance_symbols(client)
    starts = get_symbol_start_ms(engine, symbols, now_ms)

    frames = []
    failures = []
    for symbol in symbols:
        start_ms = starts[symbol]
        if start_ms > end_ms:
            continue
        try:
            klines = fetch_klines(client, symbol, start_ms, end_ms)
        except Exception as exc:
            log.exception('Failed to fetch %s', symbol)
            failures.append(f'{symbol}: {exc}')
            continue
        if klines:
            df = pd.DataFrame(klines, columns=KLINE_COLUMNS)
            df['crypto'] = symbol
            frames.append(df)

    if failures:
        raise RuntimeError('Failed to fetch candles for ' + '; '.join(failures))
    if not frames:
        log.info('Already up to date through %s', pd.to_datetime(end_ms, unit='ms'))
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def clean_data(data):
    """Drop the unused column, convert ms timestamps to UTC datetimes and fix dtypes."""
    if data.empty:
        return data
    data = data.drop(columns=['ignore'])
    data['open_time'] = pd.to_datetime(data['open_time'], unit='ms')
    data['close_time'] = pd.to_datetime(data['close_time'], unit='ms').dt.floor('s')
    data[FLOAT_COLUMNS] = data[FLOAT_COLUMNS].astype(float)
    data['trades'] = data['trades'].astype(int)
    return data


def _insert_ignore_duplicates(table, conn, keys, data_iter):
    """pandas `to_sql` insert method: INSERT ... ON CONFLICT DO NOTHING."""
    rows = [dict(zip(keys, row)) for row in data_iter]
    stmt = insert(table.table).values(rows).on_conflict_do_nothing(index_elements=['crypto', 'open_time'])
    conn.execute(stmt)


def load_to_postgres():
    engine = get_engine()
    ensure_table(engine)
    data = clean_data(pull_data(engine))
    if data.empty:
        return
    # chunksize keeps each statement under Postgres' 65,535 bind-parameter limit
    data.to_sql(TABLE, con=engine, schema=SCHEMA, if_exists='append', index=False,
                method=_insert_ignore_duplicates, chunksize=2000)
    log.info('Loaded %d candles for %d symbols (%s -> %s)', len(data), data['crypto'].nunique(),
             data['open_time'].min(), data['open_time'].max())
