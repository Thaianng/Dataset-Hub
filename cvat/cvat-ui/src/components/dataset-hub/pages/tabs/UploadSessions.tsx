import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import { useQuery } from "@tanstack/react-query";
import { useCurrentUser } from "../../api/useCurrentUser";
import { listUploadSessions } from "../../api/client";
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
  scanning: translate("Đang kiểm kê"),
  uploading: translate("Đang tải lên"),
  completed: translate("Đã hoàn tất"),
  failed: translate("Có lỗi"),
};

export default function UploadSessions({ datasetId }: { datasetId: string }): JSX.Element | null {
  const user = useCurrentUser();
  const sessionsQuery = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "upload-sessions"],
    queryFn: ({ signal }) => listUploadSessions(datasetId, signal),
    refetchInterval: (query) => (query.state.data?.some((row) => row.status === "scanning" ||
       row.status === "uploading") ? 3000 : 30_000),
  });
  const sessions = sessionsQuery.data ?? [];
  const error = sessionsQuery.error?.message ?? null;

  if (sessions.length === 0 && error === null) return null;
  return (
    <section className="upload-sessions" aria-labelledby="upload-sessions-title">
      <header>
        <span className="upload-sessions-icon" aria-hidden="true"><Icon name="download" /></span>
        <div>
          <strong id="upload-sessions-title">{translate("Tải từ máy cá nhân")}</strong>
          <small>{translate("CLI có thể đóng rồi chạy tiếp; tiến độ được giữ theo từng bộ dữ liệu.")}</small>
        </div>
      </header>
      {error !== null && <div className="note error" role="alert">{`${translate("Không tải được tiến độ CLI:")} `}{error}</div>}
      {sessions.map((session) => {
        const uploaded = percent(session.uploaded_bytes, session.total_bytes);
        const processed = percent(session.committed_files + session.failed_files, session.discovered_files);
        return (
          <article className={`upload-session ${session.status}`} key={session.session_id} data-testid={
            `upload-session-${session.session_id}`}>
            <div className="upload-session-heading">
              <div>
                <strong>{sourceName(session.source_root)}</strong>
                <small>{session.source_system}{` ${translate("· cập nhật")} `}{new Date(session.updated_at).toLocaleString(intlLocale)}</small>
              </div>
              <span className={`source-badge ${session.status}`}>{STATUS[session.status]}</span>
            </div>
            <div className="upload-session-progress">
              <div><span>{translate("Đã truyền")}</span><b>{bytes(session.uploaded_bytes)} / {bytes(session.total_bytes)}</b></div>
              <div className="upload-progress-track" role="progressbar" aria-label={translate("File đã truyền lên S3")}
                aria-valuemin={0} aria-valuemax={100} aria-valuenow={uploaded}><i style={{ width: `${uploaded}%` }}
                /></div>
              <div><span>{translate("Đã xử lý")}</span><b>{session.committed_files.toLocaleString(intlLocale)} / {
                session.discovered_files.toLocaleString(intlLocale)}{` ${translate("file")}`}</b></div>
              <div className="upload-progress-track processed" role="progressbar" aria-label=
                {translate("File đã xử lý vào Dataset Hub")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={processed}><i
                  style={{ width: `${processed}%` }} /></div>
            </div>
            {session.failed_files > 0 && <p className="upload-session-failures"><Icon name="spark" /> {
              session.failed_files.toLocaleString(intlLocale)}{` ${translate("file lỗi")}`}</p>}
            {session.error !== null && <p className="upload-session-error" title={session.error}>{session.error}</p>}
          </article>
        );
      })}
    </section>
  );
}
