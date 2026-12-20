import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator

from scripts.extract_crypto_data_script import load_to_postgres

default_args = {
    'owner': 'airflow',
    'start_date': datetime.datetime(2023, 6, 7),
    'retries': 2,
    'retry_delay': datetime.timedelta(minutes=1),
}

dag = DAG(
    'crypto_etl',
    default_args=default_args,
    schedule='*/5 * * * *',
    catchup=False,
    max_active_runs=1,                              # never two overlapping pulls
    dagrun_timeout=datetime.timedelta(minutes=20),  # catch-up after downtime can take longer than one slot
)

# Creates the table if needed, pulls the new 5-minute candles and appends them.
extract_load = PythonOperator(
    task_id='extract_load_postgres',
    python_callable=load_to_postgres,
    dag=dag,
)
