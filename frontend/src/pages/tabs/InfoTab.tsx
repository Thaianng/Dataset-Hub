import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import type { DatasetResponse } from "../../api/types";
import { Icon, type IconName } from "../../components/hf/icons";
import EditDatasetPanel from "./EditDatasetPanel";
import DeleteDatasetDialog from "./DeleteDatasetDialog";
import TrashDatasetDialog from "./TrashDatasetDialog";
import PublishRequestPanel from "./PublishRequestPanel";
import PiiScanPanel from "./PiiScanPanel";

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function formatMetadataValue(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (value === null) return "null";
  const serialized = JSON.stringify(value);
  if (serialized === undefined) {
    throw new TypeError("Dataset metadata contains a value that cannot be rendered as JSON");
  }
  return serialized;
}

function ValueList({ values }: { values: string[] }) {
  if (values.length === 0) return <span className="metadata-empty-value">Chưa thiết lập</span>;
  return (
    <div className="metadata-value-list">
      {values.map((value) => <span key={value}>{value}</span>)}
    </div>
  );
}

function MetadataItem({
  label,
  value,
  icon,
  mono,
}: {
  label: string;
  value: ReactNode;
  icon: IconName;
  mono: boolean;
}) {
  return (
    <div className="metadata-item">
      <span className="metadata-item-icon"><Icon name={icon} /></span>
      <div>
        <small>{label}</small>
        <div className={mono ? "metadata-item-value mono" : "metadata-item-value"}>{value}</div>
      </div>
    </div>
  );
}

export default function InfoTab({
  dataset,
  onUpdated,
}: {
  dataset: DatasetResponse;
  onUpdated: (next: DatasetResponse) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [trashing, setTrashing] = useState(false);
  const navigate = useNavigate();

  if (editing) {
    return (
      <EditDatasetPanel
        dataset={dataset}
        onCancel={() => setEditing(false)}
        onSaved={(next) => {
          onUpdated(next);
          setEditing(false);
        }}
      />
    );
  }

  const customMetadataEntries = Object.entries(dataset.metadata);

  return (
    <div className="info-panel metadata-panel">
      <div className="metadata-hero">
        <div className="metadata-hero-icon"><Icon name="table" /></div>
        <div className="metadata-hero-copy">
          <span>Dataset metadata</span>
          <h2>Thông tin dataset</h2>
          <p>{dataset.description || "Dataset này chưa có mô tả."}</p>
        </div>
        <button type="button" className="btn metadata-edit-button" onClick={() => setEditing(true)}>
          Sửa thông tin
        </button>
      </div>

      <div className="metadata-content">
        <section className="metadata-section">
          <div className="metadata-section-heading">
            <div><span>01</span><h3>Nhận diện</h3></div>
            <p>Định danh và quyền sở hữu của dataset.</p>
          </div>
          <div className="metadata-item-grid">
            <MetadataItem label="Dataset ID" value={dataset.dataset_id} icon="bbox" mono={true} />
            <MetadataItem label="Slug" value={dataset.slug} icon="stack" mono={true} />
            <MetadataItem label="Chủ sở hữu" value={dataset.owner} icon="users" mono={false} />
            <MetadataItem label="Giấy phép" value={dataset.license ?? "Chưa thiết lập"} icon="doc" mono={false} />
            <MetadataItem label="Ngày tạo" value={formatDate(dataset.created_at)} icon="clock" mono={false} />
            <MetadataItem label="Cập nhật gần nhất" value={formatDate(dataset.updated_at)} icon="clock" mono={false} />
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading">
            <div><span>02</span><h3>Quản trị và truy cập</h3></div>
            <p>Trạng thái công bố và phạm vi sử dụng dữ liệu.</p>
          </div>
          <div className="metadata-state-grid">
            <div><small>Trạng thái</small><strong>{dataset.status}</strong></div>
            <div><small>Hiển thị</small><strong>{dataset.visibility}</strong></div>
            <div><small>Kiểm soát truy cập</small><strong>{dataset.gated}</strong></div>
            <div><small>Nguồn dữ liệu</small><strong>{dataset.is_synthetic ? "Tổng hợp" : "Nguyên bản"}</strong></div>
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading">
            <div><span>03</span><h3>Phân loại</h3></div>
            <p>Tác vụ, ngôn ngữ và từ khoá hỗ trợ tìm kiếm.</p>
          </div>
          <div className="metadata-taxonomy-grid">
            <div><small>Loại tác vụ</small><ValueList values={dataset.task_categories} /></div>
            <div><small>Ngôn ngữ</small><ValueList values={dataset.languages} /></div>
            <div><small>Tags</small><ValueList values={dataset.tags} /></div>
            <div><small>Người tạo nhãn</small><ValueList values={dataset.annotations_creators} /></div>
          </div>
        </section>

        <section className="metadata-section metadata-derived-section">
          <div className="metadata-section-heading">
            <div><span>04</span><h3>Suy ra từ dữ liệu</h3></div>
            <p>Các chỉ số được tính trực tiếp từ dữ liệu mới nhất.</p>
          </div>
          <div className="metadata-derived-grid">
            <div><small>Mức sẵn sàng</small><strong>{dataset.readiness}</strong></div>
            <div><small>Quy mô</small><strong>{dataset.size_bucket}</strong><span>{dataset.n_assets.toLocaleString()} ảnh</span></div>
            <div><small>Modalities</small><ValueList values={dataset.modalities} /></div>
            <div><small>Định dạng nhãn</small><ValueList values={dataset.formats} /></div>
          </div>
          <p className="metadata-derived-note"><Icon name="spark" /> Chỉ số được tính lại khi đọc nên luôn phản ánh dữ liệu hiện tại.</p>
        </section>

        {customMetadataEntries.length > 0 && (
          <section className="metadata-section">
            <div className="metadata-section-heading">
              <div><span>05</span><h3>Metadata mở rộng</h3></div>
              <p>Các trường tuỳ chỉnh được lưu cùng dataset.</p>
            </div>
            <div className="metadata-custom-grid">
              {customMetadataEntries.map(([key, value]) => (
                <div key={key}><small>{key}</small><code>{formatMetadataValue(value)}</code></div>
              ))}
            </div>
          </section>
        )}

        <div className="metadata-publish-panel">
          <PublishRequestPanel dataset={dataset} onPublished={onUpdated} />
        </div>

        <PiiScanPanel dataset={dataset} />

        <div className="danger-zone metadata-danger-zone">
          <div>
            <h3>Chuyển vào Trash</h3>
            <p className="empty-hint">
              Ẩn dataset khỏi tìm kiếm, còn khôi phục được trong 7 ngày. Sau đó có thể xoá vĩnh
              viễn từ trang Trash.
            </p>
          </div>
          <button type="button" className="btn danger" onClick={() => setTrashing(true)}>
            Chuyển vào Trash
          </button>
        </div>

        <div className="danger-zone metadata-danger-zone">
          <div>
            <h3>Xoá dataset ngay</h3>
            <p className="empty-hint">
              Xoá vĩnh viễn ngay lập tức, bỏ qua Trash: bộ nhãn và alias ảnh của dataset này khỏi
              registry. Không thể hoàn tác.
            </p>
          </div>
          <button type="button" className="btn danger" onClick={() => setDeleting(true)}>
            Xoá dataset
          </button>
        </div>
      </div>

      {trashing && (
        <TrashDatasetDialog
          dataset={dataset}
          onCancel={() => setTrashing(false)}
          onTrashed={() => navigate("/datasets")}
        />
      )}
      {deleting && (
        <DeleteDatasetDialog
          dataset={dataset}
          onCancel={() => setDeleting(false)}
          onDeleted={() => navigate("/datasets")}
        />
      )}
    </div>
  );
}
