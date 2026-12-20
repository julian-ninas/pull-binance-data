# pull-binance-data
A project to pull and keep up to date historical cryptocurrency prices from Binance.<br />
It consists of a dockerized Airflow application and a Postgres database.<br />
<br />
Every five minutes an Airflow DAG (`crypto_etl`) pulls the newly closed 5-minute candles of every EUR pair that is currently trading on Binance and appends them to the `public.crypto_prices` table. Timestamps are UTC.

# Prerequisites
* Docker with Docker Compose
* `make`

No local Python installation is needed: the Python dependencies are installed inside the Airflow image (see `requirements.txt` and `airflow-dockerfile`).

# Usage
1. Create the config file and fill in the values (at least change the passwords):
   ```
   cp env_template .env
   ```
   Binance API keys are optional: the public market data used here works without them.
2. Start everything:
   ```
   make start
   ```
   The crypto database starts first, then Airflow (the first start builds the image and takes a few minutes).
3. Open the services (all bound to `localhost` only):

   | Service | URL | Login |
   |---|---|---|
   | Airflow | http://localhost:8080 | `_AIRFLOW_WWW_USER_USERNAME` / `_AIRFLOW_WWW_USER_PASSWORD` from `.env` |
   | pgAdmin | http://localhost:5050 | `PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD` from `.env` |
   | Crypto database | `localhost:5432` | `CRYPTO_DB_USER` / `CRYPTO_DB_PASSWORD`, database `CRYPTO_DB_NAME` |

   The DAG starts on its own. The first run loads `INITIAL_LOOKBACK_HOURS` (24 by default). Later runs load only what is new for each symbol, so a pair that lagged behind can catch up without skipping candles.
4. Check the data:
   ```
   docker exec postgres-db psql -U <CRYPTO_DB_USER> -d <CRYPTO_DB_NAME> \
     -c "select crypto, open_time, close, volume from public.crypto_prices order by open_time desc limit 5;"
   ```

# Other commands
* `make logs` follows the scheduler logs
* `make test` runs the unit tests inside the Airflow container
* `make down` stops everything (the stored prices are kept in Docker volumes)
* `make cleanup` stops everything and **deletes the volumes and images, including all stored prices**

# Notes
* `(crypto, open_time)` is the primary key and rows are inserted with `ON CONFLICT DO NOTHING`, so re-running a task never creates duplicates.
* If you have a `crypto_prices` table created by an older version of this project (no primary key), remove the duplicate rows and run `alter table public.crypto_prices add primary key (crypto, open_time);` before starting.
* The Airflow metadata database (`postgres` service, port 5434) is separate from the crypto database.
* Optional `.env` settings: `QUOTE_ASSET` (default `EUR`), `INITIAL_LOOKBACK_HOURS` (default `24`), `BINANCE_REQUEST_PAUSE_S` (default `0.05`).
