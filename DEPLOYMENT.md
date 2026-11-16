# Triển khai Dataset Hub

Tài liệu này dùng cho người cài mới hoặc vận hành Dataset Hub trên một máy chủ
Linux. UI được build trong CVAT; backend Hub chạy cùng backend CVAT. Sơ đồ thành
phần và hợp đồng tích hợp nằm trong [tài liệu kiến trúc](cvat/hub-infra/README.md).

## 1. Chuẩn bị máy chủ

- Docker Engine và Docker Compose **2.24.4 trở lên**. Compose phải hỗ trợ
  `!override` và `!reset` trong cấu hình của repo.
- Python **3.10 trở lên** và GNU Make để chạy công cụ vận hành. Không cần cài
  Node.js hay các thư viện backend lên host khi triển khai bằng Docker.
- Tài khoản vận hành có quyền sử dụng Docker socket.
- Một bucket S3 có sẵn và access key có quyền đọc/ghi đúng bucket/prefix.
- Kết nối từ máy chủ đến Docker registry, kho package và các dịch vụ bên ngoài
  đã cấu hình. Build lần đầu cần tải image và dependency.

Kiểm tra các công cụ:

```bash
docker version
docker compose version
python3 --version
make --version
```

Web Hub không yêu cầu GPU trên máy chạy web. Training và phục vụ model sử dụng
máy/cụm được cấu hình riêng qua Coder, IVP hoặc custom endpoint.

Các cổng mặc định được công bố bởi stack:

| Cổng | Dịch vụ | Địa chỉ lắng nghe |
| --- | --- | --- |
| 8086 | UI Hub/CVAT và API qua Traefik | `0.0.0.0` |
| 8001 | Gateway API tương thích | `127.0.0.1` |
| 5432 | PostgreSQL dùng chung | `0.0.0.0` |
| 8443 | NiFi | Theo Docker port publishing |
| 8096 | Traefik dashboard | `127.0.0.1` |

PostgreSQL có hai database riêng: `cvat` và `dataset_hub_storage`, cùng role
`dataset_hub`. Hub registry và Iceberg SQL catalog nằm trong database thứ hai;
ảnh, nhãn và các object của version nằm trên S3. Hai ứng dụng không dùng chung
một bảng dữ liệu.

## 2. Lấy source code

Chọn một trong hai repository:

```bash
git clone https://github.com/Thaianng/Dataset-Hub.git
cd Dataset-Hub
git switch main
```

Hoặc dùng Gitea:

```bash
git clone https://gitea.vts-ai.space/annt839/Dataset_Hub.git Dataset-Hub
cd Dataset-Hub
git switch main
```

Với repo private, cấu hình Git credential có quyền đọc repo trước khi clone.
Các lệnh bên dưới chạy từ thư mục gốc repo.

## 3. Tạo và điền cấu hình

```bash
make setup
```

Lần đầu, lệnh tạo `.env` từ `.env.example`, sinh các secret nội bộ và báo những
trường còn thiếu. Lệnh có thể kết thúc với lỗi yêu cầu điền S3/PII; lúc này
`.env` đã được tạo. Điền cấu hình rồi chạy lại `make setup`.

`.env` là file riêng tư, quyền `600`. Dùng trình soạn thảo để sửa; Makefile và
`runtime.py` tự đọc dotenv, không cần `source .env`.
Khi công cụ ghi lại cấu hình đã có, bản trước được lưu riêng dưới
`.state/backups/`.

Với cài đặt cũ còn `.state/cvat.env`, lần setup chuyển đổi đầu tiên nhập cấu hình
cũ và giữ tên volume NiFi. Cần cung cấp `ADMIN_API_KEY` hiện hữu đúng với hash
bootstrap; công cụ sẽ từ chối nếu key không khớp. Các lần chạy sau dùng `.env`.

### Cấu hình bắt buộc

| Biến | Cần điền |
| --- | --- |
| `CVAT_PUBLIC_URL` | Origin người dùng truy cập, ví dụ `https://hub.example.com`; không thêm `/datasets` hoặc query string |
| `CVAT_UI_PORT` | Cổng HTTP của web trên máy chủ; mặc định `8086` |
| `S3_INTERNAL_ENDPOINT` | Endpoint S3 mà backend/CVAT/NiFi truy cập được |
| `S3_PUBLIC_ENDPOINT` | Endpoint dùng cho các URL S3 được trả cho client |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Credential đọc/ghi bucket |
| `S3_BUCKET`, `S3_REGION` | Bucket có sẵn và region tương ứng |
| `S3_ADDRESSING_STYLE` | Kiểu truy cập bucket; mặc định `path` |
| `S3_KEY_PREFIX` | Prefix dành cho Hub; mặc định `dataset-hub` |
| `PII_SCAN_MODEL_URL`, `PII_SCAN_MODEL_TOKEN` | Endpoint và token của dịch vụ quét PII; công cụ setup hiện yêu cầu cả hai |

`make setup` tự sinh các giá trị còn trống như `ADMIN_PASSWORD`, `ADMIN_API_KEY`,
`HUB_POSTGRES_PASSWORD`, secret của session bridge và credential NiFi. Nó cũng
tạo `DATABASE_URL` khi chưa có. Với hệ thống đã có dữ liệu, giữ nguyên credential,
tên volume, bucket/prefix và liên kết database; không dùng secret mới thay cho
secret cũ để thử sửa lỗi đăng nhập.

`CVAT_CSRF_TRUSTED_ORIGINS` và `CORS_ALLOW_ORIGINS` có thể để trống để Compose
lấy `CVAT_PUBLIC_URL`. Nếu tự khai báo, CSRF dùng danh sách cách nhau bằng dấu
cách; CORS dùng danh sách cách nhau bằng dấu phẩy. `make setup` suy ra
`CVAT_FORWARDED_PROTO` từ scheme của URL.

Nếu Docker socket không phải đường dẫn mặc định, điền `CVAT_DOCKER_SOCKET`.
Trên môi trường Coder/Docker bên ngoài workspace, đường dẫn phải trỏ đến socket
thực sự có thể truy cập từ host đang chạy lệnh.

### Cấu hình theo chức năng

| Biến | Chức năng |
| --- | --- |
| `UPLOAD_TOKEN` | Gọi IVP để upload revision, triển khai và thử model; quyền thực tế phụ thuộc token |
| `CODER_URL`, `CODER_SESSION_TOKEN` | Kết nối workspace training và đọc trạng thái GPU |
| `INFER_ENDPOINTS` | Danh sách JSON các preset custom endpoint tương thích OpenAI |
| `INFER_CONCURRENCY` | Số yêu cầu infer đồng thời của luồng batch; mặc định `2`, tối đa `16` |
| `NIFI_WEB_PROXY_HOST` | Các host/port được NiFi chấp nhận khi truy cập qua proxy |

Ví dụ preset infer, lưu trong `.env`:

```dotenv
INFER_ENDPOINTS='[{"name":"Model demo","url":"https://model.example.com","model":"my-model"}]'
```

`url` là base URL của server; Hub nối đường dẫn `/v1/chat/completions`. API key
của preset, nếu có, nằm trong `.env`, không đưa vào source code. Mỗi preset có
thể thêm `api_key`, `task`, `prompt`, `max_tokens`; prompt là nội dung trực tiếp
hoặc tên template `html-layout`.

### Đăng nhập qua Keycloak, nếu sử dụng SSO

Mặc định `CVAT_KEYCLOAK_ENABLED=false`: đăng nhập bằng tài khoản và mật khẩu CVAT;
tạo tài khoản, đổi mật khẩu và đăng xuất không gọi Keycloak. Các liên kết SSO cũ
được giữ lại. Để bật lại, đặt `CVAT_KEYCLOAK_ENABLED=true` cùng cấu hình bên dưới,
rồi chạy `make up`. Tắt lại bằng `false` và `make up`; không cần xóa secret,
realm, tài khoản hoặc dữ liệu.

Tài khoản tạo và mật khẩu đổi trong lúc tắt chỉ được lưu ở CVAT. Khi bật lại,
muốn dùng SSO cho các tài khoản này cần cấp danh tính hoặc đồng bộ mật khẩu
với Keycloak; đăng nhập trực tiếp vào CVAT vẫn dùng được.

Stack hiện tại không khởi chạy Keycloak. Chuẩn bị realm/client trên Keycloak
bên ngoài rồi thêm các biến sau vào `.env`:

```dotenv
CVAT_KEYCLOAK_ENABLED=true
CVAT_KEYCLOAK_SERVER_URL=https://sso.example.com/realms/datasethub
CVAT_KEYCLOAK_CLIENT_ID=dataset-hub-cvat
CVAT_KEYCLOAK_CLIENT_SECRET=<client-secret>
CVAT_KEYCLOAK_PROVISIONER_CLIENT_ID=dataset-hub-provisioner
CVAT_KEYCLOAK_PROVISIONER_CLIENT_SECRET=<provisioner-secret>
```

Với web tại `https://hub.example.com`, quản trị viên Keycloak cấu hình client:

| Trường trong Keycloak | Giá trị cho origin này |
| --- | --- |
| Valid redirect URIs | `https://hub.example.com/api/auth/oidc/keycloak/login/callback/` |
| Valid post logout redirect URIs | `https://hub.example.com/*` |
| Web origins | `https://hub.example.com` |

Client provisioner dùng client credentials và quyền quản lý tài khoản của realm.
Quyền quản lý user không đồng nghĩa với quyền sửa client/redirect URI. Setup Hub
không tự tạo realm/client và không tự cập nhật danh sách URL trên Keycloak.

## 4. Build và khởi động

Sau khi điền `.env`:

```bash
make setup
make doctor
make deploy
```

- `setup` kiểm tra cấu hình và chuẩn bị external network/volume còn thiếu.
- `doctor` kiểm tra Docker, cấu hình và tài nguyên persistent.
- `deploy` build image, chạy stack, thiết lập admin/connector và NiFi, sau đó
  kiểm tra các container có dùng đúng image mới.

Lần đầu chạy, tài khoản web là `ADMIN_USERNAME` / `ADMIN_PASSWORD` trong `.env`.
Connector token được lưu lại vào `CVAT_ACCESS_TOKEN`. Khởi động lại giữ tài khoản
và token đã có; đổi `ADMIN_PASSWORD` trong file không tự đổi mật khẩu tài khoản
đã tồn tại. Nếu quên mật khẩu, dùng luồng quản lý tài khoản phù hợp thay vì xóa
database hoặc sinh lại toàn bộ secret.

Truy cập `CVAT_PUBLIC_URL` với đường dẫn `/datasets`. Nếu dùng HTTPS, cấu hình
TLS/reverse proxy bên ngoài trỏ về cổng `CVAT_UI_PORT` và giữ đúng Host của URL
công khai. `CVAT_FORWARDED_PROTO` phải khớp URL người dùng truy cập.

Kiểm tra sau khi khởi động:

```bash
make status
python3 cvat/hub-infra/runtime.py --env-file .env health
make image-drift
```

Lệnh `health` kiểm tra HTTP, API key admin và token kết nối CVAT qua cổng local.
Kiểm tra thêm từ URL công khai: mở trang, đăng nhập, xem dataset và mở một ảnh.
Nếu bật SSO, thử cả đăng nhập, đăng xuất và đổi tài khoản qua Keycloak.

## 5. Cập nhật bản mới và thay cấu hình

Trước khi cập nhật, bảo đảm working tree sạch hoặc đã lưu các thay đổi cần giữ.
Kiểm tra tên remote bằng `git remote -v`; ví dụ dưới dùng remote tên `origin`:

```bash
git switch main
git pull --ff-only origin main
make deploy
```

Nếu chỉ thay token hoặc cấu hình `.env`:

```bash
make up
```

`make up` áp dụng cấu hình bằng cách tạo lại các container thay đổi. `docker
restart` chỉ chạy lại container với môi trường cũ. Thay `.env` không cần build
image; thay code UI/backend thì dùng `make deploy`.

Backend và các worker CVAT dùng chung image. Khi build backend, cần tạo lại cả
worker dùng image đó; chỉ tạo lại `cvat_server` sẽ để worker chạy code cũ.
`make deploy` và `make image-drift` xử lý/kiểm tra việc này.
Nếu bật các queue chất lượng, consensus, webhook hoặc queue native bổ sung,
dùng profile tương ứng: `COMPOSE_PROFILES=optional-workers make deploy`.

Khi đổi domain hoặc link chia sẻ cổng:

1. Sửa `CVAT_PUBLIC_URL`; cập nhật hoặc xóa override CSRF/CORS cũ để lấy origin mới.
2. Nếu có SSO, thêm origin mới cho callback đăng nhập, post logout redirect và
   Web origins trong Keycloak theo bảng ở trên.
3. Chạy `make up`, rồi kiểm tra cả URL công khai và luồng đăng nhập/đăng xuất.

Để sử dụng file cấu hình khác, luôn chỉ rõ đường dẫn tuyệt đối:

```bash
ENV_FILE=/absolute/path/runtime.env make up
```

Khi gọi Compose trực tiếp, dùng đúng hai file của stack và chỉ rõ env của container:

```bash
HUB_ENV_FILE="$PWD/.env" docker compose --env-file "$PWD/.env" \
  -f cvat/docker-compose.yml -f cvat/hub-infra/compose.yml up -d --wait
```

## 6. Dữ liệu persistent và sao lưu

`make down` dừng stack và giữ dữ liệu. Không dùng `down -v` cho hệ thống đang dùng:
các volume CVAT cũng cần được giữ, ngoài các volume external của Hub/NiFi.
Clone source và trỏ đến cùng bucket S3 không tự tái tạo danh sách dataset: khi
chuyển máy phải khôi phục cả registry/database và các volume liên quan.

Một bản sao lưu đầy đủ cần có:

- `.env` và các cấu hình tích hợp riêng tư.
- Cả hai database `dataset_hub_storage` và `cvat`.
- Object S3 của prefix Hub, gồm ảnh, nhãn, manifest và dữ liệu Iceberg.
- Volume dữ liệu/keys CVAT và cấu hình/state NiFi. Các task CVAT lịch sử có thể
  còn sử dụng media lưu cục bộ trong volume.

Xem các mount thực tế trước khi di chuyển dữ liệu sang máy khác:

```bash
docker inspect cvat_db cvat_server dataset-hub-nifi-1 \
  --format '{{.Name}}{{range .Mounts}}{{println "\n" .Name .Destination}}{{end}}'
```

Ví dụ sao lưu SQL trong cửa sổ bảo trì: chờ các luồng đang ghi hoàn tất, rồi
dừng server/worker/NiFi để hai database không tiếp tục thay đổi giữa hai lần dump.
Nếu dùng profile worker bổ sung, dừng cả các worker đó.

```bash
(
set -euo pipefail
umask 077
hub_backup_dir="$PWD/.state/backups/manual-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$hub_backup_dir"
cp -p .env "$hub_backup_dir/runtime.env"

HUB_ENV_FILE="$PWD/.env" docker compose --env-file "$PWD/.env" \
  -f cvat/docker-compose.yml -f cvat/hub-infra/compose.yml \
  stop cvat_server cvat_worker_import cvat_worker_chunks cvat_worker_export nifi

docker exec cvat_db pg_dump -U dataset_hub -d dataset_hub_storage -Fc \
  > "$hub_backup_dir/dataset_hub_storage.dump"
docker exec cvat_db pg_dump -U dataset_hub -d cvat -Fc \
  > "$hub_backup_dir/cvat.dump"

make up
)
```

Chỉ tiếp tục nếu mỗi lệnh dump thành công. Các dump SQL không thay thế bản sao
lưu S3/volume; lưu bản sao độc lập theo quy trình vận hành của đơn vị.
Đổi tên `HUB_POSTGRES_VOLUME` sang một volume mới có thể tạo ra một database
trống thay vì khôi phục dữ liệu cũ.

Quay lại code cũ không tự khôi phục schema hay dữ liệu. Khi một lần nâng cấp có
migration database, cần kế hoạch khôi phục tương ứng và bộ backup đã kiểm tra.

## 7. Kiểm tra và xử lý sự cố

Theo dõi log:

```bash
make logs
```

| Hiện tượng | Kiểm tra và cách xử lý |
| --- | --- |
| `make setup` báo thiếu cấu hình | Điền đúng các biến được liệt kê vào `.env`, chạy lại setup; không sửa code để bỏ kiểm tra |
| Trang công khai không mở nhưng local hoạt động | Kiểm tra reverse proxy/link chia sẻ cổng và `CVAT_PUBLIC_URL`; link có thể hết hiệu lực khi environment được tạo lại |
| Lỗi CSRF | Đối chiếu origin người dùng mở, `CVAT_CSRF_TRUSTED_ORIGINS` và `CVAT_FORWARDED_PROTO`, rồi chạy `make up` |
| Keycloak báo `Invalid parameter: redirect_uri` hoặc `Invalid redirect uri` | Cập nhật callback và post logout redirect của client cho domain mới; kiểm tra discovery endpoint của realm để phân biệt lỗi cấu hình với dịch vụ SSO ngừng hoạt động |
| Thay token nhưng server vẫn dùng token cũ | Chạy `make up` để tạo lại container, không chỉ `docker restart` |
| Hub admin gọi CVAT gặp 401/403 | Kiểm tra `CVAT_ACCESS_TOKEN`, quyền tài khoản CVAT và liên kết Hub; quyền Admin Hub không tự thay quyền của token kết nối |
| CVAT báo `DiskUsage` | Kiểm tra ổ chứa Docker/volume bằng `df -h` và `docker system df`; ngưỡng hiện tại trong `.env.example` là `95` phần trăm |
| UI/container vừa tạo lại trả 404/502 ngắn hạn | Chờ Traefik nhận cấu hình container mới, rồi kiểm tra lại đường dẫn web/API; tiếp tục xem log nếu lỗi không hết |
| `make image-drift` báo `STALE` | Tạo lại dịch vụ/worker còn chạy image cũ bằng `make up`, kiểm tra lại trước khi cho chạy job |

Để xem dung lượng Docker:

```bash
df -h
docker system df
```

Build giữ cache và có thể để lại image không còn tag. Kiểm tra image/container
đang dùng trước khi dọn; `make deploy` hiện không tự prune image/cache. Sau khi
xác nhận không cần image rollback không còn tag, có thể dùng `docker image prune`.
Không dùng lệnh prune volume để xử lý thiếu dung lượng của hệ thống đang có dữ liệu.

### Build timeout do mạng

Trên Linux, nếu host truy cập được package registry nhưng Docker build bị
DNS/timeout, có thể chỉ định host network cho bước build:

```bash
mkdir -p .state
cat > .state/build-network.yml <<'YAML'
services:
  cvat_server:
    build:
      network: host
  cvat_ui:
    build:
      network: host
YAML

HUB_ENV_FILE="$PWD/.env" docker compose --env-file "$PWD/.env" \
  -f cvat/docker-compose.yml -f cvat/hub-infra/compose.yml \
  -f .state/build-network.yml build
make up
make image-drift
```

Override này chỉ đổi network của quá trình build, không đổi network chạy dịch vụ.

## 8. CLI và phát triển cục bộ

Người dùng tải CLI từ Hồ sơ cá nhân. Cài đặt và cách upload/download/schema được
mô tả trong [CLI_GUIDE.md](CLI_GUIDE.md).

Nếu cần chạy các công cụ Python từ source ngoài container, dùng Python **3.12
trở lên** và tạo môi trường riêng. Ở bước này, `python3` phải trỏ đến phiên bản
Python đáp ứng yêu cầu đó:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e cvat/cvat/apps/dataset_hub
```

Đây là bước cho phát triển/công cụ host, không phải điều kiện để `make deploy`
build và chạy web. Các bài kiểm tra có tạo tài nguyên thử nghiệm được mô tả tại
[Isolated integration checks](cvat/hub-infra/README.md#isolated-integration-checks).

## 9. Triển khai lên Kubernetes (cụm h200)

Ngoài `make deploy`, stack được triển khai lên cụm h200 (namespace `dataset-hub`,
pin vào node `674860b5-c133-4e93-ba7f-af1a8d12c34d`) theo luồng GitOps:

1. **CI** — `Jenkinsfile` build bằng Kaniko và đẩy 4 image lên
   `harbor.vts-ai.space/mlops/dataset-hub-{server,ui,grafana,vector}` với tag là
   sha ngắn của commit.
2. **Image Updater** — `gitops-config/image-updater/dataset-hub-h200.yaml` ghi tag
   mới vào `gitops-config/environments/h200/dataset-hub-values.yaml`.
3. **CD** — ArgoCD app `gitops-config/apps/dataset-hub-h200.yaml` render chart
   `helm-charts/dataset-hub` lên cụm h200.

Chart tái hiện `cvat/docker-compose.yml` + `cvat/hub-infra/compose.yml`: Traefik và
gateway storage-api được thay bằng một nginx router; Service giữ đúng hostname của
Compose (`postgres`, `nifi`, `storage-api`, `cvat-server`, ...). Bước `admin` và
`ingest` của `make up` chạy trong Job `dataset-hub-bootstrap` sau mỗi lần sync:
Job đăng ký đúng `CVAT_ACCESS_TOKEN` trong values vào database nếu chưa có, nên
không cần ghi token ngược lại cấu hình.

Cấu hình tương ứng `.env` nằm trong file values ở trên (`env` cho giá trị thường,
`secret.data` cho bí mật). Thay cấu hình bằng commit vào gitops-config; pod tự tạo
lại khi cấu hình đổi.

## Cổng đối tác gán nhãn

Hub nội bộ quản lý đối tác tại `/admin/partners`: tạo tài khoản quản trị đối tác,
giao dataset và nghiệm thu. Cổng `https://labeling.vts-ai.space` đưa tài khoản đối tác
vào `/partner` sau đăng nhập. Quản trị đối tác tạo annotator/reviewer; reviewer chia
job, phân công và quản lý quota. Tài khoản đối tác không phải admin Hub hoặc staff
CVAT. API giới hạn quyền theo đối tác và đợt giao đang mở; hostname không cấp quyền.

Hai hostname dùng chung backend, PostgreSQL và S3; không nhân bản ảnh/nhãn. Giữ cookie
đăng nhập ở phạm vi hostname (không đặt `SESSION_COOKIE_DOMAIN=.vts-ai.space`). DNS của
`labeling.vts-ai.space` cần trỏ tới cùng origin/đường hầm Cloudflare đang phục vụ
`datahub.vts-ai.space`; chỉ tạo ingress/chứng chỉ không thay đổi cấu hình Cloudflare. Đặt
`HUB_LABELING_URL=https://labeling.vts-ai.space` trong môi trường backend, chạy migration
Django (bao gồm `engine.0122_hub_partner_administrator`), rồi áp dụng ingress:

```bash
kubectl apply -f cvat/hub-infra/partner-portal-ingress.yml
kubectl -n dataset-hub get ingress dataset-hub-labeling
kubectl -n dataset-hub get certificate labeling-vts-ai-tls
```

Manifest cũng định tuyến `/admin/partners` trên `datahub.vts-ai.space` thẳng tới UI,
để đường dẫn `/admin` của Django không bắt nhầm trang quản lý đối tác.

Manifest dùng router `dataset-hub-router`, ingress class `nginx` và cluster issuer
`letsencrypt-prod` của cụm hiện tại; đưa manifest cùng biến môi trường vào GitOps của
cụm để duy trì cấu hình. Với Compose, dùng cùng cổng web hiện có và reverse proxy
hostname thứ hai tới cổng đó. Có thể kiểm thử `/partner` trên localhost bằng tài khoản
đối tác trước khi cấu hình DNS/TLS.

Đối tác đã tạo trước đây cần được cấp tài khoản quản trị tại tab **Đối tác**; không tự
nâng quyền reviewer cũ. Những job đã có giữ nguyên ID. Nhãn đang sửa vẫn nằm trong
workspace; reviewer duyệt từng ảnh, admin Hub nghiệm thu các job. Hệ thống chỉ phát
hành một version sau khi toàn bộ job được nghiệm thu và hàng đợi tạo job đã hoàn tất.
Job trả sửa giữ lịch sử và giới hạn số lần trả theo từng người; reviewer chọn người
nhận mới khi vượt ngưỡng.
