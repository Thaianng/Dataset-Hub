-- postgres:17 image chỉ tạo 1 DB qua POSTGRES_DB (dataset_hub_storage). Script
-- này chạy 1 lần lúc container khởi tạo lần đầu (docker-entrypoint-initdb.d,
-- bỏ qua nếu volume postgres-data đã có dữ liệu) để tạo thêm 2 DB dùng chung
-- cùng 1 Postgres instance: keycloak (IdP tự deploy) và labelstudio (module
-- gán nhãn tự deploy) — cả hai đều là metadata nhỏ, không đáng thêm container
-- Postgres riêng, xem compose.yaml.
--
-- LƯU Ý cho môi trường ĐÃ CHẠY TRƯỚC KHI có file này: volume postgres-data
-- đã có dữ liệu nên script KHÔNG tự chạy. Tạo tay 1 lần, KHÔNG xoá volume
-- (mất dữ liệu dataset thật):
--   docker compose exec -T postgres psql -U dataset_hub -d dataset_hub_storage \
--     -c 'CREATE DATABASE keycloak;' -c 'CREATE DATABASE labelstudio;'
CREATE DATABASE keycloak;
CREATE DATABASE labelstudio;
