import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import "../components/hf/hf-list.css";
import { ApiError, restoreDataset, searchDatasets } from "../api/client";
import type { DatasetResponse } from "../api/types";
import PurgeDatasetDialog from "./tabs/PurgeDatasetDialog";

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("vi-VN", { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );
}

export default function TrashPage() {
  const [datasets, setDatasets] = useState<DatasetResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const [purging, setPurging] = useState<DatasetResponse | null>(null);

  function reload(): void {
    setLoading(true);
    setError(null);
    searchDatasets({ include_trashed: true, limit: 200, offset: 0 })
      .then((response) => setDatasets(response.items))
      .catch((err: unknown) => setError(errorMessage(err)))
      .finally(() => setLoading(false));
  }

  useEffect(reload, []);

  async function handleRestore(datasetId: string): Promise<void> {
    setRestoringId(datasetId);
    setError(null);
    try {
      await restoreDataset(datasetId);
      reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRestoringId(null);
    }
  }

  return (
    <div className="hf-scope admin-users-page">
      <header className="topbar wizard-topbar">
        <Link className="brand" to="/datasets">
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <span className="topbar-divider" />
        <span className="topbar-context">Trash</span>
        <div className="spacer" />
        <Link className="toplink wizard-exit" to="/datasets">
          <span aria-hidden="true">←</span> Về danh sách
        </Link>
      </header>

      <main className="admin-users-shell">
        <header className="admin-users-hero">
          <div>
            <span className="wizard-eyebrow">Recycle bin</span>
            <h1>Trash</h1>
            <p>
              Dataset đã chuyển vào Trash ẩn khỏi tìm kiếm bình thường. Khôi phục bất cứ lúc nào
              trong 7 ngày, hoặc xoá vĩnh viễn sau khi hết hạn.
            </p>
          </div>
        </header>

        {error && <div className="user-form-error user-directory-error" role="alert">{error}</div>}

        {loading ? (
          <div className="user-directory-loading">Đang tải…</div>
        ) : datasets.length === 0 ? (
          <div className="user-directory-empty">Trash đang trống.</div>
        ) : (
          <div className="user-directory-list">
            {datasets.map((dataset) => {
              const overdue = dataset.delete_at !== null && new Date(dataset.delete_at) <= new Date();
              return (
                <article className="user-directory-row" key={dataset.dataset_id}>
                  <div className="trash-row-main">
                    <div className="user-directory-identity">
                      <div>
                        <strong>{dataset.pretty_name}</strong>
                        {overdue ? (
                          <span className="user-admin-badge">Quá hạn — có thể xoá vĩnh viễn</span>
                        ) : (
                          <span className="user-disabled-badge">Đang ở Trash</span>
                        )}
                      </div>
                      <code>{dataset.slug}</code>
                      <small>
                        {overdue
                          ? "Đủ điều kiện xoá vĩnh viễn"
                          : `Xoá vĩnh viễn sau ${formatDate(dataset.delete_at ?? dataset.updated_at)}`}
                      </small>
                    </div>

                    <div className="user-row-actions">
                      <button
                        type="button"
                        className="user-text-button primary"
                        onClick={() => void handleRestore(dataset.dataset_id)}
                        disabled={restoringId === dataset.dataset_id}
                      >
                        {restoringId === dataset.dataset_id ? "Đang khôi phục…" : "Khôi phục"}
                      </button>
                      <button
                        type="button"
                        className="user-text-button danger"
                        onClick={() => setPurging(dataset)}
                      >
                        Xoá vĩnh viễn
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </main>

      {purging && (
        <PurgeDatasetDialog
          dataset={purging}
          onCancel={() => setPurging(null)}
          onPurged={() => {
            setPurging(null);
            reload();
          }}
        />
      )}
    </div>
  );
}
