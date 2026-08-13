# Dataset Hub — kiến trúc đề xuất cho AI Platform

> Trạng thái: Architecture Decision Proposal  
> Ngày khảo sát: 2026-08-13  
> Phạm vi: thiết kế control plane và data plane cho dữ liệu structured, unstructured và multimodal; kế thừa danh sách chức năng trong [Plan.md](./Plan.md).

## 1. Kết luận điều hành

Không nên ghép các OSS thành một chuỗi gọi đồng bộ, cũng không nên tự viết lại data versioning. Nên xây **một Dataset Hub control plane mỏng nhưng có chủ quyền** và dùng OSS như các engine có thể thay thế:

- Dataset Hub sở hữu định danh, manifest, release, policy, workflow state, contract API và trải nghiệm người dùng.
- Object storage (S3/Ceph/MinIO) là nơi giữ blob; PostgreSQL giữ transactional metadata; OpenSearch phục vụ discovery; Kafka truyền domain event.
- **lakeFS được khuyến nghị cho giai đoạn đầu** để version toàn bộ object và tạo branch/commit/merge/rollback hiệu quả. Iceberg được dùng cho bảng lớn cần SQL, schema evolution và snapshot; hai công cụ bổ sung cho nhau, không thay nhau.
- CVAT/Label Studio, FiftyOne, OpenMetadata, MLflow, quality engine và orchestrator chỉ truy cập qua adapter/worker; không để ID hoặc trạng thái nội bộ của OSS trở thành API công khai của Hub.
- Một release là immutable và được nhận diện bằng `dataset_id + version_id`; nó ghim object commit, table snapshot, annotation snapshot, split manifest, schema/ontology, quality report và provenance. Đây là đơn vị duy nhất được cấp cho training/evaluation.

**Khuyến nghị quyết định ngay:** triển khai modular monolith cho control plane, worker tách rời cho tác vụ nặng, event-driven integration, lakeFS cho binary/multimodal và Iceberg chỉ khi có nhu cầu analytic table. Không mở đầu bằng microservices toàn phần và không tự code clone của lakeFS.

## 2. Đọc và diễn giải Plan hiện tại

Plan liệt kê 16 nhóm năng lực, sau đó gom thành 9 bounded context. Có thể quy về ba lớp:

1. **Nền tảng dữ liệu:** ingestion/ETL, storage, catalog/governance, version/release, quality/observability.
2. **Vòng đời AI data:** annotation/auto-label, curation, split/golden set/evaluation, synthetic data.
3. **Product/platform:** portal, collaboration, API/SDK/CLI, security, cost, export và liên kết MLflow/training/RAG.

Điểm đúng của Plan là ưu tiên reuse OSS. Điểm cần bổ sung trước khi triển khai là:

- một canonical data model xuyên suốt các OSS;
- ranh giới source of truth rõ ràng;
- consistency model giữa blob, label, metadata và release;
- hợp đồng event/API, idempotency và cơ chế bù trừ khi workflow lỗi;
- isolation, quota, security, SLO và lộ trình tránh vận hành quá nhiều hệ thống.

## 3. Nguyên tắc kiến trúc

1. **Immutable release, mutable workspace:** người dùng chỉnh sửa trên branch/workspace; release đã publish không đổi.
2. **Manifest-first:** version là manifest tham chiếu content, không phải copy toàn bộ dữ liệu.
3. **One logical ID:** `dataset_id`, `asset_id`, `version_id`, `annotation_set_id` do Hub cấp; ID của OSS chỉ nằm trong bảng mapping.
4. **Control plane/data plane separation:** request ngắn xử lý metadata; scan, copy, embedding, inference và export chạy ở data plane bất đồng bộ.
5. **API-first, event-driven:** REST/gRPC cho command/query cần phản hồi; Kafka cho lifecycle event. Không dùng Kafka làm source of truth.
6. **Policy at every access path:** portal, presigned URL, SDK, Spark/Trino và annotation tool đều phải qua cùng quyết định authorization.
7. **Open formats and replaceable engines:** Parquet/Iceberg, JSONL, COCO/YOLO, OCI image, OpenLineage; adapter cô lập vendor/OSS.
8. **Metadata is not the data:** OpenMetadata lập catalog kỹ thuật; Dataset Hub registry quyết định version/release nghiệp vụ.
9. **Build for recovery:** outbox, idempotency key, retry có backoff, dead-letter queue, reconciliation job và audit bắt buộc.
10. **Scale by workload, not by service count:** chỉ tách service khi có lý do về tải, isolation, ownership hoặc deployment cadence.

## 4. Kiến trúc logic

```mermaid
flowchart TB
  U[Portal / SDK / CLI / CI] --> G[API Gateway + OIDC]
  G --> CP[Dataset Hub Control Plane]
  CP --> PG[(PostgreSQL: registry/workflow/policy refs)]
  CP --> OS[(OpenSearch: discovery)]
  CP --> OB[(Transactional outbox)]
  OB --> K[(Kafka / event bus)]

  subgraph DP[Data plane]
    W[Elastic workers / K8s Jobs]
    OR[Workflow orchestrator]
    S3[(S3-compatible object store)]
    LF[lakeFS]
    IC[Iceberg REST Catalog]
    Q[Quality / profiling]
    E[Embedding / curation]
  end

  K --> OR --> W
  W --> LF --> S3
  W --> IC --> S3
  W --> Q
  W --> E

  subgraph OSS[External capability engines]
    AN[CVAT / Label Studio]
    OM[OpenMetadata]
    FO[FiftyOne / Cleanlab]
    MF[MLflow]
  end

  W <--> AN
  K --> OM
  W <--> FO
  CP <--> MF
  CP --> V[Policy service]
  G --> V
```

### 4.1 Control plane nên sở hữu

Ban đầu có thể là một deployable **modular monolith** với module tách ranh giới:

| Module | Trách nhiệm | Source of truth |
|---|---|---|
| Registry | dataset, workspace, version, release, tag, state machine | PostgreSQL |
| Manifest | asset membership, checksums, pointers tới object/table/label | PostgreSQL + manifest immutable trên object store |
| Workflow API | submit/cancel/status; ánh xạ run tới orchestrator | PostgreSQL |
| Policy facade | tenant/project/role/attribute, license, purpose, approval | PostgreSQL + policy engine |
| Connector registry | connector definition và secret reference | PostgreSQL; secret ở Vault/KMS |
| Annotation gateway | project/task mapping, export/import, webhook normalization | PostgreSQL |
| Quality/release gate | rule set, report pointer, pass/fail/waiver | PostgreSQL + report object |
| Search projection | denormalized dataset/version/sample metadata | OpenSearch |
| Audit/outbox | append-only audit và reliable event publication | PostgreSQL, sau đó archive |

Không đặt binary, vector lớn, raw profiling result hay annotation payload lớn vào PostgreSQL.

### 4.2 Data plane

- Worker là stateless, lấy workload từ orchestrator/queue, dùng workload identity và ghi theo staging prefix.
- Mỗi job có `job_id`, `tenant_id`, input version, code image digest, config hash và idempotency key.
- Compute pool tách `cpu-general`, `memory-heavy`, `gpu-inference`, `trusted-pii`; autoscale độc lập.
- File nhỏ được compact thành shard/Parquet để tránh hàng triệu GET; video/audio lớn giữ blob và index metadata riêng.
- Interactive preview dùng thumbnail/proxy/cache, không tải original qua control plane.

## 5. Canonical domain model

```text
Tenant ─ Project ─ Dataset
                    ├─ Workspace/Branch
                    ├─ Version (immutable manifest snapshot)
                    │   ├─ AssetRef[] -> BlobRef | TableSnapshotRef
                    │   ├─ AnnotationSetRef[]
                    │   ├─ SplitManifestRef
                    │   ├─ SchemaRef / OntologyRef
                    │   ├─ QualityReportRef
                    │   └─ ProvenanceRunRef[]
                    ├─ Release/Tag -> Version
                    └─ DatasetCard / PolicyBinding
```

Các định danh cần có:

- `asset_id`: UUID ổn định trong Hub; `content_hash` dùng dedupe/integrity, không dùng làm ID nghiệp vụ.
- `blob_ref`: `{repository, commit_id, path, etag, size, media_type, checksum}`.
- `table_ref`: `{catalog, namespace, table, snapshot_id}`; luôn ghim `snapshot_id`, không chỉ tên bảng.
- `annotation_set`: ontology version + format + producer (`human|model|hybrid`) + tool mapping + immutable payload pointer.
- `version`: trạng thái `DRAFT -> VALIDATING -> IN_REVIEW -> APPROVED -> RELEASED -> DEPRECATED`; reject/failed là transition có lý do, không sửa lịch sử.
- `provenance_run`: input refs, output refs, container digest, git SHA, parameters, model/prompt/seed, actor và timestamps.

Manifest nên ở JSON/Parquet có schema version, được checksum và ký khi release. PostgreSQL lưu header/index để query nhanh; object store giữ manifest đầy đủ để phục hồi và trao đổi.

## 6. Data versioning: lakeFS, Iceberg hay tự code?

### 6.1 Chúng giải quyết các bài toán khác nhau

| Phương án | Phù hợp nhất | Điểm mạnh | Khoảng trống / chi phí |
|---|---|---|---|
| lakeFS | Object/unstructured/multimodal; atomic publish nhiều object | Git-like branch/commit/merge/revert trên object store; copy-on-write; hợp workflow staging | Không thay table format; Hub vẫn cần semantic diff cho sample/label/split và release registry |
| Apache Iceberg | Bảng analytic lớn | Snapshot, time travel, schema/partition evolution, engine interoperability | Không quản lý tự nhiên toàn bộ ảnh/video/annotation sidecar; branch/tag của bảng không tự tạo dataset release đa tài nguyên |
| DVC | Dataset gắn chặt Git và nhóm nhỏ | Developer UX tốt, pipeline/version trong repo | Không phải multi-tenant online control plane ở quy mô platform |
| Tự code object versioning | Chỉ khi phạm vi rất hẹp | Toàn quyền schema/UX | Phải tự làm atomicity, branching, merge conflict, GC, retention, consistency, scale và recovery; rủi ro cao |

### 6.2 Quyết định đề xuất

**Dùng lakeFS, không clone lakeFS**, nếu ít nhất một trong các điều sau đúng: dataset gồm nhiều object, cần workspace/branch, atomic ingest/publish, rollback, audit hoặc concurrent writers. Bọc nó bằng `ObjectVersionStore` port để có thể thay thế.

**Dùng Iceberg song song** cho tabular data đủ lớn để Spark/Trino xử lý, cần schema evolution hoặc partition pruning. Không cần đưa CSV nhỏ vào Iceberg ngay ngày đầu.

Dataset Hub tạo **composite version** theo quy trình prepare/validate/commit:

1. Ghi object vào lakeFS staging branch và table vào Iceberg staging snapshot.
2. Xuất annotation, split, schema và manifest; chạy quality/security gates.
3. Commit từng store, thu các immutable ID.
4. Trong một transaction PostgreSQL, tạo `version` tham chiếu toàn bộ ID và outbox event.
5. Nếu lỗi trước bước 4, version không nhìn thấy; janitor dọn staging. Nếu một external commit đã thành công, retry/reconciliation dùng idempotency key, không cố distributed transaction 2PC.

Đây là atomicity ở **mức visibility của Hub**, khả thi hơn distributed ACID giữa nhiều OSS.

### 6.3 Khi nào chưa cần lakeFS?

Có thể trì hoãn lakeFS trong MVP nếu chỉ có append-only objects, một writer, không branch/merge/rollback và version đơn giản là immutable prefix + manifest. Phải giữ abstraction từ đầu:

```text
ObjectVersionStore
  createWorkspace(baseRef) -> workspaceRef
  put(workspaceRef, path, stream, checksum)
  diff(leftRef, rightRef) -> changes
  commit(workspaceRef, metadata) -> immutableRef
  deleteWorkspace(workspaceRef)
```

Khi nhu cầu vượt ngưỡng trên, adapter `PrefixManifestStore` được thay bằng `LakeFSStore`; API công khai không đổi. Không mở rộng giải pháp prefix thành một version-control engine tự chế.

## 7. Có ổn khi dựng và gọi chéo nhiều OSS?

Ổn **nếu tích hợp lỏng và xác định authority**; không ổn nếu tạo distributed monolith. Quy tắc:

| Năng lực | Authority | Cách tích hợp |
|---|---|---|
| Identity/team | IdP (Keycloak/enterprise IdP) | OIDC/OAuth2; group claim được Hub ánh xạ policy |
| Dataset/release/split | Dataset Hub | API + domain event |
| Blob commit | lakeFS | Adapter; Hub lưu immutable commit ID |
| Table snapshot | Iceberg catalog | Adapter; Hub lưu snapshot ID |
| Technical catalog/lineage | OpenMetadata | Event/connector projection; không block publish nếu catalog tạm lỗi |
| Annotation task/payload đang sửa | CVAT hoặc Label Studio | Async task + webhook; export immutable về Hub khi submit/review |
| Experiment/model | MLflow | Gắn `dataset_version_id` vào run; event/link hai chiều |
| Visualization/curation | FiftyOne | Ephemeral/derived workspace; selection quay lại dưới dạng curation manifest |
| Search | OpenSearch | Projection có thể rebuild từ registry/events |

### Integration anti-pattern cần cấm

- Browser gọi trực tiếp từng OSS với token dài hạn.
- Hub request chờ chuỗi Hub → CVAT → FiftyOne → OpenMetadata → storage.
- Shared database hoặc join trực tiếp schema của OSS.
- Dual write PostgreSQL + Kafka mà không có transactional outbox.
- Dùng webhook payload của OSS làm domain event công khai.
- Cho phép training đọc `latest`, mutable branch hoặc annotation project đang mở.
- Đồng bộ user/permission thủ công vào từng OSS mà không có reconciliation.

### Adapter contract

Mỗi integration có adapter versioned, timeout/circuit breaker, idempotency, webhook signature, mapping table, retry/DLQ và reconciliation. Event envelope tối thiểu:

```json
{
  "event_id": "uuid",
  "event_type": "dataset.version.released.v1",
  "occurred_at": "RFC3339",
  "tenant_id": "uuid",
  "aggregate_id": "dataset_id",
  "aggregate_version": 17,
  "correlation_id": "uuid",
  "actor": {"type": "user|service", "id": "..."},
  "data": {"version_id": "uuid", "manifest_uri": "..."}
}
```

Consumer deduplicate bằng `event_id`; ordering chỉ cam kết theo aggregate/partition, không cam kết toàn hệ thống.

## 8. Các luồng end-to-end

### 8.1 Ingest → release

1. User tạo dataset và khai báo source/schema/license/retention.
2. Hub authorize, tạo ingestion job và trả `202 + job_id`.
3. Worker đọc secret reference, ingest vào staging branch, scan malware/PII, checksum và extract metadata.
4. Transform/normalize tạo derived assets; provenance ghi input/output/code/config.
5. Quality engine chạy schema, validity, duplicate, distribution; policy engine đánh release gate.
6. Hub đóng manifest, commit storage refs, tạo candidate version.
7. Reviewer approve hoặc waiver có lý do; Hub publish immutable release/tag.
8. Outbox phát event; OpenMetadata, search, MLflow integration và notification cập nhật bất đồng bộ.

### 8.2 Annotation/auto-label

1. Hub chọn version/slice và ontology version; tạo annotation project qua adapter.
2. Tool nhận presigned read-only asset URLs ngắn hạn; không sở hữu bản gốc.
3. Auto-label job lưu model digest, prompt version, confidence và output vào annotation workspace.
4. Annotator/reviewer làm việc trong CVAT/Label Studio; webhook chỉ kích hoạt fetch, không được tin là payload chuẩn.
5. Adapter export, normalize về canonical annotation, validate geometry/ontology và lưu immutable annotation set.
6. Hub tạo version mới tham chiếu cùng blobs nhưng annotation set mới; quality gate và release bình thường.

Nên chọn tool theo modality/workflow, không chạy cả hai cho cùng một project: CVAT ưu tiên computer vision; Label Studio phù hợp text/audio và cấu hình task đa dạng. UI Hub cung cấp một entry point, adapter che khác biệt.

### 8.3 Curation → split/golden set

1. Worker tính embedding/duplicate/outlier thành derived artifact; vector index chỉ là cache có thể rebuild.
2. Người dùng lưu query/selection thành immutable curation manifest gồm asset IDs và rule/config hash.
3. Split engine nhận constraints: stratify, group, temporal, seed và leakage threshold.
4. Output là split manifest versioned; kiểm tra overlap/leakage và distribution.
5. Golden set yêu cầu double review/approval, policy chặt hơn và không được dùng để train nếu protocol cấm.

### 8.4 Training/evaluation consumption

1. Training job yêu cầu đúng `dataset_version_id` và purpose.
2. Hub authorize, trả signed manifest/short-lived credentials hoặc loader config; không proxy toàn bộ byte.
3. Loader stream shards có cache/prefetch và verify checksum.
4. MLflow run log version ID, manifest hash, split, preprocessing image/config và policy decision reference.
5. Error analysis phát feedback event gắn asset/model/run; curator duyệt và tạo version mới, không sửa release cũ.

### 8.5 Xóa dữ liệu/retention

Xóa là workflow có trạng thái: locate bằng lineage → legal-hold check → deny access/tombstone → tạo version loại asset → propagate cache/index/export → object GC sau retention → verification report. lakeFS/Iceberg snapshot retention phải phù hợp policy; nếu còn snapshot/branch tham chiếu thì byte chưa thực sự bị xóa.

## 9. Security, governance và multi-tenancy

- **AuthN:** OIDC; workload identity cho service/job; không dùng shared static access key.
- **AuthZ:** RBAC cho thao tác phổ biến, ABAC cho tenant/project/classification/purpose; deny by default. OPA-compatible engine là lựa chọn phù hợp, nhưng Hub giữ policy model và decision audit.
- **Data access:** presigned URL TTL ngắn, path scoping, encryption TLS + KMS at rest, tenant key khi yêu cầu; egress/export cần approval.
- **Secrets:** chỉ lưu secret reference; Vault/KMS xoay vòng credential.
- **Isolation:** mọi row có `tenant_id`, PostgreSQL RLS như defense-in-depth; storage prefix/bucket và Kafka ACL theo tenant/tier; pool riêng cho PII.
- **Privacy:** classification lúc ingest, PII detector, masking/redaction tạo derived version, consent/license/purpose binding, legal hold và verified deletion.
- **Supply chain:** signed container, image digest, SBOM/vulnerability scan, allowlist transform image.
- **Audit:** append-only actor/action/resource/purpose/decision/correlation/IP; archive bất biến theo retention.

Row/column-level access cho Iceberg nên được enforce tại query gateway/catalog policy. Asset-level policy phải được Hub lọc trong manifest và lúc ký URL; không chỉ ẩn ở UI.

## 10. Scale, reliability và vận hành

### 10.1 Scale path

- PostgreSQL HA + read replicas; partition bảng event/audit lớn; optimistic concurrency trên aggregate.
- OpenSearch tách khỏi transactional query; projection lag đo được, có rebuild.
- Kafka partition key là `tenant_id/dataset_id`; payload chỉ chứa metadata/pointer.
- Object store là đường dữ liệu chính; multipart upload, range GET, CDN/cache cho preview, Parquet/shards cho file nhỏ.
- K8s Jobs/worker autoscale theo queue depth; quota/concurrency/fair scheduling tránh noisy neighbor.
- Vector DB chỉ đưa vào khi OpenSearch vector không đạt benchmark latency/recall/scale; tránh thêm OSS sớm.

### 10.2 SLO gợi ý để benchmark, không coi là cam kết sẵn

| SLI | Mục tiêu khởi điểm |
|---|---|
| Control-plane read availability | 99.9%/tháng |
| Create job p95 (không gồm xử lý data) | < 500 ms |
| Release metadata p95 | < 1 s sau khi gates xong |
| Event projection lag p95 | < 60 s |
| Preview first byte p95 nội vùng | < 2 s |
| RPO registry | <= 5 phút |
| RTO control plane | <= 60 phút |

Trước production phải load test với workload thật: số asset/version, phân phối kích thước file, concurrent upload/download, branch depth, catalog query, annotation webhook burst và export throughput.

### 10.3 Observability

OpenTelemetry trace xuyên `correlation_id`; metrics RED cho API, USE cho worker/storage, queue lag, outbox lag, webhook failure, reconciliation mismatch, quality trend và cost per dataset/version. Log không chứa secret/PII. Dashboard tách platform health và dataset health.

Backup phải có restore drill: PostgreSQL PITR, config/catalog, object version metadata và manifest. OpenSearch/vector index không cần backup nếu đã chứng minh rebuild được.

## 11. Chọn OSS có chủ đích

| Capability | Default đề xuất | Ghi chú quyết định |
|---|---|---|
| Object store | S3-compatible hiện có (Ceph/MinIO/cloud) | Không dựng Ceph mới nếu tổ chức đã có object storage đạt SLO |
| Object version | lakeFS | Pilot trước với small files, GC, merge conflict, HA và DR |
| Table format/catalog | Iceberg + REST catalog | Chỉ bật cho tabular/analytic use case; benchmark engine hiện hữu |
| Metadata catalog | OpenMetadata | Đồng bộ dataset/release từ Hub; không trùng registry nghiệp vụ |
| Workflow | Argo Workflows nếu K8s-native; Airflow/Dagster nếu data DAG là trọng tâm | Chọn một; Hop/NiFi có thể là ingestion engine, không nên đồng thời làm system orchestrator |
| Stream/CDC | Kafka + Debezium | Chỉ khi có source/event requirement; file ingest không cần Kafka data payload |
| Annotation | CVAT và/hoặc Label Studio qua adapter | Chọn theo modality; pin version và kiểm thử export/import |
| Curation | FiftyOne + task-specific Cleanlab | Tránh biến UI/tool database thành canonical registry |
| Quality | Great Expectations/Soda/Deequ cho rules; Evidently cho drift | Proof-of-concept trên modality thực; quality score cuối là logic của Hub |
| Experiment | MLflow | Log immutable dataset version, không upload lặp dataset vào artifact store |
| Policy/identity | OPA-compatible policy + enterprise IdP/Keycloak | Tránh tự viết authorization evaluator |

Tỷ lệ “OSS cover” trong Plan chỉ nên là giả thuyết discovery, không phải ước lượng delivery. Phần khó nhất là semantic integration, operating model, upgrade, security và consistency — không phải dựng container.

## 12. Build vs buy/reuse

### Bắt buộc tự xây (differentiating/control)

- Registry + composite version/release state machine.
- Canonical manifest và ID mapping.
- Policy/license/purpose facade và release gates.
- Adapter contracts, outbox/event schema, reconciliation.
- Split/golden-set/evaluation protocol phù hợp AI Platform.
- Unified portal/API/SDK/CLI và cost/usage attribution.

### Nên reuse

- Object/table storage version primitives, identity, secrets, orchestrator, annotation UI, metadata catalog, experiment tracking, search/vector engine và observability stack.
- Chỉ fork OSS khi upstream/plugin/adapter không đáp ứng requirement bắt buộc và đã tính chi phí upgrade/security dài hạn.

## 13. Lộ trình delivery

### Phase 0 — discovery và architecture fitness (2–4 tuần)

- Chốt 3 workload đại diện: CV multimodal, document/LLM, tabular.
- Đo volume, file-size distribution, throughput, concurrency, retention, tenant/security và RTO/RPO.
- Viết canonical schema, ADR cho lakeFS/Iceberg/orchestrator, threat model và SLO.
- Spike lakeFS: 10M small-object equivalent/sharding, branch/merge, GC, failure recovery; spike CVAT/Label Studio round-trip không mất label.

**Exit:** benchmark và failure test chứng minh được lựa chọn; không chỉ “container chạy”.

### Phase 1 — usable core/MVP (8–12 tuần)

- Registry, upload/batch ingest, immutable prefix/manifest hoặc lakeFS adapter.
- Dataset card, schema, basic search, RBAC, audit.
- Version/release/tag, quality schema gate, train/val/test deterministic split.
- API/SDK, MLflow link, one annotation adapter, async job/status.

**Không làm:** streaming/CDC, marketplace, synthetic studio, custom vector DB, ABAC cực chi tiết.

### Phase 2 — production hardening (8–12 tuần)

- HA/DR, quota/cost, policy/approval, PII/license/retention, outbox/DLQ/reconciliation.
- OpenMetadata projection/lineage, annotation review, auto-label provenance.
- lakeFS productionize; Iceberg cho workload đã chứng minh; scalable loader/export.
- Load/security/restore/upgrade testing và runbook.

### Phase 3 — intelligence (theo use case)

- Embedding search, duplicate/leakage/mislabel, curation rules.
- Golden set/benchmark protocol và production feedback loop.
- Drift/quality history, synthetic generation/QC và active learning.

Mỗi capability chỉ promote sau khi có owner, SLO, data contract, threat model, runbook, backup/restore và upgrade strategy.

## 14. Các ADR cần chốt trước implementation

1. Storage backend hiện hữu và yêu cầu S3 compatibility/consistency.
2. lakeFS ngay Phase 1 hay `PrefixManifestStore` tạm thời, dựa trên workload benchmark.
3. Iceberg REST catalog implementation và query engines được support.
4. Một orchestrator duy nhất; ranh giới với NiFi/Hop và Kafka.
5. CVAT, Label Studio hay cả hai theo modality; canonical annotation schema.
6. Tenant isolation tier (logical, bucket/database riêng, hoặc cluster riêng).
7. Policy engine, PDP/PEP placement và offline authorization behavior.
8. Delete semantics xuyên snapshot/branch/cache/export/backup.
9. Event schema compatibility, retention và disaster recovery.
10. SLO/cost envelope và tiêu chí tách modular monolith thành services.

## 15. Rủi ro chính và biện pháp

| Rủi ro | Tác động | Biện pháp |
|---|---|---|
| Quá nhiều OSS | Upgrade/on-call phức tạp | Capability owner, version pin, contract test, chọn tối thiểu engine |
| Split-brain metadata | Release không tái lập | Hub authority + immutable IDs + reconciliation |
| Small-file explosion | Cost/latency/GC cao | Shard/compact, benchmark lakeFS/object store |
| Permission bypass | Rò rỉ dữ liệu | Central policy, short-lived credentials, network policy, audit |
| Webhook mất/duplicate | Sai trạng thái annotation | At-least-once + dedupe + polling reconciliation |
| Snapshot giữ PII đã xóa | Vi phạm retention | Branch/snapshot inventory, legal hold, GC verification |
| Semantic diff quá đắt | UX chậm | Async precomputed diff theo manifest/hash, pagination |
| OSS license/roadmap thay đổi | Lock-in/chi phí | Legal review, adapter port, export test, upgrade ADR |
| “Latest” làm training không tái lập | Model không reproducible | Chỉ chấp nhận immutable version/snapshot ID |

## 16. Tiêu chí thành công

- Từ một MLflow run truy ngược chính xác dataset version, split, annotation, transform, model/prompt và actor.
- Reproduce được manifest và checksum của release dù search/catalog/vector index bị xóa.
- Failure giữa chừng không tạo release nhìn thấy một phần; retry không tạo duplicate.
- Một tenant không đọc được metadata, preview, manifest hoặc object của tenant khác qua bất kỳ path nào.
- Round-trip Hub → annotation tool → Hub không mất semantic label trên các format được cam kết.
- Xóa một subject/asset tạo được verification report xuyên branch/snapshot/cache/export theo policy.
- Có thể thay một OSS adapter mà không đổi public Dataset Hub API hoặc immutable version identity.

## 17. Tài liệu chính thức dùng để khảo sát

Các liên kết dưới đây là điểm bắt đầu để xác minh API, giới hạn và compatibility đúng phiên bản trước mỗi ADR; không nên triển khai dựa chỉ trên mô tả tổng quan:

- [lakeFS documentation](https://docs.lakefs.io/) — architecture, branching/commits, hooks, GC, deployment và S3 compatibility.
- [Apache Iceberg documentation](https://iceberg.apache.org/docs/latest/) — snapshots, branching/tagging, schema/partition evolution và catalogs.
- [OpenMetadata documentation](https://docs.open-metadata.org/) — connectors, lineage, data quality, governance và deployment.
- [CVAT documentation](https://docs.cvat.ai/docs/) — REST API/SDK, webhooks, annotation formats và auto-annotation.
- [Label Studio documentation](https://labelstud.io/guide/) — project/task API, webhooks, ML backend và export formats.
- [FiftyOne documentation](https://docs.voxel51.com/) — dataset/view, embeddings/brain methods, annotation integration và persistence.
- [MLflow Tracking documentation](https://mlflow.org/docs/latest/ml/tracking/) — runs, artifacts, tags và dataset tracking.
- [Apache Kafka documentation](https://kafka.apache.org/documentation/) và [Debezium documentation](https://debezium.io/documentation/) — event streaming và CDC.
- [OpenLineage specification](https://openlineage.io/docs/spec/) và [OpenTelemetry documentation](https://opentelemetry.io/docs/) — provenance interoperability và observability.
- [Open Policy Agent documentation](https://www.openpolicyagent.org/docs/latest/) — policy decision/authorization architecture.

Một production choice còn cần kiểm tra license của đúng edition/version, release cadence, CVE, HA/backup, support matrix với Kubernetes/object store/IdP hiện tại và benchmark bằng dữ liệu nội bộ.
