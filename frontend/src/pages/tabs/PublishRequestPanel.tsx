import { useEffect, useState } from "react";
import {
  ApiError,
  createPublishRequest,
  listPublishRequests,
  reviewPublishRequest,
} from "../../api/client";
import type { DatasetResponse, PublishRequestResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";

const STATUS_LABEL: Record<PublishRequestResponse["status"], string> = {
  pending: "Đang chờ duyệt",
  approved: "Đã duyệt",
  rejected: "Đã từ chối",
};

/**
 * GOV-10, phạm vi tối thiểu — chặn PATCH status="published" trực tiếp ở
 * backend (update_dataset()), owner/editor phải gửi yêu cầu qua đây rồi admin
 * duyệt. Chỉ chặn draft -> published, không chặn các chuyển trạng thái khác.
 */
export default function PublishRequestPanel({
  dataset,
  onPublished,
}: {
  dataset: DatasetResponse;
  onPublished: (next: DatasetResponse) => void;
}) {
  const user = useCurrentUser();
  const [requests, setRequests] = useState<PublishRequestResponse[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");

  async function load(): Promise<void> {
    try {
      setRequests(await listPublishRequests(dataset.dataset_id));
      setError(null);
    } catch (requestError) {
      setError(
        requestError instanceof ApiError
          ? `${requestError.status}: ${requestError.message}`
          : String(requestError),
      );
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataset.dataset_id]);

  if (dataset.status === "published") return null;

  const pending = requests?.find((r) => r.status === "pending") ?? null;

  async function handleRequest() {
    setBusy(true);
    setError(null);
    try {
      await createPublishRequest(dataset.dataset_id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleReview(approve: boolean) {
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      await reviewPublishRequest(dataset.dataset_id, pending.request_id, approve, note);
      setNote("");
      await load();
      if (approve) onPublished({ ...dataset, status: "published" });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel info-panel">
      <div className="tab-section-heading">
        <span>GOV-10</span>
        <h2>Yêu cầu publish</h2>
      </div>
      <p className="empty-hint">
        Dataset ở trạng thái <strong>{dataset.status}</strong>. Chuyển sang{" "}
        <strong>published</strong> không thể làm trực tiếp qua Sửa thông tin — phải gửi yêu cầu
        và chờ admin duyệt.
      </p>

      {error && <div className="note error">{error}</div>}

      {requests === null && error === null && (
        <p className="empty-hint">Đang tải yêu cầu publish…</p>
      )}

      {requests !== null && !pending && (
        <button type="button" className="btn primary" onClick={handleRequest} disabled={busy}>
          {busy ? "Đang gửi…" : "Gửi yêu cầu publish"}
        </button>
      )}

      {pending && (
        <div className="form-grid">
          <p className="span-2">
            Yêu cầu đang chờ duyệt, gửi bởi <strong>{pending.requested_by}</strong> lúc{" "}
            {new Date(pending.requested_at).toLocaleString()}.
          </p>
          {user?.is_admin && (
            <>
              <label className="span-2">
                <span>Ghi chú (tuỳ chọn)</span>
                <input value={note} onChange={(event) => setNote(event.target.value)} disabled={busy} />
              </label>
              <div className="wizard-actions span-2">
                <button
                  type="button"
                  className="btn primary"
                  onClick={() => handleReview(true)}
                  disabled={busy}
                >
                  Duyệt
                </button>
                <button
                  type="button"
                  className="btn danger"
                  onClick={() => handleReview(false)}
                  disabled={busy}
                >
                  Từ chối
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {requests && requests.length > 0 && (
        <table className="data-table">
          <thead>
            <tr>
              <td>Lúc gửi</td>
              <td>Gửi bởi</td>
              <td>Trạng thái</td>
              <td>Duyệt bởi</td>
              <td>Ghi chú</td>
            </tr>
          </thead>
          <tbody>
            {requests.map((r) => (
              <tr key={r.request_id}>
                <td>{new Date(r.requested_at).toLocaleString()}</td>
                <td>{r.requested_by}</td>
                <td>{STATUS_LABEL[r.status]}</td>
                <td>{r.reviewed_by ?? "—"}</td>
                <td>{r.note || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
