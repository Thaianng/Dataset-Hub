import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import { useState, type ReactNode } from "react";
import { useHistory } from "react-router-dom";
import MergeDatasetDialog from "./MergeDatasetDialog";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import type { DatasetResponse } from "../../api/types";
import { DATASET_STATUS_BY_KEY, GATED_BY_KEY, READINESS_BY_KEY } from "../../vocab";
import { Icon, type IconName } from "../../components/hf/icons";
import EditDatasetPanel from "./EditDatasetPanel";
import DeleteDatasetDialog from "./DeleteDatasetDialog";
import TrashDatasetDialog from "./TrashDatasetDialog";
import PiiScanPanel from "./PiiScanPanel";
import DatasetLinksPanel from "./DatasetLinksPanel";

function formatDate(value: string): string {
  return new Intl.DateTimeFormat(intlLocale, {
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
    throw new TypeError(translate("Dataset metadata contains a value that cannot be rendered as JSON"));
  }
  return serialized;
}

function ValueList({ values }: { values: string[] }): React.JSX.Element {
  if (values.length === 0) return <span className="metadata-empty-value">{translate("Chưa thiết lập")}</span>;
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
}): React.JSX.Element {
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
}): React.JSX.Element {
  const [merging, setMerging] = useState(false);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [trashing, setTrashing] = useState(false);
  const history = useHistory();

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

  // metadata.synthetic có tab Synthetic riêng; không dump JSON dài ở đây.
  const customMetadataEntries = Object.entries(dataset.metadata).filter(([key]) => key !== "synthetic");

  return (
    <div className="info-panel metadata-panel">
      <DatasetTabHeader title={translate("Thông tin")} description={dataset.description || null}
        actions={<><button type="button" className="btn" data-testid="dataset-merge-open" onClick={() => setMerging(true)}>{translate("Gộp dataset")}</button><button type="button" className="btn primary" data-testid=
          "dataset-info-edit" onClick={() => setEditing(true)}>{translate("Sửa thông tin")}</button></>} />
      {merging && <MergeDatasetDialog dataset={dataset} onClose={() => setMerging(false)} onMerged={(next) => {
        setMerging(false); history.push(`/datasets/${next.dataset_id}?tab=info`);
      }} />}

      <div className="metadata-content">
        <DatasetLinksPanel key={dataset.dataset_id} dataset={dataset} />
        <section className="metadata-section">
          <div className="metadata-section-heading">
            <h3>{translate("Nhận diện")}</h3>
          </div>
          <div className="metadata-item-grid">
            <MetadataItem label={translate("Dataset ID")} value={dataset.dataset_id} icon="bbox" mono={true} />
            <MetadataItem label={translate("Slug")} value={dataset.slug} icon="stack" mono={true} />
            <MetadataItem label={translate("Chủ sở hữu")} value={dataset.owner} icon="users" mono={false} />
            <MetadataItem label={translate("Giấy phép")} value={dataset.license ?? "Chưa thiết lập"} icon="doc" mono={false} />
            <MetadataItem label={translate("Ngày tạo")} value={formatDate(dataset.created_at)} icon="clock" mono={false} />
            <MetadataItem label={translate("Cập nhật gần nhất")} value={formatDate(dataset.updated_at)} icon="clock" mono={false} />
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading">
            <h3>{translate("Quản trị và truy cập")}</h3>
          </div>
          <div className="metadata-state-grid">
            <div><small>{translate("Trạng thái")}</small><strong>{DATASET_STATUS_BY_KEY.get(dataset.status)?.label ??
               dataset.status}</strong></div>
            <div><small>{translate("Hiển thị")}</small><strong>{dataset.visibility}</strong></div>
            <div>
              <small>{translate("Kiểm soát truy cập")}</small>
              <strong title={GATED_BY_KEY.get(dataset.gated)?.hint}>
                {GATED_BY_KEY.get(dataset.gated)?.label ?? dataset.gated}
              </strong>
            </div>
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading">
            <h3>{translate("Phân loại")}</h3>
          </div>
          <div className="metadata-taxonomy-grid">
            <div><small>{translate("Loại tác vụ")}</small><ValueList values={dataset.task_categories} /></div>
            <div><small>{translate("Ngôn ngữ")}</small><ValueList values={dataset.languages} /></div>
            <div><small>{translate("Tags")}</small><ValueList values={dataset.tags} /></div>
            <div><small>{translate("Người tạo nhãn")}</small><ValueList values={dataset.annotations_creators} /></div>
          </div>
        </section>

        <section className="metadata-section metadata-derived-section">
          <div className="metadata-section-heading">
            <h3>{translate("Suy ra từ dữ liệu")}</h3>
          </div>
          <div className="metadata-derived-grid">
            <div><small>{translate("Mức sẵn sàng")}</small><strong>{READINESS_BY_KEY.get(dataset.readiness)?.label ??
               dataset.readiness}</strong></div>
            <div><small>{translate("Quy mô")}</small><strong>{dataset.size_bucket}</strong><span>{
              dataset.n_assets.toLocaleString(intlLocale)}{` ${translate("ảnh")}`}</span></div>
            <div><small>{translate("Modalities")}</small><ValueList values={dataset.modalities} /></div>
            <div><small>{translate("Định dạng nhãn")}</small><ValueList values={dataset.formats} /></div>
          </div>
        </section>

        {customMetadataEntries.length > 0 && (
          <section className="metadata-section">
            <div className="metadata-section-heading">
              <h3>{translate("Metadata mở rộng")}</h3>
            </div>
            <div className="metadata-custom-grid">
              {customMetadataEntries.map(([key, value]) => (
                <div key={key}><small>{key}</small><code>{formatMetadataValue(value)}</code></div>
              ))}
            </div>
          </section>
        )}

        <PiiScanPanel dataset={dataset} />

        <div className="danger-zone metadata-danger-zone">
          <div>
            <h3>{translate("Chuyển vào Trash")}</h3>
            <p className="empty-hint">{translate("Ẩn dataset khỏi tìm kiếm, còn khôi phục được trong 7 ngày. Sau đó có thể xoá vĩnh viễn từ trang Trash.")}</p>
          </div>
          <button type="button" className="btn danger" onClick={() => setTrashing(true)}>{translate("Chuyển vào Trash")}</button>
        </div>

        <div className="danger-zone metadata-danger-zone">
          <div>
            <h3>{translate("Xoá dataset ngay")}</h3>
            <p className="empty-hint">{translate("Xoá vĩnh viễn ngay lập tức, bỏ qua Trash: bộ nhãn và alias ảnh của dataset này khỏi registry. Không thể hoàn tác.")}</p>
          </div>
          <button type="button" className="btn danger" onClick={() => setDeleting(true)}>{translate("Xoá dataset")}</button>
        </div>
      </div>

      {trashing && (
        <TrashDatasetDialog
          dataset={dataset}
          onCancel={() => setTrashing(false)}
          onTrashed={() => history.push("/datasets")}
        />
      )}
      {deleting && (
        <DeleteDatasetDialog
          dataset={dataset}
          onCancel={() => setDeleting(false)}
          onDeleted={() => history.push("/datasets")}
        />
      )}
    </div>
  );
}
