import { Link } from "react-router-dom";
import "../components/hf/hf-list.css";

/**
 * GOV-06: liệt kê field của DatasetResponse (storage_api/models.py) kèm mô tả
 * — tra cứu tĩnh, không gọi API. Viết tay theo model thật, không sinh tự
 * động từ schema lúc runtime; nếu model đổi field, trang này phải sửa theo
 * tay (chấp nhận trade-off này để không cần thêm route/infra mới).
 */
interface FieldEntry {
  field: string;
  type: string;
  editable: boolean;
  description: string;
}

const DATASET_FIELDS: FieldEntry[] = [
  { field: "dataset_id", type: "UUID", editable: false, description: "Định danh duy nhất, do client sinh lúc tạo (không đổi được)." },
  { field: "slug", type: "string", editable: false, description: "Định danh dùng trong URL, có thể chứa \"/\" để phân nhóm. Không sửa được qua PATCH." },
  { field: "pretty_name", type: "string", editable: true, description: "Tên hiển thị cho người dùng." },
  { field: "owner", type: "string (display_name)", editable: false, description: "Chủ sở hữu — người tạo hoặc người được admin chuyển quyền." },
  { field: "status", type: "draft | published | deprecated | disabled", editable: true, description: "Vòng đời do người đặt tay, không suy ra từ dữ liệu." },
  { field: "visibility", type: "private | internal | public | restricted | confidential", editable: true, description: "Phân loại nhạy cảm (SRC-06). restricted/confidential hiện chỉ cảnh báo UI, chưa gắn logic chặn truy cập theo mức." },
  { field: "gated", type: "none | auto | manual", editable: true, description: "Cơ chế duyệt truy cập trước khi tải dữ liệu (hiện chưa có luồng duyệt thật gắn theo field này)." },
  { field: "is_synthetic", type: "boolean", editable: true, description: "Dữ liệu tổng hợp/do model sinh ra (SYN-01). Tự khai báo, không có cách phát hiện tự động." },
  { field: "license", type: "string | null", editable: true, description: "Mã giấy phép sử dụng dữ liệu." },
  { field: "task_categories", type: "string[]", editable: true, description: "Các tác vụ ML áp dụng được (vd: object-detection, ocr)." },
  { field: "languages", type: "string[]", editable: true, description: "Ngôn ngữ xuất hiện trong dữ liệu (mã ISO)." },
  { field: "tags", type: "string[]", editable: true, description: "Nhãn tự do phục vụ tìm kiếm/lọc." },
  { field: "annotations_creators", type: "string[]", editable: true, description: "Ai/cái gì tạo ra nhãn (vd: human, model-assisted)." },
  { field: "description", type: "string", editable: true, description: "Mô tả ngắn hiển thị trong danh sách và trang chi tiết." },
  { field: "card_markdown", type: "string | null", editable: true, description: "Tài liệu dài dạng Markdown (dataset card)." },
  { field: "metadata", type: "JSON object", editable: true, description: "Metadata tự do không có schema cố định — dùng cho field đặc thù chưa có cột riêng." },
  { field: "created_at / updated_at", type: "timestamp", editable: false, description: "Server tự set, không sửa qua PATCH." },
  { field: "readiness", type: "empty | unlabeled | partial_labels | ready", editable: false, description: "Suy ra từ dữ liệu thật (có ảnh chưa → có nhãn chưa → đủ nhãn chưa). Không đặt tay được." },
  { field: "modalities / formats", type: "string[]", editable: false, description: "Suy ra từ các asset đã upload thực tế trong dataset." },
  { field: "size_bucket", type: "<1K | 1K-100K | 100K-1M | >1M", editable: false, description: "Suy ra từ số lượng asset thật." },
  { field: "n_assets, n_labeled_assets, n_unlabeled_assets", type: "int", editable: false, description: "Đếm trực tiếp từ dữ liệu, cập nhật theo thời gian thực." },
  { field: "n_annotation_sets, n_frozen_versions", type: "int", editable: false, description: "Đếm số bộ nhãn đã commit và số version đã đóng băng." },
];

export default function DataDictionaryPage() {
  return (
    <div className="hf-scope">
      <header className="topbar wizard-topbar">
        <Link className="brand" to="/datasets" style={{ textDecoration: "none" }}>
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <span className="topbar-divider" />
        <span className="topbar-context">Từ điển dữ liệu</span>
        <div className="spacer" />
        <Link className="toplink wizard-exit" to="/datasets">
          <span aria-hidden="true">←</span> Về danh sách
        </Link>
      </header>

      <div className="wizard">
        <header className="wizard-intro">
          <div>
            <span className="wizard-eyebrow">Tài liệu tra cứu</span>
            <h1>Từ điển dữ liệu — Dataset</h1>
            <p>
              Toàn bộ field mô tả một dataset trong Dataset Hub, lấy đúng theo{" "}
              <code>storage_api/models.py::DatasetResponse</code>. Cột "Sửa được" cho biết field có
              gửi qua <code>PATCH /v1/datasets/&#123;id&#125;</code> được hay không — field suy ra
              (readiness, n_assets, ...) luôn tính lại từ dữ liệu thật, không đặt tay được.
            </p>
          </div>
        </header>

        <section className="wizard-panel">
          <h2>datasets</h2>
          <div className="data-table-wrap" style={{ overflowX: "auto" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Kiểu dữ liệu</th>
                  <th>Sửa được</th>
                  <th>Mô tả</th>
                </tr>
              </thead>
              <tbody>
                {DATASET_FIELDS.map((entry) => (
                  <tr key={entry.field}>
                    <td className="mono">{entry.field}</td>
                    <td className="mono">{entry.type}</td>
                    <td>{entry.editable ? "Có" : "Không"}</td>
                    <td>{entry.description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
