import { useEffect, useState } from "react";
import { ApiError, listUploadSessions } from "../../api/client";
import type { UploadSessionResponse } from "../../api/types";
import { Icon } from "../../components/hf/icons";

function percent(value: number, total: number): number {
  if (total <= 0) return 0;
  return Math.min(100, Math.round((value / total) * 100));
}

function sourceName(path: string): string {
  const parts = path.replaceAll("\\", "/").split("/").filter(Boolean);
  return parts.slice(-2).join("/") || path;
}

function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024 ** 3).toFixed(2)} GB`;
}

const STATUS: Record<UploadSessionResponse["status"], string> = {
  scanning: "Đang kiểm kê",
  uploading: "Đang tải lên",
  completed: "Đã hoàn tất",
  failed: "Có lỗi",
};

export default function UploadSessions({ datasetId }: { datasetId: string }): JSX.Element | null {
  const [sessions, setSessions] = useState<UploadSessionResponse[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let timer: number | null = null;
    const load = async (): Promise<void> => {
      try {
        const rows = await listUploadSessions(datasetId);
        if (!active) return;
        setSessions(rows);
        setError(null);
        if (rows.some((row) => row.status === "scanning" || row.status === "uploading")) {
          timer = window.setTimeout(() => void load(), 3000);
        }
      } catch (caught) {
        if (!active) return;
        setError(caught instanceof ApiError ? `${caught.status}: ${caught.message}` : String(caught));
      }
    };
    void load();
    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [datasetId]);

  if (sessions.length === 0 && error === null) return null;
  return (
    <section className="upload-sessions" aria-labelledby="upload-sessions-title">
      <header>
        <span className="upload-sessions-icon" aria-hidden="true"><Icon name="download" /></span>
        <div>
          <strong id="upload-sessions-title">Tải từ máy cá nhân</strong>
          <small>CLI có thể đóng rồi chạy tiếp; tiến độ được giữ theo từng bộ dữ liệu.</small>
        </div>
      </header>
      {error !== null && <div className="note error" role="alert">Không tải được tiến độ CLI: {error}</div>}
      {sessions.map((session) => {
        const uploaded = percent(session.uploaded_bytes, session.total_bytes);
        const processed = percent(session.committed_files + session.failed_files, session.discovered_files);
        return (
          <article className={`upload-session ${session.status}`} key={session.session_id} data-testid={`upload-session-${session.session_id}`}>
            <div className="upload-session-heading">
              <div>
                <strong>{sourceName(session.source_root)}</strong>
                <small>{session.source_system} · cập nhật {new Date(session.updated_at).toLocaleString("vi-VN")}</small>
              </div>
              <span className={`source-badge ${session.status}`}>{STATUS[session.status]}</span>
            </div>
            <div className="upload-session-progress">
              <div><span>Đã truyền</span><b>{bytes(session.uploaded_bytes)} / {bytes(session.total_bytes)}</b></div>
              <div className="upload-progress-track" role="progressbar" aria-label="File đã truyền lên S3" aria-valuemin={0} aria-valuemax={100} aria-valuenow={uploaded}><i style={{ width: `${uploaded}%` }} /></div>
              <div><span>Đã xử lý</span><b>{session.committed_files.toLocaleString("vi-VN")} / {session.discovered_files.toLocaleString("vi-VN")} file</b></div>
              <div className="upload-progress-track processed" role="progressbar" aria-label="File đã xử lý vào Dataset Hub" aria-valuemin={0} aria-valuemax={100} aria-valuenow={processed}><i style={{ width: `${processed}%` }} /></div>
            </div>
            {session.failed_files > 0 && <p className="upload-session-failures"><Icon name="spark" /> {session.failed_files.toLocaleString("vi-VN")} file lỗi</p>}
            {session.error !== null && <p className="upload-session-error" title={session.error}>{session.error}</p>}
          </article>
        );
      })}
    </section>
  );
}
