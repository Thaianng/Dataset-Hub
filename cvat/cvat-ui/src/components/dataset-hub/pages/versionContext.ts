// Chế độ xem dùng chung giữa ViewerTab + AnnotationsTab: "live" đọc thẳng từ
// API sống (/v1/assets/search, /v1/annotation-sets/search); "frozen" đọc
// đúng partition Iceberg/manifest.json đã ghi lúc freeze — KHÔNG tính lại từ
// DB sống (xem storage_api/version_content.py để biết vì sao).
export type VersionContext = { kind: "live" } | { kind: "frozen"; dataset_version: string };
