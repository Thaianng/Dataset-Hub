# Dataset Hub Research

## **SUGGEST CÁC CHỨC NĂNG CẦN CÓ CHO DATASET HUB SẮP TỚI**


|     | **Chức năng lớn** | **Chức năng con nên có** | **Làm gì / Giá trị** |
| --- | --- | --- | --- |
| **1** | **Data Ingestion & Integration** | **Data source connectors** | Kết nối nguồn dữ liệu: database, object storage, S3/MinIO, cloud, SaaS, API, file server, LMS, application database... |
| **File upload** | Upload trực tiếp CSV, JSON/JSONL, Parquet, PDF, DOCX, image, audio, video... |
| **Batch ingestion** | Import lượng lớn dữ liệu theo từng batch. |
| **Streaming ingestion** | Nhận dữ liệu liên tục từ Kafka, event stream, IoT, application logs... |
| **CDC – Change Data Capture** | Chỉ lấy phần dữ liệu mới/thay đổi thay vì load lại toàn bộ. |
| **Ingestion validation** | Kiểm tra file lỗi, schema sai, format không hỗ trợ trước khi nhập. |
| **Source tracking** | Ghi lại dataset/sample được lấy từ hệ thống hoặc nguồn nào. |
| **2** | **Storage & Lakehouse Data Management** | **Structured storage** | Lưu bảng, CSV, Parquet, transaction records... |
| **Unstructured storage** | Lưu image, video, audio, PDF, document và multimodal data. |
| **Object / file / volume management** | Quản lý file và binary asset đi kèm dataset. |
| **Bronze → Silver → Gold layers** | Phân tách raw data → cleaned data → curated/production-ready dataset. |
| **Partitioning** | Chia storage theo date, source, domain, class... để truy cập nhanh hơn. |
| **Compression / optimization** | Giảm dung lượng và tối ưu đọc dữ liệu. |
| **Lifecycle policy** | Di chuyển dữ liệu cũ sang tier rẻ hơn hoặc archive. |
| **Retention management** | Quy định dữ liệu được giữ trong bao lâu. |
| **3** | **Data Catalog, Governance, Privacy & Compliance** | **Dataset catalog** | Danh mục tập trung tất cả dataset trong tổ chức. |
| **Metadata management** | Quản lý tên, mô tả, owner, source, domain, task, modality, tags... |
| **Search & discovery** | Tìm dataset bằng tên, tag, metadata, domain hoặc full-text search. |
| **Ownership & stewardship** | Xác định ai sở hữu, quản lý và chịu trách nhiệm dataset. |
| **RBAC** | Phân quyền theo role: viewer, editor, annotator, reviewer, admin... |
| **ABAC** | Phân quyền dựa trên thuộc tính như project, department, sensitivity... |
| **Row / column / asset-level policy** | Hạn chế user chỉ nhìn được phần dữ liệu được phép. |
| **Lineage** | Theo dõi dataset được tạo từ nguồn nào và qua những pipeline nào. |
| **Audit log** | Ghi lại ai đã xem, sửa, export, publish hoặc xóa dữ liệu. |
| **Masking / redaction / anonymization** | Che, xóa hoặc ẩn danh thông tin nhạy cảm. |
| **License & usage policy** | Quản lý quyền sử dụng dữ liệu, license, consent, permitted purpose. |
| **Retention / deletion policy** | Tự động xử lý dataset hết hạn hoặc phải xóa theo policy. |
| **4** | **Dataset Registry, Versioning, Provenance & Release** | **Dataset registry** | Mỗi dataset là một asset có ID, owner, version và trạng thái riêng. |
| **Dataset version** | Tạo v1, v2, v2.1... khi dataset thay đổi. |
| **Tags / releases** | Gắn production, candidate, gold, benchmark-v2... |
| **Data versioning** | Theo dõi thay đổi sample/data. |
| **Label versioning** | Theo dõi thay đổi annotation/label. |
| **Metadata versioning** | Theo dõi thay đổi metadata. |
| **Split versioning** | Train/val/test của version nào luôn được xác định rõ. |
| **Diff** | So sánh hai version: thêm/xóa sample nào, label nào thay đổi. |
| **Rollback** | Quay lại version dataset trước đó. |
| **Branch / fork** | Tạo dataset thử nghiệm từ một version mà không ảnh hưởng bản gốc. |
| **Sample provenance** | Biết từng sample được ingest, transform hoặc generate bằng cách nào. |
| **Label provenance** | Biết label do AI hay người tạo, model/prompt/annotator/reviewer nào. |
| **Release notes** | Ghi lại thay đổi khi publish dataset version mới. |
| **Promotion workflow** | Draft → Review → Approved → Production/Released. |
| **5** | **Data Engineering / ETL** | **Cleaning** | Xử lý null, lỗi format, encoding, invalid records. |
| **Join / merge** | Ghép nhiều nguồn dữ liệu thành dataset thống nhất. |
| **Transform** | Chuẩn hóa text, image, timestamp, categorical data... |
| **Aggregate** | Tạo thống kê hoặc dữ liệu tổng hợp. |
| **Normalization** | Chuẩn hóa schema, đơn vị, naming convention. |
| **Batch transform** | Transform lượng lớn dữ liệu offline. |
| **Stream transform** | Transform dữ liệu ngay khi đi vào hệ thống. |
| **Schema evolution** | Xử lý khi nguồn dữ liệu thêm/bớt/thay đổi field. |
| **Incremental pipelines** | Chỉ xử lý dữ liệu mới hoặc thay đổi. |
| **6** | **Workflow & Orchestration** | **Pipeline / DAG** | Định nghĩa chuỗi bước ingest → process → label → QC → publish. |
| **Retry** | Tự chạy lại task lỗi. |
| **Alert / notification** | Báo khi job thất bại hoặc data quality bất thường. |
| **Pipeline status** | Theo dõi queued/running/failed/success. |
| **Workflow history** | Xem các lần chạy trước và log tương ứng. |
| **7** | **Data Quality & Statistical Profiling** | **Schema validation** | Kiểm tra đúng datatype, field bắt buộc và cấu trúc dữ liệu. |
| **Validity** | Phát hiện record không hợp lệ. |
| **Profiling** | Sinh thống kê tự động cho dataset. |
| **Distribution analysis** | Xem phân phối class, category, value, metadata... |
| **Class imbalance** | Phát hiện class quá ít/quá nhiều. |
| **Statistical anomaly** | Phát hiện distribution hoặc sample statistic bất thường. |
| **Drift detection** | Phát hiện distribution mới khác version/data cũ. |
| **Quality score** | Tạo điểm chất lượng tổng thể cho dataset. |
| **Quality history** | Theo dõi chất lượng thay đổi theo version/thời gian. |
| **8** | **AI Data Processing / Auto-label** | **Auto-label** | Data tự động chạy qua pipeline generate nhãn do người dùng sử dụng, define |
| **Pseudo-labeling** | Sinh label tự động từ model để mở rộng training data. |
| **Confidence score** | Lưu confidence để ưu tiên sample cần review. |
| **Model/prompt tracking** | Biết label được tạo bởi model và prompt version nào. |
| **9** | **Annotation & Label Workflow Management** | **Ontology management** | Quản lý category, class hierarchy, entity type... |
| **Label schema** | Định nghĩa bbox, polygon, classification, NER, text, relation... |
| **Annotation project** | Tạo project labeling cho một dataset/task. |
| **Task assignment** | Phân sample cho từng annotator/team. |
| **AI-assisted annotation** | Annotator chỉnh pre-label từ AI hoặc tự gán nhãn, tạo nhãn mới cho data. |
| **Annotation QA** | Phát hiện missing label, invalid bbox, ontology violation... |
| **Annotator analytics** | Theo dõi và đánh gía chất lượng labeling của từng version model AI hoặc của team gán nhãn. |
| **10** | **Data Curation & Sample Intelligence** | **Near / Exact duplicate detection** | Tìm sample gần trùng hoặc trùng nhau hoàn toàn. |
| **Semantic similarity** | Tìm sample có nội dung/ngữ nghĩa tương tự. |
| **Embedding indexing** | Tạo embedding index phục vụ search và curation. |
| **Mislabeled candidate detection** | Tìm sample có khả năng label sai. |
| **Curation rule / query** | Lọc dataset theo criteria để tạo subset chất lượng cao. |
| **11** | **Dataset Slicing, Splits, Golden Sets & Benchmark** | **Golden set** | Tập dữ liệu nhỏ, chất lượng rất cao làm chuẩn đánh giá. |
| **Stratified split** | Giữ phân phối class giữa các split. |
| **Group split** | Không để cùng user/patient/document/source xuất hiện ở hai split. |
| **Temporal split** | Train bằng dữ liệu quá khứ, test bằng dữ liệu tương lai. |
| **Leakage detection** | Phát hiện sample giống/trùng giữa train và test. |
| **Benchmark suite** | Tập hợp nhiều slice/scenario để benchmark model |
| **Evaluation protocol** | Cố định dataset version + split + metric + config để so sánh công bằng. |
| **12** | **Synthetic Data & Dataset Preparation** | **Synthetic sample generation** | Sinh text/image/document/tabular data nhân tạo. |
| **Synthetic label generation** | Sinh cả sample và ground-truth label tương ứng. |
| **Augmentation** | Crop, rotate, noise, paraphrase, transform... |
| **Class balancing** | Tăng dữ liệu cho class thiếu. |
| **Rare-case generation** | Sinh thêm edge cases khó thu thập ngoài đời. |
| **Synthetic QC** | Lọc dữ liệu synthetic lỗi, duplicate, unrealistic. |
| **Synthetic provenance** | Lưu model, prompt, seed, generation config. |
| **Dataset preparation recipe** | Lưu recipe preprocess/augment để tái lập dataset. |
| **13** | **Dataset Documentation, Visualization & Reuse** | **Dataset Card** | Mô tả dataset theo format thống nhất. |
| **Source documentation** | Ghi nguồn gốc dữ liệu. |
| **Intended use** | Mô tả dataset dùng cho task nào. |
| **Limitations / bias** | Ghi limitation, coverage gap, known bias. |
| **Schema documentation** | Mô tả từng field/column. |
| **Ontology documentation** | Mô tả class/label taxonomy. |
| **Dataset viewer** | Xem sample trực tiếp trên Hub. |
| **Distribution visualization** | Xem biểu đồ class, metadata và thống kê dataset. |
| **14** | **Dataset Observability, Issues & Feedback Loop** | **Dataset monitoring** | Theo dõi health của dataset đang sử dụng. |
| **Label monitoring** | Theo dõi chất lượng và thay đổi label. |
| **Pipeline monitoring** | Theo dõi ingestion/processing/annotation pipeline. |
| **Downstream feedback** | Nhận lỗi từ training/evaluation/production. |
| **Error analysis** | Gom false positive/false negative/model failure về dataset. |
| **Feedback-to-version loop** | Feedback → sửa data/label → publish dataset version mới. |
| **15** | **Sharing, Collaboration & Platform Ops** | **Internal sharing** | Chia sẻ dataset giữa team/project. |
| **Dataset portal** | Giao diện tập trung để browse và request dataset. |
| **Marketplace** | Publish dataset cho nhiều nhóm sử dụng. |
| **Comments / collaboration** | Comment, review, discussion trên dataset/sample. |
| **API / SDK / CLI** | Quản lý Dataset Hub bằng code. |
| **Git / CI-CD integration** | Dataset config/version gắn với development workflow. |
| **Compute management** | Quản lý resource cho ETL, VLM/LLM inference, curation. |
| **Quota / cost control** | Theo dõi storage, compute, labeling cost. |
| **Platform security** | SSO, secret management, network isolation... |
| **16** | **Downstream Consumption & Data Interoperability** | **Training export** | Đưa dataset trực tiếp sang ML training pipeline. |
| **Evaluation export** | Dùng dataset/slice làm eval hoặc benchmark. |
| **MLflow integration** | Gắn dataset version với experiment/model run. |
| **REST API** | Application khác truy cập dataset qua API. |
| **Streaming loader** | Train trên dataset quá lớn mà không cần tải toàn bộ. |
| **Format conversion** | Chuyển đổi format dữ liệu và annotation. |
| **Handoff to ML / GenAI applications** | Dataset được sử dụng cho training, RAG, fine-tuning, evaluation hoặc agent applications.z§ |


> **Cột "Tech stack" bên dưới đã được sửa ngày 2026-08-15 cho khớp
> [DECISIONS.md](./DECISIONS.md).** Bản đầu ghi Ceph + lakeFS + Iceberg + Kafka;
> cả bốn đều đã bị thay hoặc hoãn có chủ ý — xem cột ghi chú. Cột "Đã có" là
> trạng thái code thật, không phải kế hoạch.

| L1 mới | Thứ tự chức năng | Chức năng chính | Tech stack chính | Đã có | OSS cover | Mức phải tự code |
| --- | --- | --- | --- | --- | --- | --- |
| **1\. Data Ingestion, Engineering & Orchestration** | **1 + 5 + 6** | Connector, upload, batch, streaming, CDC, ETL, transform, DAG, retry, job history | **NiFi 2.10** điều phối source S3/HTTP vào bucket raw + FastAPI `/v1/ingest/commit`. **Kafka/Debezium hoãn** — chỉ thêm khi có nhu cầu streaming/CDC thật | 🔶 **~35%** | 🟢 **~80–90%** | **Thấp** |
| **2\. Storage, Dataset Versioning & Release** | **2 + 4** | Object/storage, structured/unstructured data, snapshot, branch, diff, rollback, release | **Viettel Cloud S3 thật** (bucket dùng chung, tách bằng prefix — không Ceph, #14) + **CAS + manifest** (không lakeFS, #6) + pyarrow/DuckDB. **Iceberg hoãn** tới ngưỡng §11 | 🔶 **~70%** | 🟢 **~75–90%** | **Thấp–TB** |
| **3\. Catalog, Governance, Documentation & Discovery** | **3 + phần lớn 13 + một phần 15** | Catalog, metadata, search, owner, lineage, policy, dataset card, documentation, discovery | OpenMetadata (structural read-only, #9) + PostgreSQL FTS | 🔴 **~10%** | 🟢 **~75–90%** | **Thấp–TB** |
| **4\. Data Quality & Observability** | **7 + 14** | Profiling, validity, distribution, drift, quality history, monitoring, alert | **DuckDB** cho structural gate + OpenMetadata + Evidently | 🔴 **~15%** | 🟡 **~60–75%** | **Trung bình** |
| **5\. Annotation & AI-assisted Labeling** | **8 + 9** | Auto-label, pseudo-label, ontology, schema, annotation, review, QA | CVAT + luồng auto-label của Vinh. Payload canonical nằm ở **CAS, không Iceberg** (#1, #2) | 🔴 **~5%** | 🟢/🟡 **~70–85%** | **Trung bình** |
| **6\. Data Curation & Sample Intelligence** | **10 + leakage detection của 11** | Duplicate, similarity, embedding search, outlier, mislabeled sample, curation | FiftyOne + pgvector → Qdrant khi >50M vector (#11) + Cleanlab | 🔴 **~5%** | 🟡 **~60–80%** | **Trung bình** |
| **7\. Dataset Splits, Golden Sets & Evaluation** | **phần còn lại của 11 + một phần 16** | train/val/test, golden set, benchmark, evaluation protocol, model linkage | MLflow + FiftyOne. Split đã vật chất hoá trong `members.parquet` | 🔶 **~20%** | 🟡 **~40–60%** | **Khá cao** |
| **8\. Synthetic Data & Dataset Preparation** | **12** | Synthetic data, augmentation, balancing, rare case, synthetic QC | Luồng gen data của team | 🔴 **0%** | 🔴 **~20–40%** | **Cao** |
| **9\. Platform, Sharing & Consumption** | **phần còn lại 15 + 16** | API/SDK/CLI, sharing, SSO, secrets, compute, export, loader, training/RAG handoff | Keycloak + HF Datasets + OSS infra | 🔴 **~10%** | 🟡 **~40–60%** | **Cao** |

### Cột "Đã có" là bản tóm tắt, không phải nguồn

Trạng thái ngày 2026-08-16, sau khi **Giai đoạn A đóng** — sprint 1–9, nghiệm thu
100k, và toàn bộ checklist nền móng ở §11 đã `[x]`.
**Nhà của trạng thái tính năng là [ARCHITECTURE.md §11](./ARCHITECTURE.md)** —
ở đó có checklist từng hạng mục kèm ghi chú. Cột trên chỉ là lát cắt theo chức
năng sản phẩm để đọc cùng bảng danh mục; khi hai chỗ lệch nhau thì §11 đúng.
