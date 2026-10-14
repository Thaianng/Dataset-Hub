.PHONY: help setup doctor up down build deploy image-drift logs smoke status register-local-dataset bootstrap-nifi upload purge-landing apply-lifecycle

ENV_FILE ?= $(CURDIR)/.env
PYTHON := .venv/bin/python
export PYTHONPATH := $(CURDIR)/cvat/cvat/apps/dataset_hub
export HUB_ENV_FILE := $(abspath $(ENV_FILE))
CVAT_COMPOSE := docker compose --env-file $(ENV_FILE) -f cvat/docker-compose.yml -f cvat/hub-infra/compose.yml
HUB_RUNTIME := python3 cvat/hub-infra/runtime.py --env-file $(ENV_FILE)
HUB_RUN := $(HUB_RUNTIME) run

help:
	@echo "First install: make setup; edit .env; make deploy"
	@echo "Daily use: make up | make deploy | make doctor | make status | make logs | make down"

setup:
	@$(HUB_RUNTIME) setup

doctor:
	@$(HUB_RUNTIME) doctor

up: setup
	$(CVAT_COMPOSE) up -d --wait
	@$(HUB_RUNTIME) admin
	@$(HUB_RUNTIME) ingest
	@$(HUB_RUNTIME) health

build: doctor
	$(CVAT_COMPOSE) build

# Recreate every server/worker whose shared image changed.
deploy: build
	$(MAKE) up
	$(MAKE) image-drift

image-drift:
	@set -eu; containers=$$($(CVAT_COMPOSE) ps -q); \
	[ -n "$$containers" ] || { echo "No running containers; run make up first" >&2; exit 1; }; \
	stale=0; for c in $$containers; do \
	  name=$$(docker inspect -f '{{.Name}}' $$c | tr -d /); \
	  running=$$(docker inspect -f '{{.Image}}' $$c); \
	  tagged=$$(docker image inspect -f '{{.Id}}' $$(docker inspect -f '{{.Config.Image}}' $$c)); \
	  if [ "$$running" != "$$tagged" ]; then echo "STALE $$name"; stale=1; fi; \
	done; [ $$stale -eq 0 ] && echo "All containers run their current image"; exit $$stale

down:
	$(CVAT_COMPOSE) down

logs:
	$(CVAT_COMPOSE) logs -f cvat_server cvat_ui

register-local-dataset:
	@$(HUB_RUN) bash -euc '$(PYTHON) -m dataset_hub_tools.register_dataset --dataset-id 00000000-0000-4000-8000-000000000001 --slug local/development --pretty-name "Local Development" --api-url http://127.0.0.1:8001 --api-key "$$ADMIN_API_KEY" --max-attempts 5'

bootstrap-nifi:
	@$(HUB_RUN) bash -euc '$(PYTHON) -m dataset_hub_tools.bootstrap_nifi --url https://127.0.0.1:8443/nifi-api --username "$$NIFI_USERNAME" --password "$$NIFI_PASSWORD" --s3-access-key "$$S3_ACCESS_KEY_ID" --s3-secret-key "$$S3_SECRET_ACCESS_KEY" --s3-bucket "$$S3_BUCKET" --s3-key-prefix "$$S3_KEY_PREFIX" --s3-endpoint "$$S3_INTERNAL_ENDPOINT" --internal-service-key "$$INTERNAL_SERVICE_KEY" --api-key "$$ADMIN_API_KEY" --max-attempts 5'

smoke:
	@$(HUB_RUN) $(PYTHON) -m dataset_hub_tools.smoke_and_benchmark

upload:
	@$(HUB_RUN) $(PYTHON) -m dataset_hub_tools.upload_images $(UPLOAD_ARGS)

# Bucket lifecycle remains an explicit operator action.
apply-lifecycle:
	@$(HUB_RUN) python3 -m infra.viettel.apply_lifecycle $(LIFECYCLE_ARGS)

purge-landing:
	@$(HUB_RUN) $(PYTHON) -m dataset_hub_tools.purge_landing $(PURGE_ARGS)

status:
	$(CVAT_COMPOSE) ps
