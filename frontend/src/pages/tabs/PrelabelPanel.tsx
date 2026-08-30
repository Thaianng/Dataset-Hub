import { useEffect, useState } from "react";
import {
  ApiError,
  cancelPrelabelRun,
  getPrelabelRun,
  listPrelabelRuns,
  startPrelabelRun,
} from "../../api/client";
import type { PrelabelRunResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import { Icon } from "../../components/hf/icons";

const STATUS_LABEL: Record<PrelabelRunResponse["status"], string> = {
  pending: "Đang chờ xử lý",
  running: "Đang nhận diện nhãn",
  merging: "Đang hợp nhất nhãn",
  done: "Hoàn tất",
  failed: "Thất bại",
  cancelled: "Đã dừng",
};

function errorText(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function isActive(run: PrelabelRunResponse | null): boolean {
  return run !== null && ["pending", "running", "merging"].includes(run.status);
}

export default function PrelabelPanel({ datasetId }: { datasetId: string }) {
  const currentUser = useCurrentUser();
  const [run, setRun] = useState<PrelabelRunResponse | null>(null);
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = isActive(run);
  const progress = run && run.n_total > 0
    ? Math.round(((run.n_done + run.n_failed) / run.n_total) * 100)
    : 0;

  useEffect(() => {
    let cancelled = false;
    listPrelabelRuns(datasetId)
      .then((runs) => {
        if (cancelled) return;
        const activeRun = runs.find((item) => isActive(item));
        setRun(activeRun ?? runs[0] ?? null);
      })
      .catch((caught) => {
        if (!cancelled) setError(errorText(caught));
      });
    return () => {
      cancelled = true;
    };
  }, [datasetId]);

  useEffect(() => {
    if (!run || !isActive(run)) return;
    const timer = window.setInterval(() => {
      getPrelabelRun(run.run_id)
        .then((next) => {
          setRun(next);
          setError(null);
        })
        .catch((caught) => setError(errorText(caught)));
    }, 3000);
    return () => window.clearInterval(timer);
  }, [run]);

  function start(): void {
    if (!currentUser) return;
    setStarting(true);
    setError(null);
    startPrelabelRun(datasetId, currentUser.display_name)
      .then(setRun)
      .catch((caught) => setError(errorText(caught)))
      .finally(() => setStarting(false));
  }

  function cancel(): void {
    if (!run || !active) return;
    setCancelling(true);
    setError(null);
    cancelPrelabelRun(run.run_id)
      .then(setRun)
      .catch((caught) => setError(errorText(caught)))
      .finally(() => setCancelling(false));
  }

  return (
    <div className="labeling-prelabel">
      <div className="labeling-prelabel-heading">
        <div>
          <span>Gợi ý nhãn tự động</span>
          <h2>Prelabel</h2>
          <p className="hint">
            Prelabel tạo một annotation revision ở trạng thái Live. Nó không tự tạo phiên bản
            dataset; chỉ nút “Đóng băng phiên bản” mới tạo snapshot dùng cho training.
          </p>
        </div>
        <button
          type="button"
          className={`btn primary annotation-prelabel-start${active ? " active" : ""}`}
          onClick={start}
          disabled={starting || active || !currentUser}
        >
          <Icon name="spark" />
          {starting ? "Đang khởi tạo…" : active ? "Prelabel đang chạy" : "Chạy Prelabel"}
        </button>
      </div>

      {error && <div className="annotation-prelabel-error" role="alert"><Icon name="spark" /><div><strong>Không thể cập nhật Prelabel</strong><span>{error}</span></div></div>}

      {run && (
        <div className="annotation-prelabel-status">
          {active && (
            <div className="annotation-prelabel-card running">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon"><Icon name="spark" /></span>
                <div className="annotation-prelabel-copy">
                  <span>Prelabel pipeline</span>
                  <strong>{STATUS_LABEL[run.status]}</strong>
                  <small>Run {run.run_id.slice(0, 8)} · bắt đầu {new Date(run.created_at).toLocaleString("vi-VN")}</small>
                </div>
                <div className="annotation-prelabel-header-actions">
                  <span className="annotation-prelabel-state"><i />Đang chạy</span>
                  {run.status !== "merging" && (
                    <button type="button" className="annotation-prelabel-stop" onClick={cancel} disabled={cancelling}>
                      {cancelling ? "Đang dừng…" : "Dừng tiến trình"}
                    </button>
                  )}
                </div>
              </div>
              <div className="annotation-prelabel-metrics">
                <div><span>Tổng số ảnh</span><strong>{run.n_total.toLocaleString()}</strong></div>
                <div><span>Đã xử lý</span><strong>{run.n_done.toLocaleString()}</strong></div>
                <div className={run.n_failed > 0 ? "has-error" : ""}><span>Ảnh lỗi</span><strong>{run.n_failed.toLocaleString()}</strong></div>
                <div><span>Tiến độ</span><strong>{progress}%</strong></div>
              </div>
              <div className="annotation-prelabel-progress-block">
                <div><span>{run.status === "merging" ? "Đang hợp nhất kết quả thành annotation revision" : "Đang gửi ảnh qua model nhận diện"}</span><strong>{run.n_done + run.n_failed}/{run.n_total}</strong></div>
                <div className="annotation-prelabel-progress"><i style={{ width: `${Math.max(progress, 3)}%` }} /></div>
                <small>Bạn có thể chuyển tab; tiến trình vẫn tiếp tục chạy trên server.</small>
              </div>
            </div>
          )}
          {run.status === "done" && (
            <div className="annotation-prelabel-card done">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon"><Icon name="check" /></span>
                <div className="annotation-prelabel-copy">
                  <span>Prelabel pipeline</span>
                  <strong>Annotation revision đã sẵn sàng</strong>
                  <small>Hoàn thành lúc {new Date(run.updated_at).toLocaleString("vi-VN")}</small>
                </div>
                <span className="annotation-prelabel-state"><Icon name="check" />Hoàn tất</span>
              </div>
              <div className="annotation-prelabel-complete-body">
                <div><span>Annotation set</span><strong>{run.annotation_set_id?.slice(0, 8) ?? "—"}</strong><small>{run.n_done.toLocaleString()} ảnh thành công{run.n_failed > 0 && ` · ${run.n_failed} ảnh lỗi`}</small></div>
              </div>
              {run.error_msg && <div className="annotation-prelabel-warning">{run.error_msg}</div>}
            </div>
          )}
          {run.status === "failed" && (
            <div className="annotation-prelabel-card failed">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon">!</span>
                <div className="annotation-prelabel-copy"><span>Prelabel pipeline</span><strong>Không thể hoàn tất Prelabel</strong><small>Run {run.run_id.slice(0, 8)} · {new Date(run.updated_at).toLocaleString("vi-VN")}</small></div>
                <span className="annotation-prelabel-state">Thất bại</span>
              </div>
              <div className="annotation-prelabel-failure"><strong>Nguyên nhân</strong><p>{run.error_msg || "Server không trả về nguyên nhân cụ thể."}</p><button type="button" className="btn" onClick={start} disabled={starting || !currentUser}>{starting ? "Đang thử lại…" : "Chạy lại Prelabel"}</button></div>
            </div>
          )}
          {run.status === "cancelled" && (
            <div className="annotation-prelabel-card cancelled">
              <div className="annotation-prelabel-card-header">
                <span className="annotation-prelabel-icon">■</span>
                <div className="annotation-prelabel-copy"><span>Prelabel pipeline</span><strong>Tiến trình đã dừng</strong><small>Run {run.run_id.slice(0, 8)} · dừng lúc {new Date(run.updated_at).toLocaleString("vi-VN")}</small></div>
                <span className="annotation-prelabel-state">Đã dừng</span>
              </div>
              <div className="annotation-prelabel-failure"><strong>Kết quả</strong><p>{run.n_done.toLocaleString()} ảnh đã hoàn tất trước khi dừng. Không tạo annotation revision hoàn chỉnh.</p><button type="button" className="btn" onClick={start} disabled={starting || !currentUser}>{starting ? "Đang khởi tạo…" : "Chạy Prelabel mới"}</button></div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
