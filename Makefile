.PHONY: up down build deploy image-drift logs smoke status register-local-dataset bootstrap-nifi upload purge-landing apply-lifecycle

# Hardcode theo yêu cầu — secret THẬT, có quyền ghi vào bucket dùng chung với
# hệ khác (Gitea backup, Loki...). Đừng commit file này lên remote công khai.
S3_ACCESS_KEY  := 1LSIG52SMQO9M6Q0KWGB
S3_SECRET_KEY  := OhxIJyCsLJO647jGcqQvyWAqz4SBwXiBAq4cbaSm
S3_BUCKET      := vtsai-datalake
S3_KEY_PREFIX  := dataset-hub
S3_ENDPOINT    := https://os-north-1.viettelcloud.vn
S3_REGION      := us-east-1

# Secret dev cho auth (xem compose.yaml — cùng giá trị INTERNAL_SERVICE_KEY/
# BOOTSTRAP_ADMIN_API_KEY_HASH_HEX). ADMIN_API_KEY là raw key ứng với hash đó,
# KHÔNG lưu ở đâu khác trong repo ngoài chỗ này — đổi 1 trong 2 mà không đổi
# chỗ kia sẽ làm NiFi/register-local-dataset bị 401.
INTERNAL_SERVICE_KEY := bhJ4WAoab-IzfbzD6KOAvz7YQmLSKqwuNrIhCKnfU9k
ADMIN_API_KEY         := dh_admin_DyYAdc8H_hl8-m7dCId4CLPfddzrnZtMzYzTwxnvM1I

PYTHON := .venv/bin/python
export PYTHONPATH := $(CURDIR)/cvat/cvat/apps/dataset_hub

CVAT_COMPOSE := docker compose --env-file .state/cvat.env -f cvat/docker-compose.yml -f cvat/docker-compose.override.yml

up:
	$(CVAT_COMPOSE) up -d --wait

build:
	$(CVAT_COMPOSE) build

# Server và các worker CVAT dùng CHUNG tag dataset-hub-cvat-server:local. Build chỉ đổi tag;
# container chạy image cũ tới khi được recreate. `up --no-deps cvat_server` bỏ quên worker,
# nên luôn deploy bằng target này: `up` không nêu tên service thì compose tự recreate MỌI
# container có image đã đổi, rồi image-drift xác nhận không còn container nào lệch.
deploy: build
	$(CVAT_COMPOSE) up -d --wait
	$(MAKE) image-drift

image-drift:
	@stale=0; for c in $$($(CVAT_COMPOSE) ps -q); do \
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
	$(PYTHON) -m dataset_hub_tools.register_dataset \
		--dataset-id 00000000-0000-4000-8000-000000000001 \
		--slug local/development \
		--pretty-name "Local Development" \
		--api-url http://127.0.0.1:8001 \
		--api-key $(ADMIN_API_KEY) \
		--max-attempts 5

bootstrap-nifi:
	$(PYTHON) -m dataset_hub_tools.bootstrap_nifi \
		--url https://127.0.0.1:8443/nifi-api \
		--username dataset-hub \
		--password dataset-hub-dev-password \
		--s3-access-key $(S3_ACCESS_KEY) \
		--s3-secret-key $(S3_SECRET_KEY) \
		--s3-bucket $(S3_BUCKET) \
		--s3-key-prefix $(S3_KEY_PREFIX) \
		--s3-endpoint $(S3_ENDPOINT) \
		--internal-service-key $(INTERNAL_SERVICE_KEY) \
		--api-key $(ADMIN_API_KEY) \
		--max-attempts 5

smoke:
	STORAGE_API_KEY=$(ADMIN_API_KEY) INTERNAL_SERVICE_KEY=$(INTERNAL_SERVICE_KEY) $(PYTHON) -m dataset_hub_tools.smoke_and_benchmark

upload:
	$(PYTHON) -m dataset_hub_tools.upload_images $(UPLOAD_ARGS)

# Chạy tay, không tự động — vtsai-datalake là bucket dùng chung, xem
# infra/viettel/apply_lifecycle.py. Không --apply thì chỉ in ra để xem trước.
apply-lifecycle:
	S3_PUBLIC_ENDPOINT=$(S3_ENDPOINT) \
	S3_BUCKET=$(S3_BUCKET) \
	S3_KEY_PREFIX=$(S3_KEY_PREFIX) \
	S3_REGION=$(S3_REGION) \
	S3_ACCESS_KEY_ID=$(S3_ACCESS_KEY) \
	S3_SECRET_ACCESS_KEY=$(S3_SECRET_KEY) \
	python3 -m infra.viettel.apply_lifecycle $(LIFECYCLE_ARGS)

purge-landing:
	S3_PUBLIC_ENDPOINT=$(S3_ENDPOINT) \
	S3_BUCKET=$(S3_BUCKET) \
	S3_KEY_PREFIX=$(S3_KEY_PREFIX) \
	S3_REGION=$(S3_REGION) \
	S3_ACCESS_KEY_ID=$(S3_ACCESS_KEY) \
	S3_SECRET_ACCESS_KEY=$(S3_SECRET_KEY) \
	$(PYTHON) -m dataset_hub_tools.purge_landing $(PURGE_ARGS)

status:
	$(CVAT_COMPOSE) ps
