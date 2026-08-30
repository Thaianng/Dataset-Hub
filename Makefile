.PHONY: up down logs smoke status register-local-dataset bootstrap-nifi bootstrap-keycloak bootstrap-labelstudio upload purge-landing apply-lifecycle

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

# Keycloak (IdP cho Label Studio, xem compose.yaml service `keycloak`). Đổi
# KEYCLOAK_CLIENT_SECRET và KEYCLOAK_SERVICE_PASSWORD trước khi dùng ngoài
# dev — export cùng KEYCLOAK_CLIENT_SECRET trong shell trước `docker compose
# up` để labelstudio service (compose.yaml) nhận đúng giá trị này.
KEYCLOAK_ADMIN_PASSWORD  := dev-password
KEYCLOAK_CLIENT_SECRET   := dev-labelstudio-client-secret
KEYCLOAK_SERVICE_PASSWORD := dev-service-password

up:
	docker compose up -d --build --wait
	$(MAKE) register-local-dataset
	$(MAKE) bootstrap-nifi

down:
	docker compose down

logs:
	docker compose logs -f storage-api postgres nifi

register-local-dataset:
	python3 -m scripts.register_dataset \
		--dataset-id 00000000-0000-4000-8000-000000000001 \
		--slug local/development \
		--pretty-name "Local Development" \
		--api-url http://127.0.0.1:8001 \
		--api-key $(ADMIN_API_KEY) \
		--max-attempts 5

bootstrap-nifi:
	python3 -m scripts.bootstrap_nifi \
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

# Tạo user service mà AUTO_LOGIN_ENABLED dùng (idempotent). Bắt buộc chạy 1
# lần sau khi dựng Label Studio lần đầu — không có user này thì mọi request
# vào UI đều không có ai đăng nhập. Chạy trong container vì cần Django ORM.
bootstrap-labelstudio:
	docker compose exec -T labelstudio \
		python3 /label-studio/label_studio/manage.py bootstrap_service_user

# Chỉ cần khi bật lại SSO (AUTO_LOGIN_ENABLED=false trong compose.yaml).
bootstrap-keycloak:
	python3 -m scripts.bootstrap_keycloak \
		--keycloak-url http://127.0.0.1:8080 \
		--admin-username admin \
		--admin-password $(KEYCLOAK_ADMIN_PASSWORD) \
		--client-secret $(KEYCLOAK_CLIENT_SECRET) \
		--labelstudio-url http://127.0.0.1:8085 \
		--service-password $(KEYCLOAK_SERVICE_PASSWORD) \
		--max-attempts 30

smoke:
	STORAGE_API_KEY=$(ADMIN_API_KEY) INTERNAL_SERVICE_KEY=$(INTERNAL_SERVICE_KEY) python3 scripts/smoke_and_benchmark.py

upload:
	python3 -m scripts.upload_images $(UPLOAD_ARGS)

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
	python3 -m scripts.purge_landing $(PURGE_ARGS)

status:
	docker compose ps
