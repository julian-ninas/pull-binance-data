# Docker Makefile
# Prefer Compose v2 (`docker compose`); fall back to the legacy `docker-compose` binary.
COMPOSE ?= $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

.PHONY: start down cleanup logs test

# The crypto database must come up first: Airflow joins its network.
start:
	$(COMPOSE) --env-file ./.env -f ./postgres-docker-compose.yaml up -d
	$(COMPOSE) --env-file ./.env -f ./airflow-docker-compose.yaml up -d --build

down:
	$(COMPOSE) --env-file ./.env -f ./airflow-docker-compose.yaml down --remove-orphans
	$(COMPOSE) --env-file ./.env -f ./postgres-docker-compose.yaml down --remove-orphans

# Also deletes volumes (all stored prices!) and images.
cleanup:
	$(COMPOSE) --env-file ./.env -f ./airflow-docker-compose.yaml down --volumes --rmi all
	$(COMPOSE) --env-file ./.env -f ./postgres-docker-compose.yaml down --volumes --rmi all

logs:
	$(COMPOSE) --env-file ./.env -f ./airflow-docker-compose.yaml logs -f scheduler

test:
	docker exec airflow-scheduler bash -lc 'pip install -q pytest && PYTHONPATH=/opt/airflow/dags python -m pytest -q /opt/airflow/tests'
