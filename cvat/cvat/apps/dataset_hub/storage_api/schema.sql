-- Tầng lưu trữ theo VERSIONING.md: T0 landing -> T3 ghi bảng -> đóng gói version.
--
-- Hai nguyên tắc cần nhớ khi đọc file này:
--
--   `blobs` mô tả BYTE, `images` mô tả THUỘC TÍNH ẢNH của byte đó, và
--   `image_aliases` mô tả LẦN NỘP. Nộp lại cùng một tấm ảnh thêm một dòng alias
--   và không thêm byte nào trên object store.
--
-- Vì sao tách `blobs` khỏi `images`: nhãn (JSONL/Parquet), video, tài liệu cũng
-- đi qua đúng đường ống đó — chỉ khác bước probe. Gộp chung vào `images` thì
-- width/height/phash64 phải cho nullable, tức mất luôn lưới an toàn đang bắt lỗi
-- probe. Mỗi loại dữ liệu mới là một bảng mở rộng, không phải vài cột rỗng.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ═══════════════ 0. DATASETS — metadata mức bộ dữ liệu ═══════════════════════
-- Phỏng theo dataset card của HuggingFace, nhưng chỉ giữ những field mà CON
-- NGƯỜI quyết định. Mọi thứ suy ra được từ dữ liệu (đã đủ nhãn chưa, sẵn sàng
-- train chưa) nằm ở view `dataset_readiness` cuối file —
-- lưu cứng thì sai ngay khoảnh khắc ai đó thêm một ảnh mà quên cập nhật.
--
-- Từ vựng nhiều giá trị dùng TEXT[] + GIN chứ không JSONB: `tags @> ARRAY['x']`
-- vừa có index vừa có kiểu, nhét list chuỗi vào JSONB không được gì thêm.
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id   UUID PRIMARY KEY,
    slug         TEXT NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)?$'),
    pretty_name  TEXT NOT NULL,
    owner        TEXT NOT NULL,

    -- Chủ ý của người, không phải trạng thái tính ra được.
    status     TEXT NOT NULL DEFAULT 'draft'
               CHECK (status IN ('draft', 'published', 'deprecated', 'disabled')),
    -- 'restricted'/'confidential' = mức nhạy cảm cao hơn 'private' (khớp yêu cầu
    -- phân loại Công khai/Nội bộ/Hạn chế/Mật của checklist governance SRC-06),
    -- hiện chỉ dùng để hiển thị/cảnh báo — chưa gắn logic enforce access riêng.
    visibility TEXT NOT NULL DEFAULT 'private'
               CHECK (visibility IN ('private', 'internal', 'public', 'restricted', 'confidential')),
    gated      TEXT NOT NULL DEFAULT 'none'
               CHECK (gated IN ('none', 'auto', 'manual')),
    -- SYN-01: dataset toàn bộ/một phần do model sinh ra (không phải thu thập
    -- thật) phải tự khai báo — không có cách tự động phát hiện.
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,

    license              TEXT,
    task_categories      TEXT[] NOT NULL DEFAULT '{}',
    languages            TEXT[] NOT NULL DEFAULT '{}',
    tags                 TEXT[] NOT NULL DEFAULT '{}',
    annotations_creators TEXT[] NOT NULL DEFAULT '{}',

    description   TEXT NOT NULL DEFAULT '',
    card_markdown TEXT,
    metadata      JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE datasets ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS is_synthetic BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS dataset_links (
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    source_dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (dataset_id, source_dataset_id),
    CHECK (dataset_id <> source_dataset_id)
);
CREATE INDEX IF NOT EXISTS dataset_links_source_idx ON dataset_links(source_dataset_id);

CREATE INDEX IF NOT EXISTS datasets_status_idx ON datasets (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS datasets_tags_idx ON datasets USING GIN (tags);
CREATE INDEX IF NOT EXISTS datasets_tasks_idx ON datasets USING GIN (task_categories);
CREATE INDEX IF NOT EXISTS datasets_metadata_idx ON datasets USING GIN (metadata jsonb_path_ops);
CREATE INDEX IF NOT EXISTS datasets_name_trgm_idx
    ON datasets USING GIN (pretty_name gin_trgm_ops);

-- ═══════════════ 0b. Trash — soft delete với hạn 7 ngày ══════════════════════
-- deleted_at NOT NULL = đang ở Trash (đóng vai trò boolean, không cần cột
-- riêng). delete_at = deleted_at + 7 ngày, mốc PURGE ĐƯỢC PHÉP xảy ra — không
-- có job nào tự xoá khi qua mốc này, chỉ là điều kiện route POST .../purge
-- kiểm tra ở server (routers/datasets.py). Không dùng cột `status` hiện có:
-- status là lựa chọn VÒNG ĐỜI con người chọn qua PATCH (draft/published/
-- deprecated/disabled) — một trục khác, và form edit hiện có cho phép PATCH
-- status tự do qua dropdown; nếu trash mượn status thì "un-delete" vô tình
-- xảy ra bằng cách đổi dropdown, bỏ qua flow restore/audit riêng.
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS delete_at TIMESTAMPTZ;

ALTER TABLE datasets DROP CONSTRAINT IF EXISTS datasets_trash_consistency_check;
ALTER TABLE datasets ADD CONSTRAINT datasets_trash_consistency_check
    CHECK ((deleted_at IS NULL) = (delete_at IS NULL));

-- Trash listing lọc WHERE deleted_at IS NOT NULL, sort theo delete_at (dataset
-- quá hạn sớm nhất lên trước) — partial index vì phần lớn dataset KHÔNG ở
-- Trash, index đầy đủ trên toàn bảng phí chỗ vô ích.
CREATE INDEX IF NOT EXISTS datasets_trash_idx
    ON datasets (delete_at) WHERE deleted_at IS NOT NULL;

-- ═══════════════ 0c. USERS — danh tính gọi API ═══════════════════════════════
-- API key là bí mật DUY NHẤT hiện ra lúc tạo user (xem storage_api/auth.py) —
-- bảng này chỉ giữ hash, không giữ được key gốc dù DB có bị đọc trộm. is_admin
-- thấy toàn bộ dataset của mọi user; quyền theo TỪNG dataset cho user khác chủ
-- sở hữu nằm ở bảng dataset_members (mục 0e bên dưới), không ở đây.
CREATE TABLE IF NOT EXISTS users (
    user_id      UUID PRIMARY KEY,
    display_name TEXT NOT NULL UNIQUE,
    -- NULL = user chưa có key dùng được (vd backfill từ owner cũ trước khi
    -- admin cấp lại key thật). Một key thật không bao giờ khớp NULL qua so
    -- sánh bằng, nên không cần giá trị giả để né UNIQUE.
    api_key_hash BYTEA UNIQUE CHECK (api_key_hash IS NULL OR octet_length(api_key_hash) = 32),
    is_admin     BOOLEAN NOT NULL DEFAULT FALSE,
    -- nullable timestamp thay vì boolean is_disabled — cùng quy ước với
    -- superseded_by/claimed_at/quarantined_at đã dùng trong file này.
    disabled_at  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS users_api_key_hash_idx ON users (api_key_hash)
    WHERE disabled_at IS NULL AND api_key_hash IS NOT NULL;

CREATE TABLE IF NOT EXISTS training_plans (
    id UUID PRIMARY KEY,
    created_by UUID REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    payload JSONB NOT NULL
);

-- Token tạm cho job training tải dữ liệu thay mặt admin đã bấm chạy. Hub không
-- giữ API key gốc (chỉ hash) nên không thể truyền key của người đó; token này
-- chỉ đọc đúng các cặp dataset/version của plan, hết hạn và bị thu hồi khi job xong.
CREATE TABLE IF NOT EXISTS training_scripts (
    id UUID PRIMARY KEY,
    created_by UUID REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    payload JSONB NOT NULL,
    sync_result JSONB,
    launch_error TEXT,
    token_hash BYTEA UNIQUE,
    token_expires_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS training_run_tokens (
    token_hash BYTEA PRIMARY KEY,
    plan_id UUID NOT NULL REFERENCES training_plans(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    sources JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS training_run_tokens_plan_idx ON training_run_tokens (plan_id, created_at DESC);

CREATE TABLE IF NOT EXISTS training_run_deletions (
    run_name TEXT PRIMARY KEY,
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    deleted_by UUID REFERENCES users(user_id) ON DELETE SET NULL
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS cvat_user_id BIGINT UNIQUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS keycloak_subject UUID UNIQUE;

-- Vô hiệu hoá tài khoản chạm 2 hệ thống không chung transaction được (Hub rồi
-- CVAT), nên mốc "đã khoá xong bên CVAT" phải ghi riêng: PATCH sang CVAT có
-- retry nội bộ, một lần timeout vẫn có thể đã kịp áp dụng, nên KHÔNG suy ra
-- tiến độ từ disabled_at. NULL kèm disabled_at NOT NULL = còn dở, bấm Xoá lại
-- sẽ chạy tiếp đúng phần còn thiếu (db/auth.py::disable_user).
ALTER TABLE users ADD COLUMN IF NOT EXISTS cvat_disabled_at TIMESTAMPTZ;

-- ═══════════════ 0d. datasets.owner: TEXT tự do -> FK user thật ══════════════
-- Dữ liệu owner hiện có toàn là datatest ("tester", "nifi", ...) — đổi THẲNG
-- một lần, không giữ 2 cột song song qua nhiều bước (khác cách làm với
-- superseded_by/dataset_id vốn phải giữ tương thích ngược cho dữ liệu thật).
--
-- Backfill: mỗi giá trị owner DISTINCT hiện có -> đúng 1 user, chưa có API key
-- dùng được — admin thật cấp lại key sau nếu cần dùng tài khoản đó tiếp.
-- Idempotent qua ON CONFLICT, an toàn khi schema.sql chạy lại mỗi lần khởi
-- động (xem database.py::open()).
DO $$
BEGIN
    LOCK TABLE datasets IN ACCESS EXCLUSIVE MODE;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'datasets' AND column_name = 'owner'
    ) THEN
        INSERT INTO users (user_id, display_name, is_admin)
        SELECT gen_random_uuid(), owner, FALSE
        FROM (SELECT DISTINCT owner FROM datasets) AS distinct_owners
        ON CONFLICT (display_name) DO NOTHING;

        ALTER TABLE datasets ADD COLUMN IF NOT EXISTS owner_id UUID;
        UPDATE datasets d SET owner_id = u.user_id
        FROM users u WHERE u.display_name = d.owner AND d.owner_id IS NULL;

        ALTER TABLE datasets ALTER COLUMN owner_id SET NOT NULL;
        ALTER TABLE datasets DROP COLUMN owner;
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'datasets_owner_id_fkey' AND conrelid = 'datasets'::regclass
    ) THEN
        ALTER TABLE datasets
            ADD CONSTRAINT datasets_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES users (user_id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS datasets_owner_id_idx ON datasets (owner_id);

-- ═══════════════ 0e. DATASET_MEMBERS — chia sẻ dataset theo user ═════════════
-- owner_id (ở bảng datasets) là NGƯỜI DUY NHẤT có toàn quyền — bảng này chỉ
-- thêm quyền cho user KHÁC owner, nên owner không có dòng ở đây (tra role của
-- owner phải luôn qua datasets.owner_id trước, xem deps.py::require_owner).
-- PK composite (dataset_id, user_id): mỗi user tối đa 1 role trên 1 dataset —
-- đổi quyền là UPDATE tại chỗ, không phải thêm dòng rồi phải dọn dòng cũ.
-- editor CHỈ KHÔNG được xoá dataset và không được sửa bảng này (không tự thêm
-- người khác) — hai việc đó luôn kiểm owner_id/is_admin trực tiếp, không đi
-- qua role đọc từ bảng này (xem routers/datasets.py: list/upsert/remove_member).
CREATE TABLE IF NOT EXISTS dataset_members (
    dataset_id UUID NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    user_id    UUID NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN ('viewer', 'editor')),
    added_by   UUID NOT NULL REFERENCES users (user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (dataset_id, user_id)
);

-- Chiều tra cứu ngược với PK: "user này là member của những dataset nào" —
-- search_datasets() cần chiều này để gộp vào kết quả ngoài owner_id.
CREATE INDEX IF NOT EXISTS dataset_members_user_id_idx ON dataset_members (user_id);
ALTER TABLE dataset_members ADD COLUMN IF NOT EXISTS workforce_grant BOOLEAN NOT NULL DEFAULT false;

-- ═══════════════ 0e. Audit log (SEC-09/AUD-02) ═════════════════════════════
-- Chỉ ghi các hành động QUẢN TRỊ/THAY ĐỔI QUYỀN thật sự nhạy cảm (tạo/xoá
-- dataset, thêm/xoá/đổi role member, tạo user) — KHÔNG log mọi request GET,
-- không phải access log đầy đủ kiểu web server. actor_id có thể NULL vì
-- service key (NiFi) không gắn với user thật nào. Không có UPDATE/DELETE nào
-- trong code cho bảng này — append-only là chủ đích (không dễ sửa, đúng tinh
-- thần AUD-01), thực thi bằng quy ước ở tầng ứng dụng, KHÔNG có REVOKE
-- UPDATE/DELETE ở DB (chưa tách role DB riêng cho việc này).
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id    BIGSERIAL PRIMARY KEY,
    at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actor_id    UUID REFERENCES users (user_id),
    action      TEXT NOT NULL,
    dataset_id  UUID REFERENCES datasets (dataset_id) ON DELETE SET NULL,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS audit_log_dataset_id_idx ON audit_log (dataset_id, at DESC);
CREATE INDEX IF NOT EXISTS audit_log_at_idx ON audit_log (at DESC);
CREATE INDEX IF NOT EXISTS audit_log_actor_idx ON audit_log (actor_id, at DESC);

-- Nhật ký hệ thống: dataset_id giữ nguyên sau khi dataset bị xoá cứng (FK cũ
-- ON DELETE SET NULL làm mất dấu chính dòng "dataset.deleted"). Trigger chặn
-- UPDATE, chỉ cho DELETE dòng đã quá hạn lưu 1 năm; setting maintenance chỉ
-- dùng để DB test cô lập tự dọn, code production không bật.
ALTER TABLE audit_log DROP CONSTRAINT IF EXISTS audit_log_dataset_id_fkey;
CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (OLD.at < now() - interval '1 year'
            OR current_setting('dataset_hub.audit_maintenance', true) = 'on') THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit log rows are append-only (% on %)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();

-- ═══════════════ 0f. Quy trình phê duyệt publish (GOV-10) ═══════════════════
-- Phạm vi CHỈ chặn status: draft -> published qua PATCH. Các chuyển trạng thái
-- khác (published -> deprecated/disabled, hoặc lùi về draft) KHÔNG qua cổng
-- này — checklist GOV-10 chỉ nói "publish", không nói toàn bộ vòng đời.
CREATE TABLE IF NOT EXISTS publish_requests (
    request_id   UUID PRIMARY KEY,
    dataset_id   UUID NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    requested_by UUID NOT NULL REFERENCES users (user_id),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by  UUID REFERENCES users (user_id),
    reviewed_at  TIMESTAMPTZ,
    note         TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS publish_requests_dataset_id_idx
    ON publish_requests (dataset_id, requested_at DESC);

-- Một dataset chỉ có tối đa 1 request đang chờ duyệt tại một thời điểm —
-- tránh owner spam nhiều request pending song song.
CREATE UNIQUE INDEX IF NOT EXISTS publish_requests_one_pending_idx
    ON publish_requests (dataset_id) WHERE status = 'pending';

-- ═══════════════ 0b. Từ vựng nhãn — task quyết định format nào hợp lệ ════════
-- Đây là thứ biến "chọn detection" thành "bắt buộc nộp một file COCO chung".
-- Tách làm hai bảng vì cardinality thuộc về ĐỊNH DẠNG chứ không thuộc về task:
-- COCO là một file chung cho cả bộ, YOLO là một .txt cho mỗi ảnh. Cùng task
-- object-detection nhưng hai cách nộp hoàn toàn khác nhau.
CREATE TABLE IF NOT EXISTS annotation_formats (
    annotation_format TEXT PRIMARY KEY,
    label             TEXT NOT NULL,
    media_type        TEXT NOT NULL,
    cardinality       TEXT NOT NULL CHECK (cardinality IN ('single_file', 'per_asset')),
    file_extensions   TEXT[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS task_definitions (
    task            TEXT PRIMARY KEY,
    label           TEXT NOT NULL,
    category        TEXT NOT NULL,
    modalities      TEXT[] NOT NULL DEFAULT '{}',
    allowed_formats TEXT[] NOT NULL CHECK (cardinality(allowed_formats) > 0),
    default_format  TEXT NOT NULL,
    sort_order      INTEGER NOT NULL DEFAULT 100
);

INSERT INTO annotation_formats (annotation_format, label, media_type, cardinality, file_extensions)
VALUES
    ('coco',    'COCO JSON',       'application/json',      'single_file', '{.json}'),
    ('yolo',    'YOLO TXT',        'text/plain',            'per_asset',   '{.txt}'),
    ('voc-xml', 'Pascal VOC XML',  'application/xml',       'per_asset',   '{.xml}'),
    ('mask-png','Mask PNG',        'image/png',             'per_asset',   '{.png}'),
    ('jsonl',   'JSON Lines',      'application/x-ndjson',  'single_file', '{.jsonl,.ndjson}'),
    ('csv',     'CSV',             'text/csv',              'single_file', '{.csv}'),
    ('parquet', 'Parquet',         'application/vnd.apache.parquet', 'single_file', '{.parquet}')
ON CONFLICT (annotation_format) DO UPDATE
SET label = EXCLUDED.label,
    media_type = EXCLUDED.media_type,
    cardinality = EXCLUDED.cardinality,
    file_extensions = EXCLUDED.file_extensions
-- WHERE là bắt buộc: không có nó thì mỗi lần API khởi động là ghi lại cả bảng.
WHERE (annotation_formats.label, annotation_formats.media_type,
       annotation_formats.cardinality, annotation_formats.file_extensions)
   IS DISTINCT FROM
      (EXCLUDED.label, EXCLUDED.media_type,
       EXCLUDED.cardinality, EXCLUDED.file_extensions);

INSERT INTO task_definitions (task, label, category, modalities, allowed_formats, default_format, sort_order)
VALUES
    -- Multimodal
    ('key-information-extraction', 'Key Information Extraction', 'Multimodal', '{image,text}', '{coco}', 'coco', 9),
    ('image-text-to-text',        'Image-Text-to-Text',        'Multimodal', '{image,text}', '{jsonl,parquet}',        'jsonl',   10),
    ('visual-question-answering', 'Visual Question Answering', 'Multimodal', '{image,text}', '{jsonl,parquet,coco}',   'jsonl',   11),
    ('visual-document-retrieval', 'Visual Document Retrieval', 'Multimodal', '{image,text}', '{jsonl,parquet}',        'jsonl',   12),
    -- Computer Vision
    ('object-detection',          'Object Detection',          'Computer Vision', '{image}', '{coco,yolo,voc-xml}',    'coco',    20),
    ('text-recognition',          'Nhận dạng chữ (OCR)',         'Computer Vision', '{image,text}', '{jsonl,coco}',          'jsonl',   29),
    ('image-classification',      'Image Classification',      'Computer Vision', '{image}', '{coco,jsonl,csv}',       'jsonl',   21),
    ('image-segmentation',        'Image Segmentation',        'Computer Vision', '{image}', '{coco,mask-png}',        'coco',    22),
    ('depth-estimation',          'Depth Estimation',          'Computer Vision', '{image}', '{mask-png,parquet}',     'mask-png',23),
    ('image-to-image',            'Image-to-Image',            'Computer Vision', '{image}', '{jsonl,parquet}',        'jsonl',   24),
    ('video-classification',      'Video Classification',      'Computer Vision', '{video}', '{jsonl,csv}',            'jsonl',   25),
    -- Audio
    ('automatic-speech-recognition', 'Nhận dạng giọng nói (ASR)', 'Audio', '{audio,text}', '{jsonl,csv}',          'jsonl',   30),
    ('image-feature-extraction',  'Image Feature Extraction',  'Computer Vision', '{image}', '{parquet}',              'parquet', 28),
    -- NLP
    ('text-classification',       'Text Classification',       'Natural Language Processing', '{text}', '{jsonl,csv,parquet}', 'jsonl', 40),
    ('token-classification',      'Token Classification',      'Natural Language Processing', '{text}', '{jsonl,parquet}',     'jsonl', 41),
    ('table-question-answering',  'Table Question Answering',  'Natural Language Processing', '{text,tabular}', '{jsonl,parquet}', 'jsonl', 42),
    ('question-answering',        'Question Answering',        'Natural Language Processing', '{text}', '{jsonl,parquet}',     'jsonl', 43),
    ('zero-shot-classification',  'Zero-Shot Classification',  'Natural Language Processing', '{text}', '{jsonl,csv}',         'jsonl', 44),
    ('translation',               'Translation',               'Natural Language Processing', '{text}', '{jsonl,csv,parquet}', 'jsonl', 45),
    ('summarization',             'Summarization',             'Natural Language Processing', '{text}', '{jsonl,parquet}',     'jsonl', 46),
    ('text-generation',           'Text Generation',           'Natural Language Processing', '{text}', '{jsonl,parquet}',     'jsonl', 47),
    ('text-to-text',              'Text-to-Text',              'Natural Language Processing', '{text}', '{jsonl,csv,parquet}', 'jsonl', 48),
    ('fill-mask',                 'Fill-Mask',                 'Natural Language Processing', '{text}', '{jsonl,parquet}',     'jsonl', 49)
ON CONFLICT (task) DO UPDATE
SET label = EXCLUDED.label,
    category = EXCLUDED.category,
    modalities = EXCLUDED.modalities,
    allowed_formats = EXCLUDED.allowed_formats,
    default_format = EXCLUDED.default_format,
    sort_order = EXCLUDED.sort_order
WHERE (task_definitions.label, task_definitions.category, task_definitions.modalities,
       task_definitions.allowed_formats, task_definitions.default_format,
       task_definitions.sort_order)
   IS DISTINCT FROM
      (EXCLUDED.label, EXCLUDED.category, EXCLUDED.modalities,
       EXCLUDED.allowed_formats, EXCLUDED.default_format, EXCLUDED.sort_order);

-- Chỉ các loại nhãn chính hiện trong danh sách chọn của UI; loại khác API vẫn nhận.
ALTER TABLE task_definitions ADD COLUMN IF NOT EXISTS selectable BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE task_definitions
SET selectable = task = ANY(ARRAY['object-detection', 'image-segmentation', 'image-classification',
    'text-recognition', 'key-information-extraction', 'visual-question-answering', 'image-text-to-text',
    'automatic-speech-recognition'])
WHERE selectable IS DISTINCT FROM (task = ANY(ARRAY['object-detection', 'image-segmentation', 'image-classification',
    'text-recognition', 'key-information-extraction', 'visual-question-answering', 'image-text-to-text',
    'automatic-speech-recognition']));

-- ═══════════════ 1. BLOBS — một dòng cho mỗi nội dung duy nhất ═══════════════
-- content_sha256 là bytea 32B chứ không phải hex 64 ký tự: index nhỏ đi một nửa
-- ở 10M dòng, và đây là khoá bị probe mỗi lần ingest nên nó phải nhỏ.
CREATE TABLE IF NOT EXISTS blobs (
    content_sha256 BYTEA PRIMARY KEY CHECK (octet_length(content_sha256) = 32),
    seq            BIGSERIAL NOT NULL UNIQUE,
    -- `kind` quyết định probe nào chạy và blob nằm dưới segment CAS nào
    -- (image -> img/, audio -> aud/, annotation -> ann/). s3_key mới là nguồn
    -- chân lý về vị trí thật; không chỗ nào được tính lại key từ hash.
    kind           TEXT NOT NULL CHECK (kind IN ('image', 'audio', 'annotation')),
    s3_bucket      TEXT NOT NULL,
    s3_key         TEXT NOT NULL,
    size_bytes     BIGINT NOT NULL CHECK (size_bytes >= 0),
    mime           TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('active', 'corrupt', 'pii_blocked', 'deleted')),
    first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ingest_date    DATE NOT NULL
);

-- `seq` là định danh đơn điệu dùng cho manifest: sắp xếp được và delta-encode
-- được, nên members.parquet nhỏ hơn một bậc so với việc lưu sha256 thô.
CREATE INDEX IF NOT EXISTS blobs_kind_seq_idx
    ON blobs (kind, seq) WHERE status = 'active';

CREATE INDEX IF NOT EXISTS blobs_ingest_date_idx
    ON blobs (ingest_date);

ALTER TABLE blobs DROP CONSTRAINT IF EXISTS blobs_kind_check;
ALTER TABLE blobs ADD CONSTRAINT blobs_kind_check
    CHECK (kind IN ('image', 'audio', 'annotation'));

ALTER TABLE blobs DROP CONSTRAINT IF EXISTS blobs_size_bytes_check;
ALTER TABLE blobs ADD CONSTRAINT blobs_size_bytes_check CHECK (size_bytes >= 0);

-- Mở rộng visibility cho DB đã tồn tại từ trước (CREATE TABLE IF NOT EXISTS ở
-- trên không áp lại CHECK constraint mới cho bảng đã có).
ALTER TABLE datasets DROP CONSTRAINT IF EXISTS datasets_visibility_check;
ALTER TABLE datasets ADD CONSTRAINT datasets_visibility_check
    CHECK (visibility IN ('private', 'internal', 'public', 'restricted', 'confidential'));

-- ═══════════════ 1b. Migration tại chỗ: images cũ -> blobs + images ═══════════
-- Chạy được trên DB đã có dữ liệu và trên DB trống. Nhận diện shape cũ bằng sự
-- tồn tại của cột images.s3_key. Giữ nguyên PK nên FK của image_aliases không
-- phải đụng tới, và giữ nguyên giá trị `seq` vì manifest cũ tham chiếu nó.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'images' AND column_name = 's3_key'
    ) THEN
        INSERT INTO blobs (
            content_sha256, seq, kind, s3_bucket, s3_key,
            size_bytes, mime, status, first_seen_at, ingest_date
        )
        SELECT content_sha256, seq, 'image', s3_bucket, s3_key,
               size_bytes, mime, status, first_seen_at, ingest_date
        FROM images
        ON CONFLICT (content_sha256) DO NOTHING;

        PERFORM setval(
            pg_get_serial_sequence('blobs', 'seq'),
            GREATEST((SELECT coalesce(max(seq), 1) FROM blobs), 1)
        );

        -- DROP COLUMN kéo theo mọi index phụ thuộc (images_active_seq_idx,
        -- images_ingest_date_idx, images_phash_idx cũ) — không phải drop tay.
        ALTER TABLE images
            DROP COLUMN seq,
            DROP COLUMN s3_bucket,
            DROP COLUMN s3_key,
            DROP COLUMN size_bytes,
            DROP COLUMN mime,
            DROP COLUMN status,
            DROP COLUMN first_seen_at,
            DROP COLUMN ingest_date;

        ALTER TABLE images
            ADD CONSTRAINT images_content_sha256_fkey
            FOREIGN KEY (content_sha256) REFERENCES blobs (content_sha256);
    END IF;
END $$;

-- ═══════════════ 2. IMAGES — phần chỉ ảnh mới có ═══════════════
CREATE TABLE IF NOT EXISTS images (
    content_sha256 BYTEA PRIMARY KEY REFERENCES blobs (content_sha256),
    width          INTEGER NOT NULL CHECK (width > 0),
    height         INTEGER NOT NULL CHECK (height > 0),
    channels       INTEGER NOT NULL CHECK (channels > 0),
    phash64        BIGINT NOT NULL,
    exif           JSONB NOT NULL DEFAULT '{}'::jsonb,
    capture_ts     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS images_phash_idx ON images (phash64);

-- Stored dimensions describe source pixels; annotation coordinates follow EXIF display orientation.
CREATE OR REPLACE VIEW display_images AS
SELECT content_sha256,
       CASE WHEN exif->>'Orientation' IN ('5', '6', '7', '8') THEN height ELSE width END AS width,
       CASE WHEN exif->>'Orientation' IN ('5', '6', '7', '8') THEN width ELSE height END AS height,
       channels, phash64, exif, capture_ts
FROM images;

-- ═══════════════ 3. IMAGE_ALIASES — một dòng cho mỗi lần nộp ═══════════════
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS working_base_version TEXT;
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS working_revert_version TEXT;
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS working_generation BIGINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS image_aliases (
    alias_id       UUID PRIMARY KEY,
    content_sha256 BYTEA NOT NULL REFERENCES blobs (content_sha256),
    dataset_id     UUID NOT NULL,
    source_system  TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    original_path  TEXT,
    landing_key    TEXT NOT NULL,
    batch_id       TEXT NOT NULL,
    attrs          JSONB NOT NULL DEFAULT '{}'::jsonb,
    ingested_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ingest_date    DATE NOT NULL,
    -- Một object landing chỉ được commit một lần cho một dataset. Đây là thứ
    -- khiến việc phát lại nguyên một batch không sinh alias trùng.
    UNIQUE (dataset_id, landing_key)
);

-- NULL = alias đang active (thành viên sống của dataset). Không NULL = một
-- alias KHÁC, cùng dataset_id + original_name nhưng khác content_sha256, đã
-- nộp sau và thay thế nó — dòng cũ vẫn giữ nguyên (audit trail), chỉ ngừng
-- được tính là thành viên. Thêm bằng ALTER TABLE (không khai lúc CREATE TABLE)
-- vì FK trỏ về chính bảng chỉ hợp lệ sau khi bảng đã tồn tại.
--
-- Cố ý KHÁC cách `annotation_sets` biểu diễn "active" (suy luận qua
-- `NOT EXISTS (... newer.supersedes = s.annotation_set_id)`, không cột riêng
-- — xem dataset_readiness/_member_statement): image_aliases bị tra "active"
-- ở nhiều hot path tần suất cao hơn hẳn (search, resolve_asset_references,
-- ingest mỗi batch), nên denormalize thành cột + partial index tra thẳng,
-- thay vì subquery NOT EXISTS lặp lại trong những câu đã compose nhiều JOIN.
-- Không phải 2 quy ước ngẫu nhiên lệch nhau — là 2 lựa chọn khác nhau cho 2
-- tải truy vấn khác nhau.
ALTER TABLE image_aliases ADD COLUMN IF NOT EXISTS discarded_at TIMESTAMPTZ;

ALTER TABLE image_aliases
    ADD COLUMN IF NOT EXISTS superseded_by UUID REFERENCES image_aliases (alias_id);

-- Backfill một lần: trước khi có cột này, nộp lại cùng original_name (kể cả
-- cùng content_sha256 — batch benchmark chạy lại nhiều lần là ví dụ thật) để
-- lại NHIỀU alias active cho cùng (dataset_id, original_name), vi phạm bất
-- biến "tối đa 1 active" mà code Python giờ giả định luôn đúng. Giữ active
-- đúng 1 dòng — mới nhất theo ingested_at, hoà thì theo alias_id — còn lại
-- trỏ superseded_by về nó. Idempotent: dòng đã có superseded_by bị loại khỏi
-- CTE nguồn nên chạy lại không đổi gì thêm. first_value() cho mỗi dòng biết
-- luôn winner của chính nó, không cần CTE thứ hai + JOIN lại theo tên.
WITH ranked AS (
    SELECT alias_id,
           row_number() OVER w AS rank,
           first_value(alias_id) OVER w AS winner_id
    FROM image_aliases
    WHERE superseded_by IS NULL AND discarded_at IS NULL
    WINDOW w AS (
        PARTITION BY dataset_id, original_name
        ORDER BY ingested_at DESC, alias_id DESC
    )
)
UPDATE image_aliases a
SET superseded_by = r.winner_id
FROM ranked r
WHERE a.alias_id = r.alias_id AND r.rank > 1;

CREATE INDEX IF NOT EXISTS image_aliases_active_name_idx
    ON image_aliases (dataset_id, original_name) WHERE superseded_by IS NULL AND discarded_at IS NULL;

CREATE INDEX IF NOT EXISTS image_aliases_cursor_idx
    ON image_aliases (dataset_id, ingested_at DESC, alias_id DESC);

CREATE INDEX IF NOT EXISTS image_aliases_name_trgm_idx
    ON image_aliases USING GIN (original_name gin_trgm_ops);

CREATE INDEX IF NOT EXISTS image_aliases_attrs_idx
    ON image_aliases USING GIN (attrs jsonb_path_ops);

CREATE INDEX IF NOT EXISTS image_aliases_content_idx
    ON image_aliases (content_sha256);

-- (content_sha256, dataset_id) WHERE active: hỗ trợ tra "split gốc của ảnh
-- này TRONG dataset đang freeze" — mỗi member khi freeze_version() chạy
-- (db/db_versioning.py::_member_statement, cột original_split) tra đúng
-- pattern này, có thể hàng triệu lần cho một version lớn.
CREATE INDEX IF NOT EXISTS image_aliases_content_dataset_active_idx
    ON image_aliases (content_sha256, dataset_id) WHERE superseded_by IS NULL AND discarded_at IS NULL;

CREATE INDEX IF NOT EXISTS image_aliases_batch_idx
    ON image_aliases (batch_id);

-- ═══════════════ 4. ANNOTATION_SETS — one original-format artifact ════════════
CREATE TABLE IF NOT EXISTS annotation_sets (
    annotation_set_id    UUID PRIMARY KEY,
    dataset_id           UUID NOT NULL,
    content_sha256       BYTEA NOT NULL REFERENCES blobs (content_sha256),
    task                 TEXT NOT NULL,
    schema_version       TEXT,
    annotation_format    TEXT NOT NULL,
    media_type           TEXT NOT NULL,
    source_system        TEXT NOT NULL,
    original_name        TEXT NOT NULL,
    original_path        TEXT,
    landing_key          TEXT NOT NULL,
    created_by           TEXT NOT NULL,
    metadata             JSONB NOT NULL DEFAULT '{}'::jsonb,
    supersedes           UUID REFERENCES annotation_sets (annotation_set_id),
    review_status        TEXT NOT NULL DEFAULT 'accepted',
    reviewed_by          TEXT,
    reviewed_at          TIMESTAMPTZ,
    record_count         BIGINT NOT NULL DEFAULT 0 CHECK (record_count >= 0),
    asset_reference_count BIGINT NOT NULL CHECK (asset_reference_count >= 0),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (supersedes IS NULL OR supersedes <> annotation_set_id),
    UNIQUE (dataset_id, landing_key)
);

ALTER TABLE annotation_sets ADD COLUMN IF NOT EXISTS discarded_at TIMESTAMPTZ;

ALTER TABLE annotation_sets
    ADD COLUMN IF NOT EXISTS review_status TEXT NOT NULL DEFAULT 'accepted',
    ADD COLUMN IF NOT EXISTS reviewed_by TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
ALTER TABLE annotation_sets
    DROP CONSTRAINT IF EXISTS annotation_sets_review_status_check;
ALTER TABLE annotation_sets
    ADD CONSTRAINT annotation_sets_review_status_check
    CHECK (review_status IN ('pending', 'accepted', 'rejected'));

-- Existing JSONL sets remain readable, while new sets keep the uploaded format
-- and no longer depend on a canonical payload schema.
ALTER TABLE annotation_sets
    ADD COLUMN IF NOT EXISTS annotation_format TEXT,
    ADD COLUMN IF NOT EXISTS media_type TEXT;
-- WHERE là bắt buộc, không phải tối ưu: schema.sql chạy lại mỗi lần API khởi
-- động, và UPDATE không điều kiện sẽ ghi lại MỌI dòng mỗi lần (Postgres luôn
-- tạo tuple version mới kể cả khi giá trị không đổi). Đã đo: một lần restart
-- làm xmin của toàn bộ bảng nhảy và dead tuple vượt số dòng sống.
UPDATE annotation_sets
SET annotation_format = coalesce(annotation_format, 'canonical-jsonl'),
    media_type = coalesce(media_type, 'application/x-ndjson')
WHERE annotation_format IS NULL OR media_type IS NULL;
ALTER TABLE annotation_sets
    ALTER COLUMN annotation_format SET NOT NULL,
    ALTER COLUMN media_type SET NOT NULL,
    ALTER COLUMN schema_version DROP NOT NULL,
    ALTER COLUMN record_count SET DEFAULT 0;
ALTER TABLE annotation_sets
    DROP CONSTRAINT IF EXISTS annotation_sets_task_schema_version_fkey,
    DROP CONSTRAINT IF EXISTS annotation_sets_record_count_check;
ALTER TABLE annotation_sets
    ADD CONSTRAINT annotation_sets_record_count_check CHECK (record_count >= 0);

-- Index chết: `schema_version` giờ luôn NULL sau khi bỏ mô hình canonical.
DROP INDEX IF EXISTS annotation_sets_task_idx;
DROP INDEX IF EXISTS annotation_sets_qa_status_idx;

CREATE INDEX IF NOT EXISTS annotation_sets_metadata_idx
    ON annotation_sets USING GIN (metadata jsonb_path_ops);

CREATE INDEX IF NOT EXISTS annotation_sets_dataset_idx
    ON annotation_sets (dataset_id, created_at DESC);

CREATE INDEX IF NOT EXISTS annotation_sets_pending_review_idx
    ON annotation_sets (dataset_id, created_at DESC) WHERE review_status = 'pending';

CREATE INDEX IF NOT EXISTS annotation_sets_task_format_idx
    ON annotation_sets (task, annotation_format, created_at DESC);

CREATE INDEX IF NOT EXISTS annotation_sets_content_idx
    ON annotation_sets (content_sha256);

DROP INDEX IF EXISTS annotation_sets_reviewed_at_idx;

CREATE INDEX IF NOT EXISTS annotation_sets_supersedes_idx
    ON annotation_sets (supersedes) WHERE supersedes IS NOT NULL;

-- The "active" condition (db/annotations.py) looks, for every CVAT checkpoint, for a newer
-- one of the same job. Without this index each lookup scanned every newer row of the
-- dataset: on the 30k-page dataset (~71k sets) the dataset list query ran for 20 minutes
-- and kept Postgres at its CPU limit. With it the lookup is one index probe (<1 s total).
CREATE INDEX IF NOT EXISTS annotation_sets_cvat_job_idx
    ON annotation_sets (dataset_id, task, (metadata -> 'cvat_job_id'), created_at, annotation_set_id)
    WHERE source_system = 'cvat' AND discarded_at IS NULL;

-- Every annotation commit looks for an accepted sibling with the same file name
-- (db/annotations.py::active_sibling_annotation_set). The OR over original_name and the
-- normalized source name ruled out any index, so each CVAT checkpoint read every label set
-- of the dataset (300 ms on a 90k-image dataset) only to find none: checkpoints are drafts.
-- Accepted, live sets are few, so these two partial indexes stay small.
CREATE INDEX IF NOT EXISTS annotation_sets_accepted_name_idx
    ON annotation_sets (dataset_id, task, original_name)
    WHERE review_status = 'accepted' AND discarded_at IS NULL;
CREATE INDEX IF NOT EXISTS annotation_sets_accepted_source_name_idx
    ON annotation_sets (dataset_id, task, (metadata -> 'hub_normalization' ->> 'source_name'))
    WHERE review_status = 'accepted' AND discarded_at IS NULL;

-- publish_checkpoints finds a task's checkpoints by metadata->>'cvat_task_id' while it holds
-- the shared job lock 708634921; without an index that read every CVAT set of the dataset.
CREATE INDEX IF NOT EXISTS annotation_sets_cvat_task_idx
    ON annotation_sets ((metadata ->> 'cvat_task_id'))
    WHERE source_system = 'cvat';

CREATE TABLE IF NOT EXISTS annotation_set_assets (
    annotation_set_id UUID NOT NULL REFERENCES annotation_sets (annotation_set_id)
        ON DELETE CASCADE,
    asset_index       INTEGER NOT NULL CHECK (asset_index >= 0),
    content_sha256    BYTEA NOT NULL REFERENCES blobs (content_sha256),
    PRIMARY KEY (annotation_set_id, asset_index)
);

-- Pin source-specific filenames when two datasets contain different images with the same name.
CREATE TABLE IF NOT EXISTS annotation_reference_aliases (
    annotation_set_id UUID NOT NULL REFERENCES annotation_sets(annotation_set_id) ON DELETE CASCADE,
    original_path TEXT,
    original_name TEXT NOT NULL,
    content_sha256 BYTEA NOT NULL REFERENCES blobs(content_sha256)
);
CREATE INDEX IF NOT EXISTS annotation_reference_aliases_set_idx ON annotation_reference_aliases(annotation_set_id);
-- Deleting a blob checks this foreign key; see ingest_batch_items_content_idx.
CREATE INDEX IF NOT EXISTS annotation_reference_aliases_content_idx ON annotation_reference_aliases(content_sha256);

-- Keep cleanup descriptors after a dataset or user is deleted so temporary S3 archives can be removed.
CREATE TABLE IF NOT EXISTS dataset_exports (
    export_id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL,
    requested_by UUID NOT NULL,
    created_by TEXT NOT NULL,
    dataset_version TEXT,
    filename TEXT NOT NULL,
    s3_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','building','ready','failed','cancelled')),
    n_images BIGINT NOT NULL DEFAULT 0,
    n_annotation_sets BIGINT NOT NULL DEFAULT 0,
    total_files BIGINT NOT NULL DEFAULT 0,
    processed_files BIGINT NOT NULL DEFAULT 0,
    total_bytes BIGINT NOT NULL DEFAULT 0,
    processed_bytes BIGINT NOT NULL DEFAULT 0,
    size_bytes BIGINT,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp() + INTERVAL '24 hours'
);
CREATE INDEX IF NOT EXISTS dataset_exports_queue_idx ON dataset_exports(created_at) WHERE state IN ('queued','building');
-- A download limited to CVAT jobs (acceptance desk); NULL exports the whole dataset.
ALTER TABLE dataset_exports ADD COLUMN IF NOT EXISTS cvat_job_ids BIGINT[];

CREATE INDEX IF NOT EXISTS annotation_set_assets_content_idx
    ON annotation_set_assets (content_sha256, annotation_set_id);

-- Mô hình canonical-JSONL (`labels`, `label_assets`, `label_schemas`) đã bị
-- thay bằng annotation set giữ nguyên định dạng gốc. Không code nào còn ghi vào
-- ba bảng đó nên bỏ hẳn thay vì để chúng nằm lại gây hiểu nhầm là còn dùng.
DROP TABLE IF EXISTS label_assets;
DROP TABLE IF EXISTS labels;
DROP TABLE IF EXISTS label_schemas;

-- ═══════════════ 5. INGEST_BATCHES — sổ vận hành ═══════════════
CREATE TABLE IF NOT EXISTS ingest_batches (
    batch_id       TEXT PRIMARY KEY,
    dataset_id     UUID NOT NULL,
    source_system  TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    n_scanned      BIGINT NOT NULL DEFAULT 0,
    n_new          BIGINT NOT NULL DEFAULT 0,
    n_dup_in_batch BIGINT NOT NULL DEFAULT 0,
    n_dup_in_lake  BIGINT NOT NULL DEFAULT 0,
    n_corrupt      BIGINT NOT NULL DEFAULT 0,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ended_at       TIMESTAMPTZ,
    error_msg      TEXT
);

CREATE INDEX IF NOT EXISTS ingest_batches_status_idx
    ON ingest_batches (status, started_at DESC);

CREATE TABLE IF NOT EXISTS ingest_batch_items (
    batch_id       TEXT NOT NULL REFERENCES ingest_batches (batch_id) ON DELETE CASCADE,
    item_index     INTEGER NOT NULL CHECK (item_index >= 0),
    landing_key    TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    original_path  TEXT,
    result_status  TEXT NOT NULL CHECK (
        result_status IN ('new', 'duplicate_in_batch', 'duplicate_in_lake', 'quarantined')
    ),
    content_sha256 BYTEA REFERENCES blobs (content_sha256),
    alias_id       UUID REFERENCES image_aliases (alias_id),
    error          TEXT,
    PRIMARY KEY (batch_id, item_index),
    UNIQUE (batch_id, landing_key)
);

-- alias_id của ảnh CŨ mà item này thay thế (trùng original_name, khác
-- content_sha256) — NULL nếu item không thay thế alias nào. Lưu bền vững để
-- phát lại batch (replay) trả đúng lại thông tin này, không chỉ tính 1 lần.
ALTER TABLE ingest_batch_items
    ADD COLUMN IF NOT EXISTS replaced_alias_id UUID REFERENCES image_aliases (alias_id);

-- Garbage collection deletes blobs, and every deleted blob makes PostgreSQL check
-- this foreign key. Without the index each check scanned all 2.1M items: collecting
-- the 1.8M orphaned audio blobs on prod would have taken hundreds of hours.
CREATE INDEX IF NOT EXISTS ingest_batch_items_content_idx ON ingest_batch_items (content_sha256);

-- ═══════════════ 7. INGEST_QUARANTINE — file không vào được lake ═══════════════
-- Không có bảng này thì n_corrupt là một con số không tra cứu được.
CREATE TABLE IF NOT EXISTS ingest_quarantine (
    batch_id       TEXT NOT NULL,
    landing_key    TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    reason         TEXT NOT NULL,
    quarantine_key TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, landing_key)
);

-- ═══════════════ 8. DATASET_VERSIONS — header của version ═══════════════
-- Membership nằm trong snapshot của bảng Iceberg dataset_state; bảng này chỉ
-- giữ metadata, snapshot pointer và hai digest.
CREATE TABLE IF NOT EXISTS dataset_versions (
    dataset_name    TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    manifest_uri    TEXT NOT NULL,
    -- Partition dataset_state. Snapshot chính xác nằm ở members_snapshot_id.
    members_uri     TEXT NOT NULL,
    -- toàn vẹn dữ liệu: hash chuỗi member theo thứ tự seq (KHÔNG phải hash
    -- một file — một version trải trên nhiều data file Iceberg và chúng được
    -- phép compact lại). Xem storage_api/manifest.py.
    manifest_sha256 BYTEA NOT NULL CHECK (octet_length(manifest_sha256) = 32),
    -- danh tính ngữ nghĩa: độc lập thứ tự row, đây là thứ log vào MLflow
    content_digest  BYTEA NOT NULL CHECK (octet_length(content_digest) = 32),
    member_count    BIGINT NOT NULL CHECK (member_count > 0),
    seq_watermark   BIGINT NOT NULL,
    split_counts    JSONB NOT NULL,
    selector        JSONB NOT NULL,
    frozen          BOOLEAN NOT NULL DEFAULT TRUE,
    created_by      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (dataset_name, dataset_version)
);

CREATE INDEX IF NOT EXISTS dataset_versions_digest_idx
    ON dataset_versions (dataset_name, content_digest);

-- `dataset_versions` khoá bằng dataset_name TEXT, còn asset dùng dataset_id
-- UUID — hai không gian định danh rời nhau, không đi từ bộ dữ liệu sang version
-- của nó được. Cột này nối chúng lại.
ALTER TABLE dataset_versions
    ADD COLUMN IF NOT EXISTS dataset_id UUID REFERENCES datasets (dataset_id);

CREATE INDEX IF NOT EXISTS dataset_versions_dataset_idx
    ON dataset_versions (dataset_id, created_at DESC) WHERE dataset_id IS NOT NULL;

-- Approval belongs to an immutable version, including versions created before this migration.
CREATE UNIQUE INDEX IF NOT EXISTS dataset_versions_identity_idx
    ON dataset_versions (dataset_id, dataset_version);
ALTER TABLE dataset_versions
    ADD COLUMN IF NOT EXISTS release_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (release_status IN ('pending', 'approved', 'rejected')),
    ADD COLUMN IF NOT EXISTS reviewed_by TEXT,
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS review_note TEXT NOT NULL DEFAULT '';
ALTER TABLE dataset_versions
    ADD COLUMN IF NOT EXISTS pending_annotation_sets BIGINT CHECK (pending_annotation_sets >= 0);

-- Snapshot Iceberg chứa partition của version này tại thời điểm freeze. KHÔNG
-- phải danh tính version (compact bảng là snapshot_id đổi dù dữ liệu y hệt —
-- `content_digest` mới là danh tính ngữ nghĩa). Lưu để truy vết và để
-- time-travel đúng trạng thái lúc freeze khi cần.
ALTER TABLE dataset_versions
    ADD COLUMN IF NOT EXISTS members_snapshot_id BIGINT;

ALTER TABLE dataset_versions
    ADD COLUMN IF NOT EXISTS snapshot_tag TEXT;

ALTER TABLE dataset_versions
    ALTER COLUMN dataset_id SET NOT NULL,
    ALTER COLUMN members_snapshot_id SET NOT NULL,
    ALTER COLUMN snapshot_tag SET NOT NULL;

ALTER TABLE dataset_versions
    DROP CONSTRAINT IF EXISTS dataset_versions_state_uri_check;
ALTER TABLE dataset_versions
    ADD CONSTRAINT dataset_versions_state_uri_check
    CHECK (members_uri LIKE 'iceberg://dataset_hub.dataset_state?dataset_id=%');

-- ═══════════════ 8b. INGEST_SOURCES — hàng đợi cho NiFi kéo về ══════════════
-- NiFi chỉ với tới nguồn PHÍA SERVER (S3, HTTP), không với tới file trên máy
-- người dùng — đó là lý do đường upload qua trình duyệt vẫn phải tồn tại song
-- song, không thay thế được cho nhau.
--
-- Vì sao là bảng chứ không sửa thẳng property của processor: `ListS3` là source
-- processor, `Bucket` của nó không nhận Expression Language theo từng flowfile,
-- nên "kéo từ nguồn X" không thể là một tham số động. Thay vào đó API liệt kê
-- nguồn thành từng object rồi NiFi fetch từng cái bằng `FetchS3Object` — chỗ
-- này thì `${s3.bucket}`/`${filename}` chạy được.
CREATE TABLE IF NOT EXISTS ingest_sources (
    source_id     UUID PRIMARY KEY,
    dataset_id    UUID NOT NULL REFERENCES datasets (dataset_id),
    kind          TEXT NOT NULL CHECK (kind IN ('s3', 'http', 'huggingface',
                  'huggingface-labels', 'huggingface-parquet', 'modelscope')),
    -- s3://bucket/prefix hoặc https://host/path
    uri           TEXT NOT NULL,
    source_system TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'listing', 'ready', 'failed', 'done')),
    n_items       BIGINT NOT NULL DEFAULT 0,
    n_fetched     BIGINT NOT NULL DEFAULT 0,
    -- Item bị quarantine (link chết, không phải ảnh, dataset đã xoá...) NiFi
    -- vẫn coi là "đã xử lý xong", chỉ khác là không có gì để land — không
    -- đếm dòng này thì n_fetched (thành công) không bao giờ chạm n_items nếu
    -- CÓ item lỗi, và status mắc kẹt ở 'ready' vĩnh viễn dù NiFi đã xong việc.
    n_quarantined BIGINT NOT NULL DEFAULT 0,
    error_msg     TEXT,
    created_by    TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- CREATE TABLE IF NOT EXISTS ở trên KHÔNG sửa CHECK của bảng đã tồn tại, nên
-- thêm kind mới phải dựng lại ràng buộc bằng tay (README "Chưa có migration").
ALTER TABLE ingest_sources DROP CONSTRAINT IF EXISTS ingest_sources_kind_check;
ALTER TABLE ingest_sources ADD CONSTRAINT ingest_sources_kind_check
    CHECK (kind IN ('s3', 'http', 'huggingface', 'huggingface-labels',
                    'huggingface-parquet', 'modelscope'));

CREATE INDEX IF NOT EXISTS ingest_sources_dataset_idx
    ON ingest_sources (dataset_id, created_at DESC);

CREATE TABLE IF NOT EXISTS ingest_source_items (
    source_id  UUID NOT NULL REFERENCES ingest_sources (source_id) ON DELETE CASCADE,
    item_index INTEGER NOT NULL CHECK (item_index >= 0),
    -- Với s3: key trong bucket nguồn. Với http: URL đầy đủ.
    locator    TEXT NOT NULL,
    size_bytes BIGINT,
    is_archive BOOLEAN NOT NULL DEFAULT FALSE,
    -- `claimed_at` là thứ chặn hai node NiFi cùng kéo một object: lấy việc bằng
    -- UPDATE ... WHERE claimed_at IS NULL nên chỉ một bên thắng.
    claimed_at     TIMESTAMPTZ,
    landed_at      TIMESTAMPTZ,
    -- NULL = chưa xử lý xong. Không NULL = NiFi đã quyết định số phận cuối
    -- cùng của item này mà KHÔNG land được (link chết, không phải ảnh hợp
    -- lệ, dataset bị xoá giữa chừng...). Cùng ý nghĩa "resolved" như
    -- landed_at, chỉ khác kết quả.
    quarantined_at TIMESTAMPTZ,
    quarantine_reason TEXT,
    PRIMARY KEY (source_id, item_index)
);

-- Số lần item này đã được giao cho NiFi. `claimed_at` một mình KHÔNG đủ:
-- nó bị ghi đè mỗi lần claim lại nên không đếm được, mà claim lại là cơ
-- chế bắt buộc (flowfile có thể mất thật khi NiFi/storage-api restart giữa
-- chừng — xem claim_source_items). Không có trần đếm, một item mà NiFi
-- KHÔNG BAO GIỜ báo kết quả sẽ được giao lại mỗi 5 phút vĩnh viễn và
-- ingest_sources.status kẹt ở 'ready' mãi mãi. Đây là lưới an toàn CHUNG
-- cho mọi nguyên nhân drop im lặng, không riêng nguyên nhân nào — kể cả
-- những nguyên nhân chưa biết. Thêm bằng ALTER TABLE để chạy được trên
-- database đã có dữ liệu (README "Chưa có migration").
ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS claim_count INTEGER NOT NULL DEFAULT 0;

ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS is_archive BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS ingest_source_items_pending_idx
    ON ingest_source_items (source_id) WHERE claimed_at IS NULL;

-- NULL = item được chọn để kéo. Không NULL = người dùng đã BỎ nó ở màn duyệt
-- nguồn (POST /v1/datasets/{id}/sources/{sid}/items), trước khi NiFi nhận
-- việc lần nào. Cố ý KHÁC `quarantined_at`: quarantine là máy quyết định sau
-- khi đã tải (link chết, không phải ảnh), còn đây là người quyết định trước
-- khi tải — gộp hai cái vào một cột sẽ khiến n_quarantined báo lỗi cho những
-- file mà chẳng có gì hỏng cả.
--
-- Giữ nguyên dòng thay vì DELETE (cách cancel_source làm): người dùng phải
-- bỏ chọn rồi chọn lại được trong lúc còn ở trạng thái 'pending', và danh
-- sách đầy đủ là thứ duy nhất còn lại để đối chiếu với nguồn gốc — liệt kê
-- lại nguồn lần nữa có thể ra kết quả khác (repo thêm/xoá file).
ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS excluded_at TIMESTAMPTZ;

-- TRUE = nguồn này được dựng để CHỜ NGƯỜI DUYỆT (auto_start=false), không
-- phải để chạy ngay. Ghi lại vì nó là ý định, không suy ra được từ trạng thái:
-- một nguồn đã 'ready' thì không còn phân biệt được nó từng qua màn duyệt hay
-- được cho chạy thẳng.
--
-- Chỗ DÙNG thật, không phải metadata trang trí: pha 2 của nguồn Hugging Face
-- tự đăng ký một nguồn NHÃN sau khi nguồn ảnh kéo xong
-- (ingest.py::maybe_trigger_huggingface_label_source). Nguồn con đó thừa
-- hưởng đúng chính sách của nguồn cha — người đã duyệt ảnh thì cũng được
-- duyệt nhãn, còn CLI/smoke vốn chạy không người thì nhãn vẫn tự về như cũ.
ALTER TABLE ingest_sources
    ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT FALSE;

-- Không NULL = NGƯỜI đã huỷ nguồn này giữa chừng (cancel_source), phân biệt
-- với status='failed' nghĩa là "chạy xong nhưng không item nào thành công".
-- Hai chuyện khác hẳn nhau và chỉ có cột này phân biệt được, vì cả hai đều
-- đọng lại ở cùng một status.
--
-- Vì sao PHẢI phân biệt: nguồn bị huỷ để lại toàn dòng đã resolved, nên phép
-- so "đã xong chưa" luôn đúng và sẽ lật nó thành 'done' ở lần báo kết quả
-- muộn tiếp theo. Nhưng nếu chặn bằng cách giữ nguyên MỌI status='failed'
-- thì lại hỏng một đường khác: một .zip mà NiFi báo quarantine (file rác
-- trong archive) TRƯỚC rồi báo landed (ảnh thật) SAU — hai lần cách nhau
-- vài ms, cùng item_index vì NiFi giữ nguyên index gốc cho mọi thứ tách ra —
-- sẽ kẹt 'failed' vĩnh viễn dù nguồn có ảnh hợp lệ. Đã tái tạo được cả hai.
ALTER TABLE ingest_sources
    ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ;

-- Số byte đã đẩy lên S3 của một item ĐANG tải theo đường file lớn. Chỉ để
-- hiển thị tiến độ: một file 89 GB tải vài giờ mà UI chỉ có "đang tải" thì
-- không phân biệt được với treo. large_file_worker ghi sau mỗi phần
-- multipart hoàn tất — cùng lúc đó nó refresh claimed_at, nên cột này cũng
-- là dấu hiệu "còn sống" rẻ nhất mà không cần thêm heartbeat riêng.
ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS bytes_downloaded BIGINT NOT NULL DEFAULT 0;

-- Index của claim: WHERE của claim_source_items lọc theo cả hai cột, và
-- `excluded_at IS NULL` là điều kiện thường trực (nguồn không duyệt thì mọi
-- dòng đều NULL) nên để trong partial predicate chứ không phải cột index.
CREATE INDEX IF NOT EXISTS ingest_source_items_claimable_idx
    ON ingest_source_items (source_id, item_index)
    WHERE excluded_at IS NULL AND landed_at IS NULL AND quarantined_at IS NULL;

-- ═══ 8b. UPLOAD_SLOTS — chặn quá tải khi nhiều upload chạy song song ═══
-- API chạy nhiều uvicorn worker (process riêng), nên đếm "đang có bao nhiêu
-- /v1/uploads/direct chạy" phải nằm ở Postgres — semaphore trong process
-- không chia sẻ được giữa các worker. Một dòng = một request đang giữ slot;
-- INSERT lúc bắt đầu, DELETE lúc kết thúc (kể cả lỗi, qua try/finally).
-- `started_at` dùng để tự dọn dòng "mồ côi" nếu process bị kill giữa chừng
-- (mất điện, OOM) mà không kịp DELETE — không có cơ chế nào khác nhả được nó.
CREATE TABLE IF NOT EXISTS upload_slots (
    slot_id    UUID PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS upload_slots_started_idx ON upload_slots (started_at);

-- Endpoint prelabel runs and immutable dataset publication.
-- Each image is claimed independently; completed results are stored in S3,
-- committed as COCO, then pinned in an immutable dataset version.
CREATE TABLE IF NOT EXISTS prelabel_runs (
    run_id     UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets (dataset_id),
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'running', 'paused', 'merging', 'done', 'failed', 'cancelled')),
    n_total    BIGINT NOT NULL DEFAULT 0,
    n_done     BIGINT NOT NULL DEFAULT 0,
    n_failed   BIGINT NOT NULL DEFAULT 0,
    -- Finalization commits the annotation set, then links its immutable version.
    annotation_set_id UUID,
    dataset_version   TEXT,
    error_msg  TEXT,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS prelabel_runs_dataset_idx
    ON prelabel_runs (dataset_id, created_at DESC);

ALTER TABLE prelabel_runs ADD COLUMN IF NOT EXISTS annotation_set_ids UUID[];
ALTER TABLE prelabel_runs ADD COLUMN IF NOT EXISTS endpoint_config JSONB;
ALTER TABLE prelabel_runs ADD COLUMN IF NOT EXISTS preview_id UUID;
ALTER TABLE prelabel_runs ADD COLUMN IF NOT EXISTS retry_of_run_id UUID REFERENCES prelabel_runs(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS prelabel_runs_preview_idx ON prelabel_runs(preview_id) WHERE preview_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS prelabel_endpoint_previews (
    preview_id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    actor_id UUID NOT NULL,
    content_sha256 TEXT NOT NULL,
    config JSONB NOT NULL,
    result JSONB,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','done','failed')),
    error_msg TEXT,
    claimed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS prelabel_run_items (
    run_id         UUID NOT NULL REFERENCES prelabel_runs (run_id) ON DELETE CASCADE,
    content_sha256 TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    width          INTEGER,
    height         INTEGER,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'claimed', 'done', 'failed', 'cancelled')),
    claimed_at     TIMESTAMPTZ,
    completed_at   TIMESTAMPTZ,
    failed_at      TIMESTAMPTZ,
    retry_count    INTEGER NOT NULL DEFAULT 0,
    error_msg      TEXT,
    -- Key trong S3 landing nơi lưu result.json của riêng ảnh này. Tránh giữ
    -- toàn bộ JSON của hàng nghìn ảnh trong RAM tới lúc merge COCO cuối run.
    result_landing_key TEXT,
    PRIMARY KEY (run_id, content_sha256)
);

CREATE INDEX IF NOT EXISTS prelabel_run_items_pending_idx
    ON prelabel_run_items (run_id) WHERE status IN ('pending', 'claimed');

-- Existing installations need their original CHECK constraints widened too.
ALTER TABLE prelabel_runs DROP CONSTRAINT IF EXISTS prelabel_runs_status_check;
ALTER TABLE prelabel_runs ADD CONSTRAINT prelabel_runs_status_check
    CHECK (status IN ('pending', 'running', 'paused', 'merging', 'done', 'failed', 'cancelled'));
ALTER TABLE prelabel_run_items DROP CONSTRAINT IF EXISTS prelabel_run_items_status_check;
ALTER TABLE prelabel_run_items ADD CONSTRAINT prelabel_run_items_status_check
    CHECK (status IN ('pending', 'claimed', 'done', 'failed', 'cancelled'));

-- ═══ 8e. PII_SCAN — quét PII/thông tin nhạy cảm bằng vision LLM (SEC-07) ═════
-- PII results are small and stored directly in JSONB rather than S3.
CREATE TABLE IF NOT EXISTS pii_scan_runs (
    run_id     UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets (dataset_id),
    status     TEXT NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'running', 'done', 'failed', 'cancelled')),
    n_total    BIGINT NOT NULL DEFAULT 0,
    n_done     BIGINT NOT NULL DEFAULT 0,
    n_failed   BIGINT NOT NULL DEFAULT 0,
    n_flagged  BIGINT NOT NULL DEFAULT 0,
    error_msg  TEXT,
    created_by UUID NOT NULL REFERENCES users (user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS pii_scan_runs_dataset_idx
    ON pii_scan_runs (dataset_id, created_at DESC);

CREATE TABLE IF NOT EXISTS pii_scan_run_items (
    run_id         UUID NOT NULL REFERENCES pii_scan_runs (run_id) ON DELETE CASCADE,
    content_sha256 TEXT NOT NULL,
    original_name  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'done', 'failed', 'cancelled')),
    -- true/false CHỈ có nghĩa khi status='done'. Model trả JSON tự do trong
    -- `detail` (loại PII, mô tả) — không ép schema cứng vì đây là output LLM,
    -- validate được has_pii là đủ để tính n_flagged/lọc UI, phần còn lại hiển
    -- thị nguyên văn cho người review tự đọc.
    has_pii        BOOLEAN,
    detail         JSONB,
    retry_count    INTEGER NOT NULL DEFAULT 0,
    error_msg      TEXT,
    completed_at   TIMESTAMPTZ,
    PRIMARY KEY (run_id, content_sha256)
);

CREATE INDEX IF NOT EXISTS pii_scan_run_items_pending_idx
    ON pii_scan_run_items (run_id) WHERE status = 'pending';

-- ═══ 8f. (đã bỏ) LABELSTUDIO_PROJECTS / LABELSTUDIO_PROJECT_ASSETS ═══════════
-- Tích hợp Label Studio đã gỡ khỏi code (2026-11-19). Xoá hai bảng ánh xạ cũ;
-- bảng assets tham chiếu bảng projects nên xoá trước.
DROP TABLE IF EXISTS labelstudio_project_assets;
DROP TABLE IF EXISTS labelstudio_projects;

-- ═══════════════ 9. Backfill datasets cho dữ liệu đã có ═════════════════════
-- Mọi dataset_id đang được asset/nhãn tham chiếu phải có một dòng datasets, nếu
-- không thì view readiness bỏ sót chúng. Chạy một lần, lần sau không khớp gì.
INSERT INTO users (user_id, display_name, is_admin)
VALUES (gen_random_uuid(), 'unknown', FALSE)
ON CONFLICT (display_name) DO NOTHING;

INSERT INTO datasets (dataset_id, slug, pretty_name, owner_id, status)
SELECT source.dataset_id,
       'backfill/' || replace(source.dataset_id::text, '-', ''),
       'Backfilled ' || left(source.dataset_id::text, 8),
       (SELECT user_id FROM users WHERE display_name = 'unknown'),
       'draft'
FROM (
    SELECT DISTINCT dataset_id FROM image_aliases
    UNION
    SELECT DISTINCT dataset_id FROM annotation_sets
    UNION
    SELECT DISTINCT dataset_id FROM ingest_batches
) AS source
ON CONFLICT (dataset_id) DO NOTHING;

-- Sau khi dữ liệu cũ đã được backfill, mọi đường ingest phải tham chiếu một
-- registry row thật. API cũng kiểm sớm trước khi nhận byte; foreign key là lớp
-- bảo vệ cuối cho worker hoặc client nào ghi trực tiếp vào database.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'image_aliases_dataset_id_fkey'
          AND conrelid = 'image_aliases'::regclass
    ) THEN
        ALTER TABLE image_aliases
            ADD CONSTRAINT image_aliases_dataset_id_fkey
            FOREIGN KEY (dataset_id) REFERENCES datasets (dataset_id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'annotation_sets_dataset_id_fkey'
          AND conrelid = 'annotation_sets'::regclass
    ) THEN
        ALTER TABLE annotation_sets
            ADD CONSTRAINT annotation_sets_dataset_id_fkey
            FOREIGN KEY (dataset_id) REFERENCES datasets (dataset_id);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ingest_batches_dataset_id_fkey'
          AND conrelid = 'ingest_batches'::regclass
    ) THEN
        ALTER TABLE ingest_batches
            ADD CONSTRAINT ingest_batches_dataset_id_fkey
            FOREIGN KEY (dataset_id) REFERENCES datasets (dataset_id);
    END IF;
END $$;

-- ═══════════════ 10. DATASET_READINESS — suy ra, giữ sẵn ════════════════════
-- Trả lời trực tiếp hai câu hỏi lọc: bộ nào sẵn sàng train và bộ nào thiếu nhãn.
--
-- TRƯỚC ĐÂY là VIEW, với lý do "cột lưu cứng sẽ sai ngay khi ai đó thêm một
-- ảnh; view thì không nói dối được". Lý do đó đúng, nhưng cái giá của nó
-- không co giãn: hai CTE (`dataset_assets`, `active_sets`) đều bị tham chiếu
-- hai lần nên PostgreSQL không inline được, tức MỖI LẦN ĐỌC là một lần quét
-- toàn bộ `image_aliases` JOIN `blobs` của MỌI dataset, cộng một nested loop
-- trên `annotation_set_assets`. Với 1 triệu ảnh trong lake, `POST
-- /v1/datasets/search` (trang chủ, chạy mỗi lần đổi filter) đo được 7,5 GIÂY
-- cho vỏn vẹn 3 dataset — và thường xuyên chết hẳn:
--
--     psycopg.errors.DiskFull: could not resize shared memory segment
--     "/PostgreSQL.3946935394" to 4194304 bytes: No space left on device
--
-- tức parallel hash của nhánh `dataset_assets` tràn /dev/shm → 500 Internal
-- Server Error trên trang chủ trong khi backend hoàn toàn khoẻ mạnh.
--
-- Giờ là BẢNG, cập nhật tăng dần bằng trigger. Điều KHÔNG đổi là bất biến
-- "không nói dối được": mọi đường ghi chạm tới đầu vào của readiness đều có
-- trigger bắn theo, trong CÙNG transaction với chính thay đổi đó — không có
-- job nền, không có refresh định kỳ, không có cửa sổ lệch. Cái đổi là chi phí
-- ĐỌC: từ O(toàn bộ lake) xuống một lần tra khoá chính.
--
-- Vì sao trigger chứ không MATERIALIZED VIEW: REFRESH MATERIALIZED VIEW
-- (CONCURRENTLY hay không) chạy lại đúng câu 7,5 giây ở trên, chỉ là dời nó
-- sang chỗ khác — vẫn tràn /dev/shm, và readiness bắt đầu nói dối trong
-- khoảng giữa hai lần refresh.
--
-- "Active" = chưa bị set nào khác supersede. Relabel tạo set mới trỏ về set cũ,
-- nên phải loại bản cũ ra khỏi mọi phép đếm coverage.

-- DROP VIEW chỉ khi nó THẬT SỰ còn là view. `DROP VIEW IF EXISTS` KHÔNG đủ:
-- "IF EXISTS" bỏ qua trường hợp object không tồn tại, nhưng nếu object tồn
-- tại với KIỂU KHÁC thì nó vẫn nổ —
--
--     psycopg.errors.WrongObjectType: "dataset_readiness" is not a view
--
-- tức là schema.sql chạy được ĐÚNG MỘT LẦN rồi chết ở mọi lần khởi động sau.
-- Đã xảy ra thật ngay sau khi migration này áp dụng thành công lần đầu.
-- schema.sql chạy lại mỗi lần container lên, nên idempotent là bắt buộc.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_class WHERE relname = 'dataset_readiness' AND relkind = 'v'
    ) THEN
        DROP VIEW dataset_readiness;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS dataset_readiness (
    dataset_id UUID PRIMARY KEY REFERENCES datasets (dataset_id) ON DELETE CASCADE,

    -- Bốn con số nền. Mọi thứ còn lại suy ra từ chúng.
    n_assets          BIGINT NOT NULL DEFAULT 0 CHECK (n_assets >= 0),
    n_labeled_assets  BIGINT NOT NULL DEFAULT 0 CHECK (n_labeled_assets >= 0),
    n_annotation_sets BIGINT NOT NULL DEFAULT 0 CHECK (n_annotation_sets >= 0),
    n_frozen_versions BIGINT NOT NULL DEFAULT 0 CHECK (n_frozen_versions >= 0),

    modalities TEXT[] NOT NULL DEFAULT '{}',
    formats    TEXT[] NOT NULL DEFAULT '{}',

    -- GENERATED chứ không phải cột thường: readiness/size_bucket/n_unlabeled là
    -- HÀM của các con số trên, và cách duy nhất để chúng không bao giờ lệch là
    -- không cho phép ghi vào chúng. Trigger bên dưới chỉ cần đúng bốn con số;
    -- ba cột này tự theo. Công thức giữ NGUYÊN của view cũ, kể cả thứ tự nhánh
    -- CASE — đây là refactor hiệu năng, không phải đổi ngữ nghĩa.
    n_unlabeled_assets BIGINT GENERATED ALWAYS AS (n_assets - n_labeled_assets) STORED,
    size_bucket TEXT GENERATED ALWAYS AS (
        CASE
            WHEN n_assets < 1000    THEN '<1K'
            WHEN n_assets < 100000  THEN '1K-100K'
            WHEN n_assets < 1000000 THEN '100K-1M'
            ELSE '>1M'
        END
    ) STORED,
    readiness TEXT GENERATED ALWAYS AS (
        CASE
            WHEN n_assets = 0                   THEN 'empty'
            WHEN n_labeled_assets = 0           THEN 'unlabeled'
            WHEN n_labeled_assets < n_assets    THEN 'partial_labels'
            ELSE 'ready'
        END
    ) STORED,

    -- n_labeled không bao giờ được vượt n_assets — nhánh 'partial_labels' ở
    -- trên chỉ đúng khi điều đó đúng. View cũ bảo đảm bằng cách JOIN
    -- `dataset_assets` trong CTE `covered`; bảng này bảo đảm bằng CHECK, để
    -- một trigger sai (nếu có) chết ngay tại chỗ ghi thay vì âm thầm làm hỏng
    -- facet readiness của trang chủ.
    CHECK (n_labeled_assets <= n_assets)
);

-- Facet của trang chủ lọc thẳng trên các cột này. Không phải index đắt: bảng
-- có đúng một dòng cho mỗi dataset (3 dòng hôm nay), nhưng chúng giữ cho kế
-- hoạch truy vấn ổn định khi số dataset lớn dần.
CREATE INDEX IF NOT EXISTS dataset_readiness_readiness_idx
    ON dataset_readiness (readiness);
CREATE INDEX IF NOT EXISTS dataset_readiness_size_bucket_idx
    ON dataset_readiness (size_bucket);
CREATE INDEX IF NOT EXISTS dataset_readiness_modalities_idx
    ON dataset_readiness USING GIN (modalities);
CREATE INDEX IF NOT EXISTS dataset_readiness_formats_idx
    ON dataset_readiness USING GIN (formats);

-- Index PHỤC VỤ RIÊNG dataset_readiness_recompute(): nó cần "mọi
-- content_sha256 đang active của MỘT dataset", và index active sẵn có
-- (image_aliases_content_dataset_active_idx) đặt content_sha256 TRƯỚC
-- dataset_id nên không lọc được theo bộ — Postgres phải quét toàn bộ. Thứ tự
-- ở đây ngược lại, và INCLUDE biến nó thành index-only scan (không chạm heap
-- 1 triệu dòng). Không thay index kia: nó phục vụ truy vấn ngược lại (tra
-- split gốc của MỘT ảnh khi freeze version), hai bên cần hai thứ tự khác nhau.
CREATE INDEX IF NOT EXISTS image_aliases_dataset_active_content_idx
    ON image_aliases (dataset_id) INCLUDE (content_sha256)
    WHERE superseded_by IS NULL AND discarded_at IS NULL;

-- ── Tính lại TOÀN BỘ readiness của MỘT dataset ────────────────────────────────
-- Đây là định nghĩa CHUẨN, và là bản dịch 1:1 của view cũ thu hẹp vào một
-- dataset. Trigger gọi nó; backfill gọi nó; test đối chiếu gọi nó. Chỉ có MỘT
-- nơi biết readiness nghĩa là gì, nên không có đường nào để trigger và định
-- nghĩa gốc trôi khỏi nhau.
--
-- Khác biệt DUY NHẤT so với view: `WHERE dataset_id = target` đẩy được xuống
-- tận scan nhờ image_aliases_dataset_active_idx, nên chi phí theo kích thước
-- MỘT bộ chứ không phải cả lake.
CREATE OR REPLACE FUNCTION dataset_readiness_recompute(target UUID)
RETURNS void
LANGUAGE plpgsql
-- max_parallel_workers_per_gather = 0 GẮN VÀO HÀM, không đặt ở caller.
--
-- Parallel worker trao đổi dữ liệu qua shared memory segment trong /dev/shm,
-- mà container postgres mặc định chỉ có 64 MB. Chính hàm này, chạy trên
-- dataset 1 triệu ảnh, là thứ làm tràn:
--
--     ERROR: could not resize shared memory segment to 8388608 bytes:
--            No space left on device
--
-- Và vì schema.sql chạy TRỌN VẸN trong một transaction
-- (database.py::_apply_schema), backfill chết vì lỗi này sẽ rollback TOÀN BỘ
-- migration — bảng không bao giờ được tạo, view cũ ở lại, và triệu chứng y
-- hệt như chưa từng sửa gì. Đã xảy ra đúng như vậy ở lần áp dụng đầu.
--
-- Đặt ở đây chứ không ở caller vì hàm này chạy từ ba nơi (trigger, backfill,
-- test đối chiếu) và cả ba đều cần cùng bảo đảm đó. Chạy tuần tự cũng không
-- mất gì: quét theo MỘT dataset qua index đã đủ nhanh, parallel chỉ có ích
-- cho câu quét toàn lake mà thay đổi này sinh ra để xoá bỏ.
--
-- random_page_cost = 1.1: với chi phí mặc định (4, tính cho đĩa quay) planner
-- quét TOÀN BỘ blobs (3,3 triệu dòng) và annotation_set_assets (5,6 triệu dòng)
-- để đếm MỘT dataset, thay vì tra index theo đúng số hash/set của bộ đó. Đo
-- trên prod 2026-12-09 với label-30k (30k ảnh, 23k set active): trung vị
-- 6,8 s -> 3,8 s, cùng kết quả. Đĩa của Postgres là SSD nên 1.1 mới đúng.
SET max_parallel_workers_per_gather = 0
SET random_page_cost = 1.1
AS $$
BEGIN
    -- Dataset đã bị xoá: FK ON DELETE CASCADE đã dọn dòng readiness, không có
    -- gì để tính. Không phải lỗi — trigger trên bảng con vẫn bắn khi
    -- delete_dataset() xoá image_aliases TRƯỚC datasets.
    IF NOT EXISTS (SELECT 1 FROM datasets WHERE dataset_id = target) THEN
        RETURN;
    END IF;

    WITH active_sets AS (
        SELECT s.annotation_set_id
        FROM annotation_sets s
        WHERE s.dataset_id = target
          AND s.discarded_at IS NULL
          AND NOT EXISTS (
            SELECT 1 FROM annotation_sets newer
            WHERE newer.supersedes = s.annotation_set_id
              AND newer.discarded_at IS NULL
        )
    ),
    dataset_assets AS (
        SELECT DISTINCT a.content_sha256
        FROM image_aliases a
        JOIN blobs b ON b.content_sha256 = a.content_sha256
        WHERE a.dataset_id = target
          AND b.status = 'active'
          AND a.superseded_by IS NULL AND a.discarded_at IS NULL
    ),
    -- JOIN với dataset_assets là bắt buộc, không thừa: nó chặn việc đếm một
    -- ảnh không còn thuộc bộ này, và bảo đảm n_labeled không bao giờ vượt
    -- n_assets — điều kiện để CHECK ở trên và nhánh 'partial_labels' còn đúng.
    covered AS (
        SELECT DISTINCT sa.content_sha256
        FROM active_sets act
        JOIN annotation_set_assets sa ON sa.annotation_set_id = act.annotation_set_id
        JOIN dataset_assets da ON da.content_sha256 = sa.content_sha256
    ),
    -- Modality suy từ mime của blob thật, cộng thêm modality mà task khai báo
    -- (một bộ image-text-to-text có ảnh trên object store nhưng phần text nằm
    -- trong file nhãn, nên nếu chỉ nhìn blob sẽ thiếu mất 'text').
    modality AS (
        SELECT DISTINCT split_part(b.mime, '/', 1) AS modality
        FROM image_aliases a
        JOIN blobs b ON b.content_sha256 = a.content_sha256
        WHERE a.dataset_id = target
          AND b.status = 'active' AND b.kind IN ('image', 'audio')
          AND a.superseded_by IS NULL AND a.discarded_at IS NULL
        UNION
        SELECT DISTINCT unnest(t.modalities)
        FROM annotation_sets s
        JOIN task_definitions t ON t.task = s.task
        WHERE s.dataset_id = target
    ),
    fmt AS (
        SELECT DISTINCT annotation_format
        FROM annotation_sets WHERE dataset_id = target
    )
    INSERT INTO dataset_readiness AS r (
        dataset_id, n_assets, n_labeled_assets,
        n_annotation_sets, n_frozen_versions, modalities, formats
    )
    SELECT
        target,
        (SELECT count(*) FROM dataset_assets),
        (SELECT count(*) FROM covered),
        (SELECT count(*) FROM active_sets),
        (SELECT count(*) FROM dataset_versions WHERE dataset_id = target),
        coalesce((SELECT array_agg(modality ORDER BY modality) FROM modality), '{}'),
        coalesce((SELECT array_agg(annotation_format ORDER BY annotation_format) FROM fmt), '{}')
    ON CONFLICT (dataset_id) DO UPDATE SET
        n_assets          = EXCLUDED.n_assets,
        n_labeled_assets  = EXCLUDED.n_labeled_assets,
        n_annotation_sets = EXCLUDED.n_annotation_sets,
        n_frozen_versions = EXCLUDED.n_frozen_versions,
        modalities        = EXCLUDED.modalities,
        formats           = EXCLUDED.formats;
END;
$$;

-- ── Gộp các lần recompute của MỘT transaction về lúc COMMIT ────────────────────
-- Một lần ghi bộ nhãn (db/annotations.py::commit_annotation_artifacts) gồm
-- INSERT annotation_sets + COPY annotation_set_assets cho cả bản gốc lẫn bản
-- chuẩn hoá: bốn câu lệnh, tức bốn lần recompute TOÀN BỘ dataset trong cùng
-- một transaction, ba lần đầu bị lần sau ghi đè ngay. Với label-30k mỗi lần
-- mất 3-7 s, nên đồng bộ một job CVAT mất ~20 s và hàng chờ đồng bộ tụt lại
-- hàng giờ (2026-12-09).
--
-- Bất biến "không nói dối được" GIỮ NGUYÊN: không có job nền, không có cửa sổ
-- lệch. Trigger của hai bảng nhãn chỉ ghi (transaction, dataset) vào
-- dataset_readiness_pending; một CONSTRAINT TRIGGER DEFERRABLE INITIALLY
-- DEFERRED trên bảng đó recompute đúng MỘT lần cho mỗi dataset khi transaction
-- COMMIT — vẫn bên trong transaction ghi, nên ai đọc sau commit đều thấy số
-- đúng. Khoá chính gồm cả transaction_id nên hai transaction ghi cùng một
-- dataset không chặn nhau ở đây (dòng dataset_readiness vẫn tuần tự hoá chúng
-- như trước).
--
-- Chỉ áp cho annotation_sets/annotation_set_assets: datasets, image_aliases,
-- blobs, dataset_versions vẫn recompute ngay, vì có đường tạo dataset rồi đọc
-- readiness trong CÙNG transaction, và ingest vốn đã gộp theo lô.
CREATE TABLE IF NOT EXISTS dataset_readiness_pending (
    transaction_id xid8 NOT NULL DEFAULT pg_current_xact_id(),
    dataset_id UUID NOT NULL,
    PRIMARY KEY (transaction_id, dataset_id)
);

CREATE OR REPLACE FUNCTION dataset_readiness_defer(target UUID)
RETURNS void
LANGUAGE sql
AS $$
    INSERT INTO dataset_readiness_pending (dataset_id) VALUES (target) ON CONFLICT DO NOTHING;
$$;

-- ── Dataset lớn: gom các lần recompute về một luồng nền ──────────────────────
-- Đồng bộ CVAT ghi một checkpoint mỗi ~5 s cho label-30k và mỗi checkpoint
-- recompute TOÀN BỘ dataset lúc COMMIT (3-7 s). publish_checkpoints COMMIT khi
-- đang giữ khoá độc quyền 708634921, nên mọi lần lưu nhãn phải chờ hết phép
-- tính đó; ở tải gấp ba nó vượt lock_timeout 10 s và người dùng nhận 409
-- (2026-12-11). Readiness chỉ để hiển thị và lọc trang chủ, nên với dataset
-- lớn được phép trễ vài chục giây: COMMIT chỉ đánh dấu, storage_api/
-- readiness_worker.py recompute một lần cho cả loạt checkpoint. Dataset nhỏ
-- vẫn recompute ngay. n_assets không bao giờ trễ: ingest ảnh vẫn recompute
-- trực tiếp (dataset_readiness_on_* của image_aliases/blobs).
CREATE TABLE IF NOT EXISTS dataset_readiness_stale (
    dataset_id UUID PRIMARY KEY,
    since TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE OR REPLACE FUNCTION dataset_readiness_flush()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    DELETE FROM dataset_readiness_pending
    WHERE transaction_id = NEW.transaction_id AND dataset_id = NEW.dataset_id;
    -- Ngưỡng đọc từ GUC để test hạ xuống được; mặc định 5000 ảnh.
    IF EXISTS (SELECT 1 FROM dataset_readiness WHERE dataset_id = NEW.dataset_id
            AND n_assets >= coalesce(nullif(current_setting('dataset_hub.readiness_defer_from', true), '')::bigint, 5000)) THEN
        -- Giữ mốc cũ nhất: dataset sửa liên tục vẫn được tính lại đúng hạn.
        INSERT INTO dataset_readiness_stale (dataset_id) VALUES (NEW.dataset_id) ON CONFLICT DO NOTHING;
    ELSE
        PERFORM dataset_readiness_recompute(NEW.dataset_id);
    END IF;
    RETURN NULL;
END;
$$;

-- Nhận MỘT dataset đến hạn: xoá dấu và trả về id, trong transaction ngắn của
-- riêng nó. storage_api/readiness_worker.py recompute ở transaction SAU. Không
-- recompute trong transaction này: dòng bị xoá mà chưa commit làm INSERT ...
-- ON CONFLICT của người ghi phải chờ hết phép tính, mà publish_checkpoints
-- COMMIT khi đang giữ khoá 708634921. Ghi trong lúc recompute tạo dấu mới nên
-- không thay đổi nào bị bỏ sót. Hạn chờ tăng theo cỡ dataset (30 s, cộng 1 s
-- mỗi 1000 ảnh); SKIP LOCKED để hai pod không nhận trùng.
CREATE OR REPLACE FUNCTION dataset_readiness_claim_due()
RETURNS UUID
LANGUAGE sql
AS $$
    DELETE FROM dataset_readiness_stale WHERE dataset_id = (
        SELECT s.dataset_id FROM dataset_readiness_stale s
        LEFT JOIN dataset_readiness r USING (dataset_id)
        WHERE s.since < clock_timestamp() - make_interval(secs => 30 + coalesce(r.n_assets, 0) / 1000)
        ORDER BY s.since LIMIT 1 FOR UPDATE OF s SKIP LOCKED
    ) RETURNING dataset_id;
$$;

-- FOR EACH ROW là cố ý: mỗi dòng ở đây là MỘT cặp (transaction, dataset), nên
-- trigger chạy đúng một lần cho mỗi dataset bị chạm, không phụ thuộc số câu
-- lệnh hay số dòng nhãn.
DROP TRIGGER IF EXISTS dataset_readiness_pending_flush ON dataset_readiness_pending;
CREATE CONSTRAINT TRIGGER dataset_readiness_pending_flush
    AFTER INSERT ON dataset_readiness_pending
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION dataset_readiness_flush();

CREATE OR REPLACE FUNCTION dataset_readiness_defer_new()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM dataset_readiness_defer(dataset_id) FROM (SELECT DISTINCT dataset_id FROM new_rows) touched;
    RETURN NULL;
END;
$$;
CREATE OR REPLACE FUNCTION dataset_readiness_defer_both()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM dataset_readiness_defer(dataset_id) FROM (
        SELECT dataset_id FROM new_rows UNION SELECT dataset_id FROM old_rows) touched;
    RETURN NULL;
END;
$$;
CREATE OR REPLACE FUNCTION dataset_readiness_defer_old()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM dataset_readiness_defer(dataset_id) FROM (SELECT DISTINCT dataset_id FROM old_rows) touched;
    RETURN NULL;
END;
$$;

-- ── Trigger: cái gì làm readiness đổi ─────────────────────────────────────────
-- STATEMENT-level + REFERENCING TRANSITION TABLE, KHÔNG phải FOR EACH ROW.
-- Đây là điểm sống còn về hiệu năng, không phải sở thích: ingest ghi
-- image_aliases bằng executemany theo lô (db/ingest_batches.py::
-- _write_batch_rows) và một lần bung archive lớn nạp cả TRIỆU alias. Trigger
-- row-level sẽ chạy một triệu lần recompute — biến một lần nạp thành nhiều giờ.
-- Statement-level chạy ĐÚNG MỘT LẦN cho mỗi câu lệnh, đọc bảng chuyển tiếp để
-- biết những dataset_id nào bị chạm, rồi recompute mỗi bộ một lần.
--
-- Vì sao gom dataset_id qua UNION của new_rows/old_rows: một UPDATE có thể
-- chuyển alias giữa hai dataset (không xảy ra hôm nay, nhưng trigger không nên
-- phụ thuộc vào điều đó), và một DELETE chỉ có old_rows. Lấy hợp của hai phía
-- là cách duy nhất đúng cho cả ba thao tác mà không cần ba hàm riêng.
CREATE OR REPLACE FUNCTION dataset_readiness_touch()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN
        SELECT dataset_id FROM new_rows
        UNION
        SELECT dataset_id FROM old_rows
    LOOP
        PERFORM dataset_readiness_recompute(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

-- Biến thể chỉ-INSERT / chỉ-DELETE: PostgreSQL từ chối REFERENCING OLD TABLE
-- trên trigger INSERT (và NEW TABLE trên DELETE), nên không dùng chung được
-- một hàm cho cả ba thao tác dù thân hàm giống hệt.
CREATE OR REPLACE FUNCTION dataset_readiness_touch_new()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN SELECT DISTINCT dataset_id FROM new_rows LOOP
        PERFORM dataset_readiness_recompute(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION dataset_readiness_touch_old()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN SELECT DISTINCT dataset_id FROM old_rows LOOP
        PERFORM dataset_readiness_recompute(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

-- image_aliases: nguồn của n_assets, modalities, và (gián tiếp) n_labeled.
DROP TRIGGER IF EXISTS image_aliases_readiness_insert ON image_aliases;
CREATE TRIGGER image_aliases_readiness_insert
    AFTER INSERT ON image_aliases
    REFERENCING NEW TABLE AS new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_touch_new();

DROP TRIGGER IF EXISTS image_aliases_readiness_update ON image_aliases;
CREATE TRIGGER image_aliases_readiness_update
    AFTER UPDATE ON image_aliases
    REFERENCING NEW TABLE AS new_rows OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_touch();

DROP TRIGGER IF EXISTS image_aliases_readiness_delete ON image_aliases;
CREATE TRIGGER image_aliases_readiness_delete
    AFTER DELETE ON image_aliases
    REFERENCING OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_touch_old();

-- annotation_sets: nguồn của n_annotation_sets, formats, modalities (qua
-- task_definitions), và n_labeled (qua annotation_set_assets). review_status
-- và supersedes đổi đều làm tập "active" đổi, nên UPDATE cũng phải bắt.
DROP TRIGGER IF EXISTS annotation_sets_readiness_insert ON annotation_sets;
CREATE TRIGGER annotation_sets_readiness_insert
    AFTER INSERT ON annotation_sets
    REFERENCING NEW TABLE AS new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_defer_new();

DROP TRIGGER IF EXISTS annotation_sets_readiness_update ON annotation_sets;
CREATE TRIGGER annotation_sets_readiness_update
    AFTER UPDATE ON annotation_sets
    REFERENCING NEW TABLE AS new_rows OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_defer_both();

DROP TRIGGER IF EXISTS annotation_sets_readiness_delete ON annotation_sets;
CREATE TRIGGER annotation_sets_readiness_delete
    AFTER DELETE ON annotation_sets
    REFERENCING OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_defer_old();

-- dataset_versions: nguồn của n_frozen_versions. dataset_id NULLABLE ở bảng
-- này (version mồ côi sau khi dataset bị xoá), nên lọc NULL trước khi
-- recompute — recompute(NULL) không tìm thấy dataset nào và sẽ lặng lẽ không
-- làm gì, nhưng lọc ở đây rẻ hơn và nói rõ ý định.
CREATE OR REPLACE FUNCTION dataset_versions_readiness_touch()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN
        SELECT dataset_id FROM new_rows WHERE dataset_id IS NOT NULL
        UNION
        SELECT dataset_id FROM old_rows WHERE dataset_id IS NOT NULL
    LOOP
        PERFORM dataset_readiness_recompute(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS dataset_versions_readiness_insert ON dataset_versions;
CREATE TRIGGER dataset_versions_readiness_insert
    AFTER INSERT ON dataset_versions
    REFERENCING NEW TABLE AS new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_touch_new();

DROP TRIGGER IF EXISTS dataset_versions_readiness_delete ON dataset_versions;
CREATE TRIGGER dataset_versions_readiness_delete
    AFTER DELETE ON dataset_versions
    REFERENCING OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION dataset_readiness_touch_old();

-- annotation_set_assets: nguồn TRỰC TIẾP của n_labeled_assets. Bảng này
-- không có cột dataset_id — phải đi qua annotation_sets để biết bộ nào bị
-- chạm, nên cần hàm riêng chứ không dùng lại được ba hàm ở trên.
--
-- Chỉ INSERT và DELETE: bảng chỉ gồm khoá chính + content_sha256, không có
-- đường ghi nào UPDATE nó (db/annotations.py chỉ executemany INSERT, xoá thì
-- theo CASCADE từ annotation_sets).
CREATE OR REPLACE FUNCTION annotation_set_assets_readiness_touch()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN
        SELECT DISTINCT s.dataset_id
        FROM changed_rows c
        JOIN annotation_sets s ON s.annotation_set_id = c.annotation_set_id
    LOOP
        -- Hoãn tới COMMIT, xem dataset_readiness_pending.
        PERFORM dataset_readiness_defer(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS annotation_set_assets_readiness_insert ON annotation_set_assets;
CREATE TRIGGER annotation_set_assets_readiness_insert
    AFTER INSERT ON annotation_set_assets
    REFERENCING NEW TABLE AS changed_rows
    FOR EACH STATEMENT EXECUTE FUNCTION annotation_set_assets_readiness_touch();

-- DELETE: khi annotation_set bị xoá, CASCADE xoá các dòng này TRƯỚC dòng cha,
-- nên JOIN ngược về annotation_sets vẫn thấy được dataset_id. Nếu cả set cũng
-- vừa bị xoá thì trigger DELETE trên annotation_sets recompute lần nữa —
-- thừa một lần tính, không sai.
DROP TRIGGER IF EXISTS annotation_set_assets_readiness_delete ON annotation_set_assets;
CREATE TRIGGER annotation_set_assets_readiness_delete
    AFTER DELETE ON annotation_set_assets
    REFERENCING OLD TABLE AS changed_rows
    FOR EACH STATEMENT EXECUTE FUNCTION annotation_set_assets_readiness_touch();

-- blobs.status: 'active' -> 'quarantined'/'deleted' loại ảnh khỏi n_assets của
-- MỌI dataset đang alias tới byte đó. Không có dataset_id ở đây — phải đi
-- ngược qua image_aliases.
--
-- Chỉ UPDATE, và chỉ khi status thật sự đổi (WHEN): blobs được INSERT ... ON
-- CONFLICT DO NOTHING trong vòng lặp ingest với hàng nghìn dòng mỗi lô, và
-- một blob MỚI luôn chưa có alias nào trỏ tới nên không thể làm đổi readiness
-- của ai. Bắt INSERT ở đây chỉ tốn một lần quét vô ích trên mỗi lô ingest.
CREATE OR REPLACE FUNCTION blobs_readiness_touch()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    touched UUID;
BEGIN
    FOR touched IN
        SELECT DISTINCT a.dataset_id
        FROM new_rows n
        JOIN old_rows o ON o.content_sha256 = n.content_sha256
        JOIN image_aliases a ON a.content_sha256 = n.content_sha256
        WHERE n.status IS DISTINCT FROM o.status
    LOOP
        PERFORM dataset_readiness_recompute(touched);
    END LOOP;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS blobs_readiness_update ON blobs;
CREATE TRIGGER blobs_readiness_update
    AFTER UPDATE ON blobs
    REFERENCING NEW TABLE AS new_rows OLD TABLE AS old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION blobs_readiness_touch();

-- datasets: dataset MỚI phải có ngay một dòng readiness (rỗng) — nếu không,
-- INNER JOIN ở db/datasets.py::search_datasets/dataset() sẽ làm nó BIẾN MẤT
-- khỏi trang chủ cho tới khi có ảnh đầu tiên. Đây chính là loại lỗi mà việc
-- chuyển từ view sang bảng có thể gây ra nếu bỏ sót, nên nó nằm ở trigger chứ
-- không nằm trong create_dataset() phía Python: mọi đường tạo dataset đều đi
-- qua đây, kể cả seed/test/psql thủ công.
CREATE OR REPLACE FUNCTION datasets_readiness_seed()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO dataset_readiness (dataset_id)
    SELECT dataset_id FROM new_rows
    ON CONFLICT (dataset_id) DO NOTHING;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS datasets_readiness_seed_insert ON datasets;
CREATE TRIGGER datasets_readiness_seed_insert
    AFTER INSERT ON datasets
    REFERENCING NEW TABLE AS new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION datasets_readiness_seed();

-- ── Backfill ──────────────────────────────────────────────────────────────────
-- Chạy MỘT LẦN cho dataset chưa có dòng readiness: lần migrate đầu tiên (bảng
-- vừa được tạo, chưa dòng nào) và mọi dataset tạo trước khi có trigger seed.
-- Idempotent — lần chạy schema.sql sau đó không tìm thấy dataset nào thiếu và
-- không làm gì. KHÔNG dùng để "sửa" dòng đã có: recompute toàn bộ mỗi lần khởi
-- động sẽ trả lại đúng cái giá 7,5 giây mà thay đổi này sinh ra để loại bỏ.
DO $$
DECLARE
    missing UUID;
BEGIN
    FOR missing IN
        SELECT d.dataset_id FROM datasets d
        LEFT JOIN dataset_readiness r ON r.dataset_id = d.dataset_id
        WHERE r.dataset_id IS NULL
    LOOP
        PERFORM dataset_readiness_recompute(missing);
    END LOOP;
END $$;

-- Mốc thời gian TẤT ĐỊNH cho landing key của đường file lớn.
--
-- landing_key() nhúng `dt=<ngày>` vào đường dẫn object. Nếu lấy ngày bằng
-- now() ở lúc claim thì một item được giao lại qua nửa đêm sẽ land vào key
-- khác với lượt trước — nghĩa là bỏ lại một object mồ côi (với file 68 GB là
-- tiền lưu trữ thật) và mất toàn bộ phần archive đã bung, vì
-- unpack_archive_to_dataset() nối lại theo archive_key. created_at là mốc duy
-- nhất không đổi qua mọi lượt thử lại.
--
-- DEFAULT now() phủ cả dòng đã có từ trước: chúng chưa từng được tải theo
-- đường này nên lấy thời điểm migrate là đủ đúng.
ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- Pha BUNG của đường file lớn, tách khỏi pha tải.
--
-- Không có hai cột này thì item nằm ở 'fetching' suốt cả hai pha, và UI nói
-- "Đang tải" trong 3 giờ sau khi việc tải đã xong từ lâu — không phân biệt
-- được với treo. Đã gặp thật khi bung 1 triệu ảnh từ một archive 68 GB:
-- bytes_downloaded đứng ở 100% suốt, còn người dùng không có tín hiệu nào.
--
-- unpack_started_at là thứ đổi trạng thái hiển thị; images_unpacked là con số
-- để vẽ tiến độ. Cả hai chỉ khác NULL/0 với item đi đường file lớn.
ALTER TABLE ingest_source_items
    ADD COLUMN IF NOT EXISTS unpack_started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS images_unpacked BIGINT NOT NULL DEFAULT 0;

-- CVAT task IDs have their own namespace.
CREATE TABLE IF NOT EXISTS cvat_projects (
    dataset_id UUID PRIMARY KEY REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL UNIQUE
);

-- Class names a dataset's labels may carry that CVAT shows under another class (target_name) or not at
-- all (NULL). Prelabels sometimes name a class by a table column or a numbered paragraph; an alias keeps
-- the CVAT project to its agreed classes without rewriting the stored annotation sets.
CREATE TABLE IF NOT EXISTS cvat_label_aliases (
    dataset_id  UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL CHECK (source_name <> '' AND source_name = btrim(source_name)),
    target_name TEXT CHECK (target_name IS NULL OR (target_name <> '' AND target_name <> source_name)),
    updated_by  TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset_id, source_name)
);

-- Orientation corrections for images stored rotated or mirrored (EXIF orientation codes, applied after the
-- file's own EXIF). Labels are drawn on the corrected image; exports write corrected pixels. 1 has no row.
CREATE TABLE IF NOT EXISTS image_orientations (
    dataset_id     UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    content_sha256 BYTEA NOT NULL CHECK (octet_length(content_sha256) = 32),
    orientation    SMALLINT NOT NULL CHECK (orientation BETWEEN 2 AND 8),
    updated_by     TEXT NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset_id, content_sha256)
);

CREATE TABLE IF NOT EXISTS cvat_assignment_deletions (
    dataset_id UUID PRIMARY KEY REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    phase TEXT NOT NULL CHECK (phase IN ('saving', 'deleting')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cvat_tasks (
    task_id BIGINT PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    task TEXT NOT NULL REFERENCES task_definitions(task),
    title TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    request_id TEXT,
    ready BOOLEAN NOT NULL DEFAULT FALSE,
    last_annotation_set_id UUID REFERENCES annotation_sets(annotation_set_id) ON DELETE SET NULL
);

-- Gộp loại nhãn trùng (2026-11-23, xem storage_api/task_aliases.py): text-detection và
-- zero-shot-object-detection thành object-detection, zero-shot-image-classification thành
-- image-classification. Đổi tag đã lưu (giữ thứ tự, bỏ trùng) rồi xoá các dòng từ vựng cũ.
UPDATE datasets d SET task_categories = ARRAY(
    SELECT merged.task FROM (
        SELECT CASE tag WHEN 'text-detection' THEN 'object-detection'
                        WHEN 'zero-shot-object-detection' THEN 'object-detection'
                        WHEN 'zero-shot-image-classification' THEN 'image-classification'
                        ELSE tag END AS task, min(position) AS position
        FROM unnest(d.task_categories) WITH ORDINALITY AS listed(tag, position)
        GROUP BY 1) merged
    ORDER BY merged.position)
WHERE d.task_categories && ARRAY['text-detection', 'zero-shot-object-detection', 'zero-shot-image-classification'];
UPDATE cvat_tasks SET task = CASE task WHEN 'zero-shot-image-classification' THEN 'image-classification' ELSE 'object-detection' END
WHERE task IN ('text-detection', 'zero-shot-object-detection', 'zero-shot-image-classification');
DELETE FROM task_definitions WHERE task IN ('text-detection', 'zero-shot-object-detection', 'zero-shot-image-classification');
CREATE INDEX IF NOT EXISTS cvat_tasks_dataset_idx ON cvat_tasks(dataset_id);
CREATE TABLE IF NOT EXISTS cvat_task_assets (
    task_id BIGINT NOT NULL REFERENCES cvat_tasks(task_id) ON DELETE CASCADE,
    content_sha256 BYTEA NOT NULL REFERENCES images(content_sha256),
    PRIMARY KEY(task_id, content_sha256)
);

CREATE TABLE IF NOT EXISTS cvat_task_rebuilds (
    operation_key TEXT NOT NULL,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    source_task_id BIGINT NOT NULL REFERENCES cvat_tasks(task_id) ON DELETE CASCADE,
    target_task_id BIGINT,
    request_id TEXT,
    config JSON NOT NULL,
    hashes TEXT[] NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('planned', 'active', 'complete')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (operation_key, source_task_id)
);

ALTER TABLE cvat_tasks ADD COLUMN IF NOT EXISTS label_tasks TEXT[];
UPDATE cvat_tasks SET label_tasks=ARRAY[task] WHERE label_tasks IS NULL;
ALTER TABLE cvat_tasks ALTER COLUMN label_tasks SET NOT NULL;
ALTER TABLE cvat_tasks ALTER COLUMN label_tasks SET DEFAULT '{}';
ALTER TABLE cvat_tasks ADD COLUMN IF NOT EXISTS sync_revision TEXT;
ALTER TABLE cvat_tasks ADD COLUMN IF NOT EXISTS sync_error TEXT;
ALTER TABLE cvat_tasks ADD COLUMN IF NOT EXISTS synced_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS cvat_job_sync (
    job_id BIGINT PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES cvat_tasks(task_id) ON DELETE CASCADE,
    revision TEXT NOT NULL,
    approved BOOLEAN NOT NULL,
    annotation_set_id UUID NOT NULL REFERENCES annotation_sets(annotation_set_id),
    assets BYTEA[] NOT NULL,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE cvat_tasks ADD COLUMN IF NOT EXISTS archived BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE datasets ADD COLUMN IF NOT EXISTS working_content_revision BIGINT NOT NULL DEFAULT 0;

-- Serialize in-flight ingest/label writes with the start of a persisted revert.
CREATE OR REPLACE FUNCTION guard_workspace_revert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target UUID; reverting TEXT; schema_staged BOOLEAN := FALSE;
BEGIN
    IF current_setting('dataset_hub.reverting', true) = 'on' THEN
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF TG_TABLE_NAME = 'annotation_set_assets' THEN
        SELECT dataset_id, coalesce(metadata->>'kie_schema_staged','false') = 'true' INTO target, schema_staged FROM annotation_sets
        WHERE annotation_set_id = CASE WHEN TG_OP = 'DELETE' THEN OLD.annotation_set_id ELSE NEW.annotation_set_id END;
    ELSE
        target := CASE WHEN TG_OP = 'DELETE' THEN OLD.dataset_id ELSE NEW.dataset_id END;
        IF TG_TABLE_NAME = 'annotation_sets' THEN
            schema_staged := coalesce(CASE WHEN TG_OP = 'DELETE' THEN OLD.metadata ELSE NEW.metadata END->>'kie_schema_staged','false') = 'true';
        END IF;
    END IF;
    SELECT working_revert_version INTO reverting FROM datasets WHERE dataset_id=target FOR KEY SHARE;
    IF reverting IS NOT NULL THEN
        RAISE EXCEPTION 'Dataset % is reverting to %; finish the revert before changing data', target, reverting USING ERRCODE='55000';
    END IF;
    IF NOT schema_staged THEN
        UPDATE datasets SET working_content_revision=working_content_revision+1 WHERE dataset_id=target;
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS image_aliases_revert_guard ON image_aliases;
CREATE TRIGGER image_aliases_revert_guard BEFORE INSERT OR UPDATE OR DELETE ON image_aliases
    FOR EACH ROW EXECUTE FUNCTION guard_workspace_revert();
DROP TRIGGER IF EXISTS annotation_sets_revert_guard ON annotation_sets;
CREATE TRIGGER annotation_sets_revert_guard BEFORE INSERT OR UPDATE OR DELETE ON annotation_sets
    FOR EACH ROW EXECUTE FUNCTION guard_workspace_revert();
DROP TRIGGER IF EXISTS annotation_assets_revert_guard ON annotation_set_assets;
CREATE TRIGGER annotation_assets_revert_guard BEFORE INSERT OR UPDATE OR DELETE ON annotation_set_assets
    FOR EACH ROW EXECUTE FUNCTION guard_workspace_revert();

-- Logical image identity survives content replacement and workspace restoration.
ALTER TABLE image_aliases ADD COLUMN IF NOT EXISTS asset_id UUID;
UPDATE image_aliases SET asset_id=alias_id WHERE asset_id IS NULL;
-- Older restores recorded their source alias in landing_key before asset_id existed.
-- Follow that explicit lineage as well as replacement edges; never infer identity from a filename.
WITH RECURSIVE edges AS (
    SELECT alias_id AS parent_id, superseded_by AS child_id
    FROM image_aliases WHERE superseded_by IS NOT NULL
    UNION
    SELECT parent.alias_id, child.alias_id
    FROM image_aliases child JOIN image_aliases parent
      ON parent.dataset_id=child.dataset_id
      AND parent.alias_id::text=split_part(child.landing_key, '/', 3)
    WHERE child.landing_key LIKE 'version-revert/%'
), identities AS (
    SELECT a.alias_id, a.asset_id FROM image_aliases a
    WHERE NOT EXISTS (SELECT 1 FROM edges e WHERE e.child_id=a.alias_id)
    UNION
    SELECT e.child_id, parent.asset_id
    FROM identities parent JOIN edges e ON e.parent_id=parent.alias_id
)
UPDATE image_aliases a SET asset_id=i.asset_id FROM identities i
WHERE a.alias_id=i.alias_id AND a.asset_id IS DISTINCT FROM i.asset_id;
ALTER TABLE image_aliases ALTER COLUMN asset_id SET DEFAULT gen_random_uuid();
ALTER TABLE image_aliases ALTER COLUMN asset_id SET NOT NULL;
CREATE INDEX IF NOT EXISTS image_aliases_asset_id_idx ON image_aliases(dataset_id, asset_id);
CREATE OR REPLACE FUNCTION inherit_image_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.superseded_by IS NOT NULL AND NEW.superseded_by IS DISTINCT FROM OLD.superseded_by THEN
        UPDATE image_aliases SET asset_id=OLD.asset_id WHERE alias_id=NEW.superseded_by;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS inherit_image_identity ON image_aliases;
CREATE TRIGGER inherit_image_identity AFTER UPDATE OF superseded_by ON image_aliases
FOR EACH ROW EXECUTE FUNCTION inherit_image_identity();

CREATE TABLE IF NOT EXISTS workspace_updates (
    update_id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    payload JSON NOT NULL,
    completed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- Opaque plans retain original label text, including escaped U+0000 unsupported by JSONB.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = current_schema() AND table_name = 'workspace_updates'
                 AND column_name = 'payload' AND data_type = 'jsonb') THEN
        ALTER TABLE workspace_updates ALTER COLUMN payload TYPE JSON USING payload::json;
    END IF;
END;
$$;

-- Rebuildable indexes are separate from immutable Iceberg snapshots and S3 blobs.
CREATE TABLE IF NOT EXISTS comparison_indexes (
    index_key TEXT PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    version_name TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('version','working','empty')),
    revision BIGINT,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','building','ready','failed')),
    processed BIGINT NOT NULL DEFAULT 0,
    total BIGINT NOT NULL DEFAULT 0,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS comparison_artifacts (
    artifact_key TEXT PRIMARY KEY,
    annotation_set_id UUID NOT NULL,
    state TEXT NOT NULL DEFAULT 'queued',
    row_count BIGINT NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS comparison_label_rows (
    artifact_key TEXT NOT NULL REFERENCES comparison_artifacts(artifact_key) ON DELETE CASCADE,
    reference TEXT NOT NULL,
    object_hashes BYTEA[] NOT NULL,
    label_count BIGINT NOT NULL,
    label JSONB NOT NULL,
    PRIMARY KEY(artifact_key, reference)
);
CREATE TABLE IF NOT EXISTS comparison_members (
    index_key TEXT NOT NULL REFERENCES comparison_indexes(index_key) ON DELETE CASCADE,
    asset_id UUID NOT NULL,
    image_hash BYTEA NOT NULL,
    label_hash BYTEA NOT NULL,
    metadata_hash BYTEA NOT NULL,
    split TEXT NOT NULL,
    label_count BIGINT NOT NULL,
    member JSONB NOT NULL,
    labels JSONB NOT NULL,
    PRIMARY KEY(index_key, asset_id)
);
CREATE TABLE IF NOT EXISTS comparison_summaries (
    before_key TEXT NOT NULL REFERENCES comparison_indexes(index_key) ON DELETE CASCADE,
    after_key TEXT NOT NULL REFERENCES comparison_indexes(index_key) ON DELETE CASCADE,
    summary JSONB NOT NULL,
    PRIMARY KEY(before_key,after_key)
);
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS search_ready BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS search_requested BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS search_linked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS search_cursor UUID;
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS search_error TEXT;
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS task_coverage JSONB;
-- Leave existing rows NULL. Scheduling falls back to their original creation time.
ALTER TABLE comparison_indexes ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS annotation_search_members (
    index_key TEXT NOT NULL,
    asset_id UUID NOT NULL,
    artifact_key TEXT NOT NULL,
    reference TEXT NOT NULL,
    PRIMARY KEY(index_key,asset_id,artifact_key,reference),
    FOREIGN KEY(index_key,asset_id) REFERENCES comparison_members(index_key,asset_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS annotation_search_members_ref_idx ON annotation_search_members(artifact_key,reference,index_key,asset_id);
CREATE TABLE IF NOT EXISTS annotation_search_jobs (
    artifact_key TEXT PRIMARY KEY REFERENCES comparison_artifacts(artifact_key) ON DELETE CASCADE,
    state TEXT NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','ready','failed')),
    last_reference TEXT,
    processed BIGINT NOT NULL DEFAULT 0,
    error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS annotation_search_rows (
    artifact_key TEXT NOT NULL,
    reference TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY(artifact_key,reference,ordinal),
    FOREIGN KEY(artifact_key,reference) REFERENCES comparison_label_rows(artifact_key,reference) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS annotation_search_category_idx ON annotation_search_rows(category);
CREATE INDEX IF NOT EXISTS annotation_search_text_idx ON annotation_search_rows USING gin(content gin_trgm_ops);
CREATE OR REPLACE FUNCTION queue_version_comparison() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.dataset_id IS NOT NULL AND NEW.members_snapshot_id IS NOT NULL THEN
        INSERT INTO comparison_indexes(index_key,dataset_id,version_name,kind,total)
        VALUES ('v3:'||NEW.dataset_id||':'||NEW.members_snapshot_id||':'||encode(NEW.manifest_sha256,'hex'),
                NEW.dataset_id,NEW.dataset_version,'version',NEW.member_count)
        ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS queue_version_comparison ON dataset_versions;
CREATE TRIGGER queue_version_comparison AFTER INSERT ON dataset_versions
    FOR EACH ROW EXECUTE FUNCTION queue_version_comparison();
CREATE OR REPLACE FUNCTION queue_annotation_comparison() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO comparison_artifacts(artifact_key,annotation_set_id)
    VALUES ('v3:'||encode(NEW.content_sha256,'hex')||':'||NEW.task||':'||NEW.annotation_format,NEW.annotation_set_id)
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS queue_annotation_comparison ON annotation_sets;
CREATE TRIGGER queue_annotation_comparison AFTER INSERT ON annotation_sets
    FOR EACH ROW EXECUTE FUNCTION queue_annotation_comparison();
CREATE INDEX IF NOT EXISTS comparison_members_fingerprints
    ON comparison_members(index_key,asset_id)
    INCLUDE(image_hash,label_hash,metadata_hash,split,label_count);

-- Downloaded archives remain in landing until the owner selects their contents.
CREATE TABLE IF NOT EXISTS ingest_archive_reviews (
    review_id UUID PRIMARY KEY,
    source_id UUID NOT NULL REFERENCES ingest_sources(source_id) ON DELETE CASCADE,
    item_index INTEGER NOT NULL,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    archive_key TEXT NOT NULL,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued','extracting','review','importing','done','failed')),
    phase TEXT NOT NULL CHECK (phase IN ('extract','import')),
    error TEXT,
    created_by TEXT NOT NULL,
    task TEXT NOT NULL DEFAULT 'object-detection',
    label_format TEXT NOT NULL DEFAULT 'coco' CHECK(label_format IN ('coco','custom')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(source_id,item_index)
);
CREATE TABLE IF NOT EXISTS ingest_archive_entries (
    review_id UUID NOT NULL REFERENCES ingest_archive_reviews(review_id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    landing_key TEXT NOT NULL,
    size_bytes BIGINT NOT NULL CHECK(size_bytes>=0),
    role TEXT NOT NULL DEFAULT 'ignore' CHECK(role IN ('data','label','ignore')),
    content_sha256 TEXT,
    PRIMARY KEY(review_id,path)
);
CREATE INDEX IF NOT EXISTS ingest_archive_entries_path_idx ON ingest_archive_entries(review_id,path text_pattern_ops);

ALTER TABLE ingest_archive_reviews ADD COLUMN IF NOT EXISTS total_files BIGINT;
ALTER TABLE ingest_archive_reviews ADD COLUMN IF NOT EXISTS duplicate_files BIGINT NOT NULL DEFAULT 0;

ALTER TABLE ingest_archive_reviews DROP CONSTRAINT IF EXISTS ingest_archive_reviews_label_format_check;
ALTER TABLE ingest_archive_reviews ADD CONSTRAINT ingest_archive_reviews_label_format_check CHECK(label_format IN ('coco','custom','yolo'));

CREATE TABLE IF NOT EXISTS upload_sessions (
    session_id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    client_key TEXT NOT NULL,
    source_system TEXT NOT NULL,
    source_root TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('scanning','uploading','completed','failed')),
    discovered_files BIGINT NOT NULL DEFAULT 0 CHECK(discovered_files >= 0),
    total_bytes BIGINT NOT NULL DEFAULT 0 CHECK(total_bytes >= 0),
    uploaded_files BIGINT NOT NULL DEFAULT 0 CHECK(uploaded_files >= 0),
    uploaded_bytes BIGINT NOT NULL DEFAULT 0 CHECK(uploaded_bytes >= 0),
    committed_files BIGINT NOT NULL DEFAULT 0 CHECK(committed_files >= 0),
    failed_files BIGINT NOT NULL DEFAULT 0 CHECK(failed_files >= 0),
    error TEXT,
    created_by UUID REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(dataset_id, client_key)
);
CREATE INDEX IF NOT EXISTS upload_sessions_dataset_updated_idx
    ON upload_sessions(dataset_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS upload_session_batches (
    session_id UUID NOT NULL REFERENCES upload_sessions(session_id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL,
    request_body JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK(status IN ('queued','running','completed','failed')),
    report JSONB,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(session_id,batch_id)
);
CREATE INDEX IF NOT EXISTS upload_session_batches_claim_idx
    ON upload_session_batches(created_at)
    WHERE status IN ('queued','running');

CREATE INDEX IF NOT EXISTS image_aliases_custom_document_idx
ON image_aliases(dataset_id, (attrs->'custom_source'->>'document_id'))
WHERE superseded_by IS NULL AND discarded_at IS NULL
    AND attrs->'custom_source'->>'document_id' IS NOT NULL;

-- Account roles share the existing Hub identity and token lifecycle.
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_annotator boolean NOT NULL DEFAULT false;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_exclusive_account_role') THEN
        ALTER TABLE users ADD CONSTRAINT users_exclusive_account_role CHECK (NOT (is_admin AND is_annotator));
    END IF;
END $$;

ALTER TABLE cvat_task_assets ADD COLUMN IF NOT EXISTS page_order integer CHECK (page_order >= 0);

-- Preparation only: drafts never grant access or change native assignments.
CREATE TABLE IF NOT EXISTS workforce_team_drafts (
    dataset_id UUID PRIMARY KEY REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    configuration JSONB NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    updated_by UUID NOT NULL REFERENCES users(user_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS workforce_quota_draft (
    singleton BOOLEAN PRIMARY KEY CHECK (singleton),
    configuration JSONB NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    updated_by UUID NOT NULL REFERENCES users(user_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS cvat_provision_runs (
    dataset_id UUID PRIMARY KEY REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    configuration JSONB NOT NULL,
    cvat_user_id BIGINT NOT NULL,
    actor TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'completed', 'failed')),
    error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS model_publications (
    id uuid PRIMARY KEY,
    run_name text NOT NULL UNIQUE,
    repository text NOT NULL,
    state text NOT NULL CHECK (state IN ('waiting_training','exporting','uploading','uploaded','ready','released','failed','removed')),
    checkpoint text,
    revision_id text,
    deployment_id text,
    verified_model_version_id text,
    verified_at timestamptz,
    released_at timestamptz,
    error text,
    metrics jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE model_publications DROP CONSTRAINT IF EXISTS model_publications_state_check;
ALTER TABLE model_publications ADD CONSTRAINT model_publications_state_check
    CHECK (state IN ('waiting_training','exporting','uploading','uploaded','ready','released','failed','removed'));

-- A canonical child keeps its source landing key; only source uploads are unique per landing object.
ALTER TABLE annotation_sets DROP CONSTRAINT IF EXISTS annotation_sets_dataset_id_landing_key_key;
CREATE UNIQUE INDEX IF NOT EXISTS annotation_sets_source_landing_key_idx
    ON annotation_sets(dataset_id,landing_key) WHERE NOT (metadata ? 'hub_normalization');

-- Batch inference with an OpenAI-compatible endpoint; finished runs commit one pending-review COCO set.
-- The endpoint key is never stored: a preset run re-reads it from INFER_ENDPOINTS for every image.
CREATE TABLE IF NOT EXISTS infer_runs (
    run_id UUID PRIMARY KEY,
    dataset_id UUID NOT NULL REFERENCES datasets(dataset_id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('running', 'merging', 'done', 'failed', 'cancelled')),
    preset TEXT,
    endpoint_url TEXT NOT NULL,
    model TEXT NOT NULL,
    task TEXT NOT NULL,
    prompt TEXT NOT NULL,
    max_tokens INT NOT NULL,
    n_total BIGINT NOT NULL,
    annotation_set_id UUID,
    error_msg TEXT,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS infer_runs_dataset_idx ON infer_runs(dataset_id, created_at DESC);
CREATE TABLE IF NOT EXISTS infer_run_items (
    run_id UUID NOT NULL REFERENCES infer_runs(run_id) ON DELETE CASCADE,
    content_sha256 TEXT NOT NULL,
    original_name TEXT NOT NULL,
    width INT NOT NULL,
    height INT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'claimed', 'done', 'failed')),
    -- Higher runs first: viewing an image moves it to the front of every queue.
    priority BIGINT NOT NULL DEFAULT 0,
    claimed_at TIMESTAMPTZ,
    retry_count INT NOT NULL DEFAULT 0,
    error_msg TEXT,
    raw_text TEXT,
    regions JSONB,
    truncated BOOLEAN NOT NULL DEFAULT FALSE,
    elapsed_ms INT,
    PRIMARY KEY (run_id, content_sha256)
);
-- Regions are kept as the model saw the image (EXIF-upright); the COCO set maps them back to the stored pixels.
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS orientation SMALLINT NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS infer_run_items_open_idx
    ON infer_run_items(priority DESC, run_id, original_name) WHERE status IN ('pending', 'claimed');
-- Review of batch inference: each image is checked, optionally edited, then verified. Verified images
-- are saved by the infer worker into one accepted annotation set per run (infer_runs.verified_set_id;
-- annotation_set_id is the pending set of raw predictions that runs made before review existed).
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS review_status TEXT NOT NULL DEFAULT 'new'
    CHECK (review_status IN ('new', 'edited', 'verified', 'removed'));
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS edited_regions JSONB;
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS reviewed_by TEXT;
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
-- Review time of the version in the saved set; behind reviewed_at means the set is out of date for this image.
ALTER TABLE infer_run_items ADD COLUMN IF NOT EXISTS saved_at TIMESTAMPTZ;
ALTER TABLE infer_runs ADD COLUMN IF NOT EXISTS verified_set_id UUID;
ALTER TABLE infer_runs ADD COLUMN IF NOT EXISTS rebuild_requested_at TIMESTAMPTZ;
ALTER TABLE infer_runs ADD COLUMN IF NOT EXISTS sync_claimed_at TIMESTAMPTZ;
ALTER TABLE infer_runs ADD COLUMN IF NOT EXISTS sync_error TEXT;
CREATE INDEX IF NOT EXISTS infer_run_items_unsaved_idx ON infer_run_items(run_id)
    WHERE review_status = 'verified' AND (saved_at IS NULL OR saved_at < reviewed_at);

-- ═══════════════ AUDIO — bản ghi giọng nói, cùng đường ống với ảnh ═══════════
-- Một dataset chứa đúng một loại media. Ingest từ chối file khác loại, còn
-- CVAT/prelabel/training chỉ nhận dataset 'image' — các luồng đó đọc
-- image_aliases mà không join images, nên ranh giới phải nằm ở mức dataset.
ALTER TABLE datasets ADD COLUMN IF NOT EXISTS media_kind TEXT NOT NULL DEFAULT 'image';
ALTER TABLE datasets DROP CONSTRAINT IF EXISTS datasets_media_kind_check;
ALTER TABLE datasets ADD CONSTRAINT datasets_media_kind_check CHECK (media_kind IN ('image', 'audio'));

-- Bảng mở rộng cho audio, cùng vai trò với `images` (xem đầu file).
CREATE TABLE IF NOT EXISTS audio (
    content_sha256 BYTEA PRIMARY KEY REFERENCES blobs (content_sha256),
    duration_ms    BIGINT NOT NULL CHECK (duration_ms > 0),
    sample_rate    INTEGER NOT NULL CHECK (sample_rate > 0),
    channels       INTEGER NOT NULL CHECK (channels > 0),
    codec          TEXT NOT NULL,
    bit_rate       BIGINT CHECK (bit_rate IS NULL OR bit_rate > 0)
);

-- Alias và liên kết nhãn trỏ vào `blobs` thay vì `images` để nhận cả audio.
-- NOT VALID: mọi dòng cũ trỏ vào images, mà images ⊂ blobs, nên không cần quét
-- lại bảng lớn lúc khởi động; dòng mới vẫn được kiểm đầy đủ. cvat_task_assets
-- vẫn trỏ vào images — audio không bao giờ được vào task CVAT.
DO $$
DECLARE
    link RECORD;
BEGIN
    FOR link IN
        SELECT c.conrelid::regclass AS tbl, c.conname
        FROM pg_constraint c
        WHERE c.contype = 'f' AND c.confrelid = 'images'::regclass
          AND c.conrelid IN ('image_aliases'::regclass, 'annotation_set_assets'::regclass,
                             'annotation_reference_aliases'::regclass)
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', link.tbl, link.conname);
        EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I FOREIGN KEY (content_sha256) '
                       'REFERENCES blobs (content_sha256) NOT VALID', link.tbl, link.conname);
    END LOOP;
END $$;

-- Token MCP tạm thời (7 ngày) do người dùng tự tạo: chỉ mở được /v1/mcp, thu hồi được.
CREATE TABLE IF NOT EXISTS mcp_tokens (
    token_id     UUID PRIMARY KEY,
    user_id      UUID NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    token_hash   BYTEA NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
    label        TEXT NOT NULL DEFAULT '' CHECK (char_length(label) <= 100),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at   TIMESTAMPTZ NOT NULL,
    revoked_at   TIMESTAMPTZ,
    last_used_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS mcp_tokens_user_idx ON mcp_tokens (user_id, created_at DESC);
