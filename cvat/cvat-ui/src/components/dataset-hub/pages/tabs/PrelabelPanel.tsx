import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import {
  CaretRightOutlined, PauseOutlined, RocketOutlined, WarningOutlined,
} from "@ant-design/icons";
import { Button, Input, Modal } from "antd";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ApiError,
  cancelPrelabelRun,
  listPrelabelRuns,
  pausePrelabelRun,
  releasePrelabelRun,
  resumePrelabelRun,
} from "../../api/client";
import type { DatasetResponse, PrelabelRunResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import { Icon } from "../../components/hf/icons";
import PrelabelEndpointDialog from "./PrelabelEndpointDialog";
import PrelabelFailuresDialog from "./PrelabelFailuresDialog";

const STATUS_LABEL: Record<PrelabelRunResponse["status"], string> = {
  pending: translate("Đang chờ xử lý"),
  running: translate("Đang nhận diện nhãn"),
  paused: translate("Đã tạm dừng"),
  merging: translate("Đang hợp nhất nhãn"),
  done: translate("Hoàn tất"),
  failed: translate("Thất bại"),
  cancelled: translate("Đã hủy"),
};

type RunAction = "pause" | "resume" | "cancel" | "release" | null;

function errorText(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function isOpen(run: PrelabelRunResponse | null): boolean {
  return run !== null && ["pending", "running", "paused", "merging"].includes(run.status);
}

function isPolling(run: PrelabelRunResponse): boolean {
  return ["pending", "running", "merging"].includes(run.status);
}

function suggestedVersion(): string {
  const now = new Date();
  const date = now.toISOString().slice(0, 10).replaceAll("-", "");
  const time = now.toTimeString().slice(0, 5).replace(":", "");
  return `prelabel-${date}-${time}`;
}

export default function PrelabelPanel({ dataset }: { dataset: DatasetResponse }): React.JSX.Element {
  const currentUser = useCurrentUser();
  const client = useQueryClient();
  const datasetId = dataset.dataset_id;
  const scope = ["dataset", currentUser?.user_id, datasetId];
  const runsQuery = useQuery({
    queryKey: [...scope, "prelabel-runs"],
    queryFn: ({ signal }) => listPrelabelRuns(datasetId, signal),
    refetchInterval: (query) => (query.state.data?.some(isPolling) ? 3000 : 30_000),
  });
  const run = runsQuery.data?.find(isOpen) ?? runsQuery.data?.[0] ?? null;
  useEffect(() => {
    if (run?.dataset_version) {
      void client.invalidateQueries({ queryKey: ["dataset", currentUser?.user_id, datasetId] });
    }
  }, [run?.dataset_version, client, currentUser?.user_id, datasetId]);
  const [action, setAction] = useState<RunAction>(null);
  const [actionError, setError] = useState<string | null>(null);
  const [releaseOpen, setReleaseOpen] = useState(false);
  const [endpointOpen, setEndpointOpen] = useState(false);
  const [retryRun, setRetryRun] = useState<PrelabelRunResponse | null>(null);
  const [failureRunId, setFailureRunId] = useState<string | null>(null);
  const [version, setVersion] = useState(suggestedVersion);
  const error = actionError ?? runsQuery.error?.message;
  const open = isOpen(run);
  const recoverPublication = run?.status === "failed" && run.endpoint_config !== null && !run.dataset_version &&
    run.n_done > 0 && run.n_done + run.n_failed === run.n_total;
  const progress = run && run.n_total > 0 ?
    Math.round(((run.n_done + run.n_failed) / run.n_total) * 100) :
    0;

  async function updateRun(next: PrelabelRunResponse): Promise<void> {
    await client.cancelQueries({ queryKey: [...scope, "prelabel-runs"] });
    client.setQueryData<PrelabelRunResponse[]>([...scope, "prelabel-runs"], (previous) => [next, ...(previous ??
       []).filter((entry) => entry.run_id !== next.run_id)]);
    await client.invalidateQueries({ queryKey: scope });
  }

  async function runAction(
    name: Exclude<RunAction, "release" | null>,
    operation: () => Promise<PrelabelRunResponse>,
  ): Promise<void> {
    setAction(name);
    setError(null);
    try {
      await updateRun(await operation());
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setAction(null);
    }
  }

  function start(): void {
    setRetryRun(null);
    setEndpointOpen(true);
  }

  function retry(source: PrelabelRunResponse): void {
    setFailureRunId(null);
    setRetryRun(source);
    setEndpointOpen(true);
  }

  function pause(): void {
    if (!run || !["pending", "running"].includes(run.status)) return;
    void runAction("pause", () => pausePrelabelRun(run.run_id));
  }

  function resume(): void {
    if (!run || (run.status !== "paused" && !recoverPublication)) return;
    void runAction("resume", () => resumePrelabelRun(run.run_id));
  }

  function cancel(): void {
    if (!run || !["pending", "running", "paused"].includes(run.status)) return;
    void runAction("cancel", () => cancelPrelabelRun(run.run_id));
  }

  async function release(): Promise<void> {
    if (!run || run.status !== "done" || !currentUser || version.trim().length === 0) return;
    setAction("release");
    setError(null);
    try {
      const frozen = await releasePrelabelRun(run.run_id, version.trim(), currentUser.display_name);
      await updateRun({ ...run, dataset_version: frozen.dataset_version, updated_at: new Date().toISOString() });
      await client.invalidateQueries({ queryKey: [...scope, "versions"] });
      await client.invalidateQueries({ queryKey: [...scope, "working-state"] });
      setReleaseOpen(false);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setAction(null);
    }
  }

  return <div className="labeling-prelabel">
    <div className="labeling-prelabel-heading">
      <div><h2>{translate("Prelabel")}</h2></div>
      <div className="hub-prelabel-actions">
        {run && <Link className="btn" data-testid="prelabel-view-results"
          to={`/datasets/${datasetId}?tab=viewer&prelabel=${run.run_id}`}>{translate("Xem ảnh đã Prelabel (")}{run.n_done})</Link>}
        {run && <Button icon={<WarningOutlined />} data-testid="prelabel-failures-open"
          onClick={() => setFailureRunId(run.run_id)}>{translate("Ảnh lỗi")}{run.n_failed > 0 ? ` (${run.n_failed})` : ""}</Button>}
        <button type="button" className={`btn annotation-prelabel-start${open ? " active" : ""}`} onClick={start}
          disabled={action !== null || runsQuery.isPending || runsQuery.isError || open || !currentUser?.is_admin}
          title={currentUser?.is_admin ? undefined : translate("Chỉ quản trị viên được cấu hình endpoint Prelabel")} data-testid=
            "prelabel-start">
          <Icon name="spark" />{run?.status === "paused" ?
            translate("Prelabel đã tạm dừng") : open ? translate("Prelabel đang chạy") : translate("Chạy Prelabel")}
        </button>
      </div>
    </div>
    {endpointOpen && <PrelabelEndpointDialog dataset={dataset} initial={(retryRun ?? run)?.endpoint_config ?? null}
      retryRunId={retryRun?.run_id ?? null}
      onClose={() => setEndpointOpen(false)} onStarted={updateRun} />}
    {failureRunId !== null && <PrelabelFailuresDialog datasetId={datasetId} runs={runsQuery.data ?? []}
      initialRunId={failureRunId} onClose={() => setFailureRunId(null)} onRetry={retry} />}
    {error && <div className="annotation-prelabel-error" role="alert"><Icon name=
      "spark" /><div><strong>{translate("Không thể cập nhật Prelabel")}</strong><span>{error}</span></div></div>}
    {run && <div className="annotation-prelabel-status">
      {open && <div className={`annotation-prelabel-card running${run.status === "paused" ? " paused" : ""}`}>
        <div className="annotation-prelabel-card-header">
          <span className="annotation-prelabel-icon"><Icon name="spark" /></span>
          <div className="annotation-prelabel-copy"><span>{translate("Prelabel")}</span><strong>{STATUS_LABEL[run.status]}
          </strong><small>{`${translate("Run")} `}{run.run_id.slice(0, 8)}{` ${translate("· bắt đầu")} `}{
            new Date(run.created_at).toLocaleString(intlLocale)}</small></div>
          <div className="annotation-prelabel-header-actions">
            <span className="annotation-prelabel-state"><i />{run.status === "paused" ? translate("Tạm dừng") : translate("Đang chạy")}</span>
            {["pending", "running"].includes(run.status) && <button type="button" className=
              "annotation-prelabel-control" onClick={pause} disabled={action !== null} data-testid=
              "prelabel-pause"><PauseOutlined />{action === "pause" ? translate("Đang dừng…") : translate("Tạm dừng")}</button>}
            {run.status === "paused" && <button type="button" className="annotation-prelabel-control primary"
              onClick={resume} disabled={action !== null} data-testid="prelabel-resume"><CaretRightOutlined />{
                action === "resume" ? translate("Đang tiếp tục…") : translate("Tiếp tục")}</button>}
            {run.status !== "merging" && <button type="button" className="annotation-prelabel-stop" onClick={cancel}
              disabled={action !== null} data-testid="prelabel-cancel">{action === "cancel" ? translate("Đang hủy…") : translate("Hủy")}
            </button>}
          </div>
        </div>
        <div className="annotation-prelabel-metrics">
          <div><span>{translate("Tổng số ảnh")}</span><strong>{run.n_total.toLocaleString(intlLocale)}
          </strong></div><div><span>{translate("Đã xử lý")}</span><strong>{run.n_done.toLocaleString(intlLocale)}</strong></div><div
            className={run.n_failed > 0 ? "has-error" : ""}><span>{translate("Ảnh lỗi")}</span><strong>{
              run.n_failed.toLocaleString(intlLocale)}</strong></div><div><span>{translate("Tiến độ")}</span><strong>{progress}%</strong></div>
        </div>
        <div className="annotation-prelabel-progress-block"><div><span>{run.status === "paused" ?
          translate("Không nhận ảnh mới; request đang chạy có thể hoàn tất") : run.status === "merging" ?
            translate("Đang hợp nhất kết quả thành annotation revision") : translate("Đang gửi ảnh qua model nhận diện")}</span><strong>{
          run.n_done + run.n_failed}/{run.n_total}</strong></div><div className="annotation-prelabel-progress"><i
          style={{ width: `${Math.max(progress, 3)}%` }}
        /></div><small>{translate("Bạn có thể chuyển tab; tiến trình chạy và lưu trạng thái trên server.")}</small></div>
      </div>}
      {run.status === "done" && <div className="annotation-prelabel-card done">
        <div className="annotation-prelabel-card-header"><span className="annotation-prelabel-icon"><Icon name=
          "check" /></span><div className="annotation-prelabel-copy"><span>{translate("Prelabel")}</span><strong>{
          run.dataset_version ? translate("Đã tạo phiên bản Prelabel") : translate("Nhãn đã sẵn sàng để phát hành")}
        </strong><small>{`${translate("Hoàn thành lúc")} `}{new Date(run.updated_at).toLocaleString(intlLocale)}</small></div><span
          className="annotation-prelabel-state"><Icon name="check" />{translate("Hoàn tất")}</span></div>
        <div className="annotation-prelabel-complete-body"><div><span>{translate("Bộ nhãn")}</span><strong>{
          run.annotation_set_id?.slice(0, 8) ?? "—"}</strong><small>{run.n_done.toLocaleString(intlLocale)}{` ${translate("ảnh thành công")}`}{
          run.n_failed > 0 && formatMessage("· {0} ảnh lỗi", [String(run.n_failed)])}</small></div>{run.dataset_version ? <span className=
          "annotation-prelabel-released"><Link to={`/datasets/${datasetId}?tab=versions`}>{translate("Xem phiên bản")}</Link></span> :
          <button type="button" className="annotation-prelabel-release" onClick={() => {
            setVersion(suggestedVersion()); setReleaseOpen(true);
          }} data-testid=
            "prelabel-release-open"><RocketOutlined />{translate("Phát hành Prelabel")}</button>}</div>
        {run.error_msg && <div className="annotation-prelabel-warning">{run.error_msg}</div>}
      </div>}
      {run.status === "failed" && <div className="annotation-prelabel-card failed"><div className=
        "annotation-prelabel-card-header"><span className="annotation-prelabel-icon">!</span><div className=
          "annotation-prelabel-copy"><span>{translate("Prelabel")}</span><strong>{translate("Không thể hoàn tất Prelabel")}</strong>
          <small>{`${translate("Run")} `}{run.run_id.slice(0, 8)} · {new Date(run.updated_at).toLocaleString(intlLocale)}</small></div>
        <span className="annotation-prelabel-state">{translate("Thất bại")}</span></div><div className=
        "annotation-prelabel-failure"><strong>{translate("Nguyên nhân")}</strong><p>{run.error_msg ||
             translate("Server không trả về nguyên nhân cụ thể.")}</p>{recoverPublication ?
          <button type="button" className="btn" data-testid="prelabel-recover-publication" onClick={resume}
            disabled={action !== null || !currentUser?.is_admin}>{translate("Thử lưu lại kết quả")}</button> :
          <button type="button" className="btn" onClick={() => { if (run.n_failed > 0) retry(run); else start(); }}
            disabled={action !== null || !currentUser?.is_admin}>{run.n_failed > 0 ?
              translate("Thử lại ảnh lỗi · Chỉnh tham số") : translate("Chạy Prelabel mới")}</button>}</div></div>}
      {run.status === "cancelled" && <div className="annotation-prelabel-card cancelled"><div className=
        "annotation-prelabel-card-header"><span className="annotation-prelabel-icon">■</span><div className=
          "annotation-prelabel-copy"><span>{translate("Prelabel")}</span><strong>{translate("Tiến trình đã hủy")}</strong><small>{`${translate("Run")} `}{
            run.run_id.slice(0, 8)}{` ${translate("· hủy lúc")} `}{new Date(run.updated_at).toLocaleString(intlLocale)}</small></div><span
          className="annotation-prelabel-state">{translate("Đã hủy")}</span></div><div className=
        "annotation-prelabel-failure"><strong>{translate("Kết quả")}</strong><p>{
          run.n_done.toLocaleString(intlLocale)}{` ${translate("ảnh đã hoàn tất trước khi hủy. Không phát hành phiên bản từ run này.")}`}</p>
        <button type="button" className="btn" onClick={start} disabled={action !== null || !currentUser?.is_admin}>{translate("Chạy Prelabel mới")}</button></div></div>}
    </div>}
    <Modal title={translate("Phát hành phiên bản Prelabel")} visible={releaseOpen} onCancel={() => setReleaseOpen(false)} onOk={
      () => { void release(); }} okText={action === "release" ? translate("Đang đóng băng…") : translate("Đóng băng & phát hành")}
    cancelText={translate("Hủy")} confirmLoading={action === "release"} okButtonProps={{
      disabled: version.trim().length === 0,
      "data-testid": "prelabel-release-confirm",
    }} maskClosable={action !== "release"} closable={action !== "release"}>
      <div className=
        "annotation-prelabel-release-dialog"><p>{translate("Hub sẽ đóng băng toàn bộ ảnh và ghim chính xác bộ nhãn của lần chạy này. Phiên bản không thể sửa và sẽ trở thành bản mới nhất, ở trạng thái chờ admin duyệt.")}</p><label
          htmlFor="prelabel-version">{translate("Tên phiên bản")}</label><Input id="prelabel-version" value={version} onChange={(
          event) => setVersion(event.target.value)} maxLength={128} autoFocus data-testid=
          "prelabel-version-input" />{run?.n_failed ? <small>{run.n_failed.toLocaleString(intlLocale)}{` ${translate("ảnh lỗi sẽ vẫn có trong phiên bản nhưng chưa có nhãn Prelabel.")}`}</small> : null}</div>
    </Modal>
  </div>;
}
