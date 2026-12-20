"""DDL for the table that stores the 5-minute candles."""

# The primary key makes the load idempotent: re-running a task (or two
# overlapping runs) can never insert the same candle twice.
create_table_query = '''
create table if not exists public.crypto_prices (
    crypto      varchar   not null,
    open_time   timestamp not null,
    open        float,
    high        float,
    low         float,
    close       float,
    volume      float,
    close_time  timestamp,
    quote_av    float,
    trades      int,
    tb_base_av  float,
    tb_quote_av float,
    primary key (crypto, open_time)
)
'''
