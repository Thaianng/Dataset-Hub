import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { DatasetResponse } from "../../api/types";
import EditDatasetPanel from "./EditDatasetPanel";
import DeleteDatasetDialog from "./DeleteDatasetDialog";

function List({ values }: { values: string[] }) {
  return <>{values.length > 0 ? values.join(", ") : "—"}</>;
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

  return (
    <div className="panel info-panel">
      <div className="tab-section-heading">
        <span>Metadata</span>
        <h2>Thông tin dataset</h2>
        <button type="button" className="btn" onClick={() => setEditing(true)}>
          Sửa thông tin
        </button>
      </div>
      <p className="info-description">
        {dataset.description || "Chưa có mô tả."}
      </p>
      <table className="data-table">
        <tbody>
          <tr>
            <td>dataset_id</td>
            <td className="mono">{dataset.dataset_id}</td>
          </tr>
          <tr>
            <td>slug</td>
            <td className="mono">{dataset.slug}</td>
          </tr>
          <tr>
            <td>owner</td>
            <td>{dataset.owner}</td>
          </tr>
          <tr>
            <td>status / visibility / gated</td>
            <td>
              {dataset.status} · {dataset.visibility} · {dataset.gated}
            </td>
          </tr>
          <tr>
            <td>license</td>
            <td>{dataset.license ?? "—"}</td>
          </tr>
          <tr>
            <td>task_categories</td>
            <td>
              <List values={dataset.task_categories} />
            </td>
          </tr>
          <tr>
            <td>languages</td>
            <td>
              <List values={dataset.languages} />
            </td>
          </tr>
          <tr>
            <td>tags</td>
            <td>
              <List values={dataset.tags} />
            </td>
          </tr>
          <tr>
            <td>annotations_creators</td>
            <td>
              <List values={dataset.annotations_creators} />
            </td>
          </tr>
        </tbody>
      </table>

      <h3>Suy ra từ dữ liệu</h3>
      <table className="data-table">
        <tbody>
          <tr>
            <td>readiness</td>
            <td>{dataset.readiness}</td>
          </tr>
          <tr>
            <td>modalities</td>
            <td>
              <List values={dataset.modalities} />
            </td>
          </tr>
          <tr>
            <td>định dạng nhãn đang dùng</td>
            <td>
              <List values={dataset.formats} />
            </td>
          </tr>
          <tr>
            <td>size_bucket</td>
            <td>
              {dataset.size_bucket} ({dataset.n_assets.toLocaleString()} ảnh)
            </td>
          </tr>
        </tbody>
      </table>
      <p className="info-note">
        Bảng dưới không lưu trong <code>datasets</code> — nó là view tính lại mỗi lần đọc,
        nên không thể lệch với dữ liệu thật.
      </p>

      <div className="danger-zone">
        <div>
          <h3>Xoá dataset</h3>
          <p className="empty-hint">
            Xoá vĩnh viễn bộ nhãn và alias ảnh của dataset này khỏi registry. Không thể hoàn tác.
          </p>
        </div>
        <button type="button" className="btn danger" onClick={() => setDeleting(true)}>
          Xoá dataset
        </button>
      </div>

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
