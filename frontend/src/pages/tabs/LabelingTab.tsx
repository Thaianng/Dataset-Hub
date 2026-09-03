import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  listLabelStudioProjects,
  listTasks,
  provisionLabelStudio,
} from "../../api/client";
import type {
  DatasetResponse,
  LabelStudioProjectSummary,
  TaskInfo,
} from "../../api/types";
import { Icon } from "../../components/hf/icons";
import PrelabelPanel from "./PrelabelPanel";

/** Labeling workspace. Dataset releases are the only synchronization boundary. */
const REFRESH_INTERVAL_MS = 30000;

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(value));
}

function errorText(caught: unknown): string {
  return caught instanceof ApiError ? `${caught.status}: ${caught.message}` : String(caught);
}

// Quyền KHÔNG kiểm ở client: các tab khác của trang này cũng để backend trả
// 403 (require_owner) thay vì đoán trước. Ẩn nút theo owner_id sẽ ẩn nhầm với
// editor được chia sẻ qua dataset_members — họ có quyền thật.
export default function LabelingTab({ dataset }: { dataset: DatasetResponse }) {
  const [projects, setProjects] = useState<LabelStudioProjectSummary[] | null>(null);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [task, setTask] = useState<string>("");
  const [labelsInput, setLabelsInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await listLabelStudioProjects(dataset.dataset_id);
      setProjects(response.projects);
      setError(null);
    } catch (caught) {
      setError(errorText(caught));
    }
  }, [dataset.dataset_id]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    listTasks()
      .then((response) => {
        setTasks(response);
        setTaskError(null);
      })
      .catch((caught) => setTaskError(errorText(caught)));
  }, []);

  // Chỉ task xuất được COCO mới đi qua cầu nối này được — Label Studio là nơi
  // gán nhãn, còn Dataset Hub chốt version dưới dạng COCO.
  const cocoTasks = useMemo(
    () => tasks.filter((item) => item.allowed_formats.includes("coco")),
    [tasks],
  );

  // Mặc định theo task_categories đã khai của bộ, nếu nó xuất được COCO.
  useEffect(() => {
    if (task || cocoTasks.length === 0) return;
    const declared = dataset.task_categories.find((value) =>
      cocoTasks.some((item) => item.task === value),
    );
    setTask(declared ?? cocoTasks[0].task);
  }, [task, cocoTasks, dataset.task_categories]);

  useEffect(() => {
    const refreshVisible = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    const timer = window.setInterval(refreshVisible, REFRESH_INTERVAL_MS);
    window.addEventListener("focus", refreshVisible);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", refreshVisible);
    };
  }, [refresh]);

  async function runProvision(
    provisionTask: string,
    labels: string[],
  ): Promise<void> {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await provisionLabelStudio(dataset.dataset_id, {
        task: provisionTask,
        ...(labels.length > 0 ? { labels } : {}),
      });
      setProjects(result.projects);
      if (result.created_project_count === 0 && result.pushed_asset_count === 0) {
        setNotice("Không có ảnh mới nào cần gán nhãn — mọi ảnh đã thuộc một phần.");
      } else {
        setNotice(
          `Đã mở thêm ${result.created_project_count} phần, đẩy ${result.pushed_asset_count} ảnh` +
            (result.pushed_preannotation_count > 0
              ? ` cùng ${result.pushed_preannotation_count} vùng nhãn có sẵn.`
              : ".") +
            (result.has_more_unassigned
              ? " Vẫn còn ảnh chưa được giao — bấm lại để mở tiếp."
              : ""),
        );
      }
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  }

  function handleInitialProvision(): void {
    const labels = labelsInput
      .split(",")
      .map((value) => value.trim())
      .filter(Boolean);
    void runProvision(task, labels);
  }

  function handlePushNewImages(): void {
    const establishedTask = projects?.[0]?.task;
    if (!establishedTask) return;
    void runProvision(establishedTask, []);
  }

  const totalAssigned = (projects ?? []).reduce((sum, item) => sum + item.asset_count, 0);
  const unassigned = Math.max(dataset.n_assets - totalAssigned, 0);
  const pendingProjects = (projects ?? []).filter((item) => item.sync_pending).length;

  // Trang chủ Label Studio suy từ URL của một phần bất kỳ, thay vì thêm một
  // field mới vào API chỉ để chở đúng cái origin đó. Không có phần nào thì
  // cũng chẳng có gì để xem bên đó, nên ẩn luôn link.
  const labelStudioHome = useMemo(() => {
    const first = projects?.[0];
    if (!first) return null;
    try {
      return new URL(first.url).origin;
    } catch {
      return null;
    }
  }, [projects]);

  return (
    <section className="labeling-workspace">
      <header className="labeling-hero">
        <span className="labeling-hero-icon"><Icon name="layers" /></span>
        <div className="labeling-hero-copy"><span>Annotation workspace</span><h2>Gán nhãn dữ liệu</h2><p>Tạo nhãn tự động, phân chia công việc và quản lý revision trước khi đóng băng dataset.</p></div>
        {labelStudioHome && <a className="btn labeling-open-home" href={labelStudioHome} target="_blank" rel="noreferrer">Mở Label Studio <Icon name="arrow" /></a>}
      </header>

      <div className="labeling-overview">
        <div><small>Tổng ảnh</small><strong>{dataset.n_assets.toLocaleString()}</strong><span>trong dataset live</span></div>
        <div><small>Đã phân công</small><strong>{totalAssigned.toLocaleString()}</strong><span>trên Label Studio</span></div>
        <div className={unassigned > 0 ? "attention" : ""}><small>Chưa phân công</small><strong>{unassigned.toLocaleString()}</strong><span>{unassigned > 0 ? "cần tạo phần mới" : "đã phân công đủ"}</span></div>
        <div className={pendingProjects > 0 ? "attention" : ""}><small>Chưa chốt</small><strong>{pendingProjects.toLocaleString()}</strong><span>phần có thay đổi</span></div>
      </div>

      <div className="labeling-flow-note"><span>01</span><div><strong>Prelabel tạo gợi ý ban đầu</strong><p>Revision được ghi vào Live để người gán nhãn kiểm tra và chỉnh sửa.</p></div><i /><span>02</span><div><strong>Label Studio là nơi review</strong><p>Submit nhãn chỉ tạo thay đổi chưa chốt, chưa tạo snapshot training.</p></div><i /><span>03</span><div><strong>Đóng băng tại tab Phiên bản</strong><p>Hub đồng bộ thay đổi và cố định ảnh cùng nhãn vào một version.</p></div></div>

      <PrelabelPanel datasetId={dataset.dataset_id} />

      <section className="labeling-projects-section">
        <div className="labeling-section-header">
          <div><span>Label Studio projects</span><h2>Phân công và review nhãn</h2><p>Mỗi phần là một project độc lập để nhiều người xử lý song song.</p></div>
          <span className="labeling-project-count"><strong>{projects?.length ?? "—"}</strong> phần</span>
        </div>

        {error && <div className="labeling-message error" role="alert"><Icon name="lock" /><div><strong>Không thể cập nhật workspace</strong><span>{error}</span></div></div>}
        {taskError && <div className="labeling-message error" role="alert"><Icon name="lock" /><div><strong>Không thể tải từ vựng task</strong><span>{taskError}</span></div></div>}
        {notice && <div className="labeling-message success"><Icon name="check" /><div><strong>Đã cập nhật Label Studio</strong><span>{notice}</span></div></div>}

        {projects !== null && projects.length === 0 && (
          <div className="labeling-provision initial">
            <div className="labeling-provision-copy"><span>Khởi tạo lần đầu</span><strong>Đưa dataset sang Label Studio</strong><p>Hub tự chia dataset lớn thành nhiều project và mang theo bbox/polygon từ annotation COCO đang active dưới dạng gợi ý để review.</p></div>
            <label><span>Loại tác vụ</span><select value={task} onChange={(event) => setTask(event.target.value)}>{cocoTasks.map((item) => <option key={item.task} value={item.task}>{item.label}</option>)}</select></label>
            <label><span>Lớp nhãn</span><input value={labelsInput} onChange={(event) => setLabelsInput(event.target.value)} placeholder="table, paragraph, title…" /><small>Để trống để lấy cả lớp nhãn và vùng nhãn từ COCO hiện có</small></label>
            <button className="btn primary" onClick={handleInitialProvision} disabled={busy || !task}><Icon name="arrow" />{busy ? "Đang khởi tạo…" : "Khởi tạo Label Studio"}</button>
          </div>
        )}

        {projects !== null && projects.length > 0 && unassigned > 0 && (
          <div className="labeling-provision compact">
            <div className="labeling-provision-copy"><span>Dataset có ảnh mới</span><strong>{unassigned.toLocaleString()} ảnh chưa được phân công</strong><p>Ảnh mới sẽ được thêm vào task <b>{projects[0].task}</b>; cấu hình các project hiện có được giữ nguyên.</p></div>
            <button className="btn primary" onClick={handlePushNewImages} disabled={busy}><Icon name="arrow" />{busy ? "Đang đẩy ảnh…" : `Đẩy ${unassigned.toLocaleString()} ảnh mới`}</button>
          </div>
        )}

        {projects !== null && projects.length > 0 && unassigned === 0 && (
          <div className="labeling-assignment-complete">
            <span><Icon name="check" /></span>
            <div><strong>Toàn bộ ảnh đã có trên Label Studio</strong><p>Không cần cấu hình hay cập nhật lại. Chỉ mở project để gán nhãn.</p></div>
          </div>
        )}

        {projects === null && <div className="labeling-loading"><i /><div><strong>Đang tải các phần gán nhãn</strong><span>Đang kết nối với Label Studio…</span></div></div>}

        {projects !== null && projects.length > 0 && <div className="labeling-table-wrap"><table className="hf-table labeling-table">
          <thead>
            <tr>
              <th>Phần</th>
              <th>Task</th>
              <th>Ảnh</th>
              <th>Trạng thái revision</th>
              <th>Checkpoint gần nhất</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {projects.map((project) => (
              <tr key={project.project_id}>
                <td>
                  <span className="labeling-shard-name">
                    <span><Icon name="bbox" /></span><span><strong>Phần {project.shard_index + 1}</strong><small>Project #{project.project_id}</small></span>
                  </span>
                  {project.last_error && (
                    <div className="hint error" title={project.last_error}>
                      {project.last_error}
                    </div>
                  )}
                </td>
                <td><span className="labeling-task-pill">{project.task}</span></td>
                <td><strong>{project.asset_count.toLocaleString()}</strong></td>
                <td>
                  {project.annotation_version === null ? (
                    <span className="labeling-revision-state draft">Chưa có revision</span>
                  ) : (
                    <span className="labeling-revision-state">Revision r{project.annotation_version}</span>
                  )}
                  {project.sync_pending && <span className="labeling-pending-change"><i />Có thay đổi chưa chốt</span>}
                </td>
                <td>{formatDate(project.last_synced_at)}</td>
                <td>
                  <div className="labeling-row-actions">
                    <a className="btn primary" href={project.url} target="_blank" rel="noreferrer">Gán nhãn <Icon name="arrow" /></a>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table></div>}
      </section>
    </section>
  );
}
