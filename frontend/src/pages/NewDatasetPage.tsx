import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import "../components/hf/hf-list.css";
import { Icon } from "../components/hf/icons";
import {
  ApiError,
  commitAnnotation,
  commitIngest,
  createDataset,
  listSources,
  listTasks,
  provisionLabelStudio,
  registerSource,
  uploadDirect,
  validateAnnotation,
} from "../api/client";
import type {
  AnnotationMatchReport,
  DatasetStatus,
  IngestSourceResponse,
  LabelStudioProjectSummary,
  TaskInfo,
  Visibility,
} from "../api/types";
import { useCurrentUser } from "../api/useCurrentUser";
import { DATASET_STATUS, LANGUAGES, LICENSES, toggle } from "../vocab";
import { uuid4 } from "../uuid";

type Step = "meta" | "task" | "images" | "labels" | "done";

const STEPS: { key: Step; label: string; description: string }[] = [
  { key: "meta", label: "Thông tin", description: "Tên, quyền truy cập và mô tả" },
  { key: "task", label: "Task & nhãn", description: "Mục đích và định dạng nhãn" },
  { key: "images", label: "Dữ liệu ảnh", description: "Chọn file hoặc thư mục ảnh" },
  { key: "labels", label: "Nhãn dữ liệu", description: "Kiểm tra và tải file nhãn" },
];

// Khi dataset được tạo từ link nguồn, bước cuối không còn là form nộp nhãn mà
// là theo dõi tiến độ NiFi kéo về — đổi nhãn sidebar cho khớp với nội dung
// thật đang hiển thị.
const STEPS_FOR_SOURCE_LINK: { key: Step; label: string; description: string }[] = [
  { key: "meta", label: "Thông tin", description: "Tên, quyền truy cập và mô tả" },
  { key: "task", label: "Task & nhãn", description: "Mục đích và định dạng nhãn" },
  { key: "images", label: "Dữ liệu ảnh", description: "Đăng ký link nguồn" },
  { key: "labels", label: "Tiến độ tải", description: "NiFi kéo dữ liệu về" },
];

function slugify(value: string): string {
  return (
    value
      .toLowerCase()
      .normalize("NFD")
      // Dấu tổ hợp tiếng Việt. Viết bằng escape chứ không phải ký tự thật: dấu
      // tổ hợp trong source hiển thị vô hình và dễ bị mangle khi copy/paste.
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9._/-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 100)
  );
}

export default function NewDatasetPage() {
  const navigate = useNavigate();
  const [step, setStep] = useState<Step>("meta");
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [log, setLog] = useState<string[]>([]);

  // Bước 1 — metadata do người khai
  const [prettyName, setPrettyName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  // Người tạo KHÔNG gõ tay: lấy từ chính API key đang dùng. Trước đây đây là
  // một ô text tự do, nên hai người cùng bộ có thể ghi hai cái tên khác nhau
  // vào created_by của cùng một đợt upload, và không cái nào buộc phải khớp
  // chủ sở hữu thật mà server tự gán. undefined = chưa tải xong /v1/me.
  const currentUser = useCurrentUser();
  const owner = currentUser?.display_name ?? "";
  const [description, setDescription] = useState("");
  const [license, setLicense] = useState<string>("internal");
  const [status, setStatus] = useState<DatasetStatus>("draft");
  const [visibility, setVisibility] = useState<Visibility>("internal");
  const [isSynthetic, setIsSynthetic] = useState(false);
  const [languages, setLanguages] = useState<string[]>([]);
  const [tagInput, setTagInput] = useState("");

  // Bước 2 — task quyết định format nhãn hợp lệ
  const [selectedTasks, setSelectedTasks] = useState<string[]>([]);
  const [labelTask, setLabelTask] = useState<string>("");
  const [labelFormat, setLabelFormat] = useState<string>("");

  // Bước 3-4 — file
  const [imageFiles, setImageFiles] = useState<File[]>([]);
  const [labelFiles, setLabelFiles] = useState<File[]>([]);

  const [datasetId, setDatasetId] = useState<string>("");
  const [uploadedHashes, setUploadedHashes] = useState<string[]>([]);
  const [pickMode, setPickMode] = useState<"files" | "folder" | "zip" | "link">("files");
  const [match, setMatch] = useState<AnnotationMatchReport | null>(null);
  const [checking, setChecking] = useState(false);

  // Nguồn xa (NiFi kéo về) — dùng khi pickMode === "link". Dataset đi theo
  // đường này coi như CHƯA CÓ NHÃN: NiFi chỉ land ảnh, không có gì để đối
  // chiếu nhãn cho tới khi ảnh thật sự nằm trong bộ, nên bước "labels" đổi
  // hẳn thành theo dõi tiến độ tải thay vì form nộp nhãn.
  // Bước cuối — mở không gian gán nhãn trên Label Studio. `note` giữ lý do khi
  // KHÔNG mở được (vd task không xuất được COCO): đó không phải lỗi của việc
  // tạo bộ, nên không chặn wizard, chỉ nói rõ ra.
  const [provisioning, setProvisioning] = useState(false);
  const [labelProjects, setLabelProjects] = useState<LabelStudioProjectSummary[]>([]);
  const [labelNote, setLabelNote] = useState<string | null>(null);

  const [sourceKind, setSourceKind] = useState<"http" | "s3" | "huggingface">("huggingface");
  const [sourceUri, setSourceUri] = useState("");
  const [registeredSource, setRegisteredSource] = useState<IngestSourceResponse | null>(null);

  useEffect(() => {
    listTasks()
      .then(setTasks)
      .catch((err) => setError(String(err)));
  }, []);

  // Poll trạng thái nguồn mỗi 3s cho tới khi NiFi báo done/failed. Đây là
  // "thanh tiến độ" của bước labels khi dataset được tạo từ link nguồn.
  useEffect(() => {
    if (!registeredSource || registeredSource.status === "done" || registeredSource.status === "failed") {
      return;
    }
    const timer = window.setInterval(() => {
      listSources(datasetId)
        .then((rows) => {
          const row = rows.find((item) => item.source_id === registeredSource.source_id);
          if (row) setRegisteredSource(row);
        })
        .catch(() => {
          // Lỗi mạng thoáng qua không nên làm gãy polling — thử lại ở tick sau.
        });
    }, 3000);
    return () => window.clearInterval(timer);
  }, [registeredSource, datasetId]);

  const effectiveSlug = slugTouched ? slug : slugify(prettyName);
  const tags = useMemo(
    () =>
      tagInput
        .split(",")
        .map((tag) => slugify(tag))
        .filter(Boolean),
    [tagInput],
  );

  const taskGroups = useMemo(() => {
    const groups = new Map<string, TaskInfo[]>();
    for (const task of tasks) {
      const list = groups.get(task.category) ?? [];
      list.push(task);
      groups.set(task.category, list);
    }
    return [...groups.entries()];
  }, [tasks]);

  const activeTask = tasks.find((task) => task.task === labelTask);
  const activeFormat = activeTask?.formats.find(
    (format) => format.annotation_format === labelFormat,
  );

  // Khi đổi task, format mặc định phải theo task mới — nếu không sẽ gửi lên một
  // cặp task/format mà backend từ chối ở /v1/annotations/commit.
  useEffect(() => {
    if (!activeTask) return;
    if (!activeTask.allowed_formats.includes(labelFormat)) {
      setLabelFormat(activeTask.default_format);
    }
  }, [activeTask, labelFormat]);

  function push(message: string) {
    setLog((previous) => [...previous, message]);
  }

  /**
   * Kết thúc wizard: sang bước "Xong" NGAY rồi mới mở project gán nhãn ở nền.
   *
   * Vì sao tự động: yêu cầu là "tạo dataset xong, mở Label Studio là thấy bộ
   * đấy". Bắt bấm thêm một nút nữa thì bộ vừa tạo nằm im cho tới khi có người
   * nhớ ra.
   *
   * Vì sao lỗi ở đây KHÔNG làm hỏng wizard: bộ dữ liệu đã tạo xong và ảnh đã
   * nằm trong kho — không mở được không gian gán nhãn (task không xuất được
   * COCO, Label Studio đang tắt…) là việc làm lại được bất cứ lúc nào ở tab
   * "Gán nhãn" của bộ.
   */
  async function finish(id: string = datasetId) {
    setStep("done");
    if (!id || !labelTask) return;
    setProvisioning(true);
    setLabelNote(null);
    try {
      const result = await provisionLabelStudio(id, { task: labelTask });
      setLabelProjects(result.projects);
      if (result.created_project_count > 0) {
        push(
          `Đã mở ${result.created_project_count} project gán nhãn trên Label Studio ` +
            `(${result.pushed_asset_count} ảnh)`,
        );
      }
      if (result.projects.length === 0) {
        setLabelNote(
          "Chưa có ảnh nào trong bộ để gán nhãn — mở lại ở tab “Gán nhãn” sau khi ảnh về đủ.",
        );
      }
    } catch (err) {
      setLabelNote(err instanceof ApiError ? err.message : String(err));
    } finally {
      setProvisioning(false);
    }
  }

  const missing = [
    prettyName.trim() === "" && "tên hiển thị",
    effectiveSlug === "" && "slug",
    owner.trim() === "" && "danh tính người dùng (đang tải /v1/me)",
  ].filter((value): value is string => typeof value === "string");
  const metaValid = missing.length === 0;
  const activeSteps = registeredSource ? STEPS_FOR_SOURCE_LINK : STEPS;
  const currentStepIndex =
    step === "done" ? activeSteps.length : activeSteps.findIndex((item) => item.key === step);
  const progress = Math.round((currentStepIndex / activeSteps.length) * 100);

  async function handleCreate() {
    setBusy(true);
    setError(null);
    try {
      const id = uuid4();
      await createDataset({
        dataset_id: id,
        slug: effectiveSlug,
        pretty_name: prettyName.trim(),
        // owner KHÔNG gửi nữa: server tự gán chủ sở hữu từ API key đã xác
        // thực (xem storage_api/models.py::DatasetCreateRequest). Ô "owner"
        // trên form này chỉ còn để hiển thị và điền created_by cho các request
        // bên dưới (registerSource, commitAnnotation) — server cũng ghi đè nốt
        // field đó bằng cùng danh tính (storage_api/deps.py::stamp_creator),
        // nên gửi lên chỉ là để không phá model cũ, không phải nguồn sự thật.
        description: description.trim(),
        license,
        status,
        visibility,
        is_synthetic: isSynthetic,
        languages,
        tags,
        task_categories: selectedTasks,
      });
      setDatasetId(id);
      push(`Đã đăng ký dataset ${effectiveSlug}`);
      setStep("images");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  /**
   * Đăng ký nguồn xa (S3 prefix / URL / dataset Hugging Face) để NiFi kéo về.
   * Khác `handleUploadImages`: byte không đi qua trình duyệt hay storage-api,
   * nên không có `uploadedHashes` để gắn nhãn ngay — bước "labels" sau đó chỉ
   * còn hiển thị tiến độ tải, không có form nộp nhãn.
   */
  async function handleRegisterSource() {
    if (sourceUri.trim() === "") return;
    setBusy(true);
    setError(null);
    try {
      const source = await registerSource(datasetId, {
        kind: sourceKind,
        uri: sourceUri.trim(),
        source_system: `link-${sourceKind}`,
        created_by: owner.trim(),
      });
      setRegisteredSource(source);
      push(`Đã đăng ký nguồn ${sourceUri.trim()} — ${source.n_items} file sẽ được NiFi kéo về`);
      setStep("labels");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadImages() {
    if (imageFiles.length === 0) {
      setStep("labels");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // Chia lô để một lần upload không dựng một request khổng lồ.
      const hashes: string[] = [];
      const CHUNK = 25;
      for (let offset = 0; offset < imageFiles.length; offset += CHUNK) {
        const chunk = imageFiles.slice(offset, offset + CHUNK);
        const landed = await uploadDirect(
          datasetId,
          "browser-upload",
          chunk,
          pickMode === "zip",
        );
        const report = await commitIngest({
          batch_id: `ui-${datasetId}-${offset}`,
          dataset_id: datasetId,
          source_system: "browser-upload",
          items: landed.items.map((item) => ({
            landing_key: item.landing_key,
            original_name: item.original_name,
          })),
        });
        for (const item of report.items) {
          if (item.content_sha256) hashes.push(item.content_sha256);
        }
        push(
          `Lô ${offset / CHUNK + 1}: ${report.n_new} ảnh mới, ` +
            `${report.n_dup_in_lake} trùng, ${report.n_corrupt} hỏng`,
        );
      }
      setUploadedHashes(hashes);
      setStep("labels");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  /** Đối chiếu mà KHÔNG commit — người dùng xem trước rồi mới quyết. */
  async function handleCheckLabels() {
    if (labelFiles.length === 0 || !activeTask || !activeFormat) return;
    setChecking(true);
    setError(null);
    setMatch(null);
    try {
      const landed = await uploadDirect(datasetId, "browser-upload", [labelFiles[0]]);
      setMatch(
        await validateAnnotation({
          dataset_id: datasetId,
          task: activeTask.task,
          annotation_format: activeFormat.annotation_format,
          landing_key: landed.items[0].landing_key,
          original_name: labelFiles[0].name,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setChecking(false);
    }
  }

  async function handleUploadLabels() {
    if (labelFiles.length === 0 || !activeTask || !activeFormat) {
      void finish();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      for (const file of labelFiles) {
        const landed = await uploadDirect(datasetId, "browser-upload", [file]);
        const key = landed.items[0].landing_key;

        // Đối chiếu TRƯỚC khi commit: mở file ra xem nó thật sự nhắc tới ảnh
        // nào. `assets` do client khai nên không đối chiếu thì nộp nhầm nhãn
        // của bộ khác vẫn ghi thành công.
        const report = await validateAnnotation({
          dataset_id: datasetId,
          task: activeTask.task,
          annotation_format: activeFormat.annotation_format,
          landing_key: key,
          original_name: file.name,
        });
        setMatch(report);
        if (report.supported && report.ambiguous_count > 0) {
          throw new ApiError(
            422,
            `${file.name}: ${report.ambiguous_count} tên trong file nhãn khớp với NHIỀU ảnh ` +
              `khác nhau trong bộ (${report.ambiguous_references
                .slice(0, 5)
                .join(", ")}) — có ảnh trùng tên nhưng khác nội dung. Dùng đường dẫn đầy đủ ` +
              `(thư mục con) lúc upload để phân biệt, thay vì tên file trần.`,
          );
        }
        if (report.supported && !report.fits) {
          throw new ApiError(
            422,
            `${file.name}: ${report.unmatched_count}/${report.referenced_count} ảnh trong ` +
              `file nhãn không có trong bộ này (${report.unmatched_references
                .slice(0, 5)
                .join(", ")}). Nhãn này có phải của bộ khác không?`,
          );
        }

        // Nếu đối chiếu được thì lấy đúng hash mà file nhãn nhắc tới, không
        // gắn bừa toàn bộ ảnh vừa upload.
        const assets = report.supported ? report.matched_hashes : uploadedHashes;
        await commitAnnotation({
          annotation_set_id: uuid4(),
          dataset_id: datasetId,
          task: activeTask.task,
          annotation_format: activeFormat.annotation_format,
          media_type: activeFormat.media_type,
          source_system: "browser-upload",
          original_name: file.name,
          landing_key: key,
          created_by: owner.trim(),
          // Nhãn gắn vào NỘI DUNG ảnh (sha256), không gắn vào lần nộp.
          assets,
          metadata: { uploaded_via: "web-registry" },
        });
        push(
          `Đã nộp ${file.name} (${activeFormat.label}) — gắn ${assets.length} ảnh` +
            (report.supported ? `, phủ ${report.coverage_pct}% bộ` : ", không đối chiếu được"),
        );
      }
      void finish();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="hf-scope">
      <header className="topbar wizard-topbar">
        <Link className="brand" to="/datasets" style={{ textDecoration: "none" }}>
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <span className="topbar-divider" />
        <span className="topbar-context">Tạo dataset mới</span>
        <div className="spacer" />
        <Link className="toplink wizard-exit" to="/datasets">
          <span aria-hidden="true">←</span> Về danh sách
        </Link>
      </header>

      <div className="wizard">
        <header className="wizard-intro">
          <div>
            <span className="wizard-eyebrow">Dataset registry</span>
            <h1>Tạo bộ dữ liệu mới</h1>
            <p>Thiết lập metadata, tải dữ liệu và kiểm tra nhãn trong một luồng liền mạch.</p>
          </div>
          <div className="wizard-progress-summary" aria-label={`Tiến độ ${progress}%`}>
            <strong>{progress}%</strong>
            <span>hoàn thành</span>
          </div>
        </header>

        <div className="wizard-layout">
          <aside className="wizard-sidebar" aria-label="Các bước tạo dataset">
            <div className="wizard-steps">
              {activeSteps.map((item, index) => {
                const isDone = currentStepIndex > index;
                const isActive = step === item.key;
                return (
                  <button
                    type="button"
                    key={item.key}
                    className={`wizard-step ${isActive ? "active" : ""} ${isDone ? "done" : ""}`}
                    onClick={() => {
                      if (index < currentStepIndex && datasetId === "") setStep(item.key);
                    }}
                    disabled={
                      index > currentStepIndex || step === "done" || (datasetId !== "" && isDone)
                    }
                    aria-current={isActive ? "step" : undefined}
                  >
                    <span className="step-marker">{isDone ? "✓" : index + 1}</span>
                    <span className="step-copy">
                      <strong>{item.label}</strong>
                      <small>{item.description}</small>
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="wizard-sidebar-tip">
              <Icon name="spark" color="var(--yellow)" />
              <div>
                <strong>Tự động lưu theo bước</strong>
                <span>Dataset được đăng ký trước khi dữ liệu ảnh được tải lên.</span>
              </div>
            </div>
          </aside>

          <main className="wizard-content">
            <div className="wizard-mobile-progress">
              <span>Bước {Math.min(currentStepIndex + 1, activeSteps.length)} / {activeSteps.length}</span>
              <div>
                <i style={{ width: `${Math.max(progress, 8)}%` }} />
              </div>
            </div>

            {error && <div className="note error wizard-error">{error}</div>}

        {step === "meta" && (
          <section className="wizard-panel">
            <h2>Thông tin bộ dữ liệu</h2>
            <p className="empty-hint">
              Những thông tin này giúp mọi người tìm kiếm và sử dụng bộ dữ liệu đúng mục đích.
            </p>
            <div className="form-grid">
              <label>
                <span>Tên hiển thị *</span>
                <input
                  value={prettyName}
                  onChange={(event) => setPrettyName(event.target.value)}
                  placeholder="Road Signs VN"
                />
              </label>
              <label>
                <span>Slug *</span>
                <input
                  value={effectiveSlug}
                  onChange={(event) => {
                    setSlugTouched(true);
                    setSlug(slugify(event.target.value));
                  }}
                  placeholder="vtsai/road-signs"
                />
              </label>
              <label>
                <span>Người tạo</span>
                <input value={owner || "đang tải…"} readOnly disabled />
                <small className="hint">
                  Lấy từ tài khoản đang đăng nhập — chủ sở hữu bộ dữ liệu do server gán,
                  không khai được từ trình duyệt.
                </small>
              </label>
              <label>
                <span>License</span>
                <select value={license} onChange={(event) => setLicense(event.target.value)}>
                  {LICENSES.map((item) => (
                    <option key={item} value={item}>
                      {item}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>Vòng đời</span>
                <select
                  value={status}
                  onChange={(event) => setStatus(event.target.value as DatasetStatus)}
                >
                  {DATASET_STATUS.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>Phạm vi</span>
                <select
                  value={visibility}
                  onChange={(event) => setVisibility(event.target.value as Visibility)}
                >
                  <option value="private">private</option>
                  <option value="internal">internal</option>
                  <option value="public">public</option>
                  <option value="restricted">restricted (hạn chế)</option>
                  <option value="confidential">confidential (mật)</option>
                </select>
              </label>
              <label className="span-2">
                <span>
                  <input
                    type="checkbox"
                    checked={isSynthetic}
                    onChange={(event) => setIsSynthetic(event.target.checked)}
                    style={{ marginRight: 8 }}
                  />
                  Dữ liệu tổng hợp (synthetic) — toàn bộ hoặc một phần do model sinh ra
                </span>
              </label>
              <label className="span-2">
                <span>Mô tả</span>
                <textarea
                  rows={3}
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  placeholder="Ảnh biển báo giao thông chụp từ camera hành trình…"
                />
              </label>
              <label className="span-2">
                <span>Tags (phân tách bằng dấu phẩy)</span>
                <input
                  value={tagInput}
                  onChange={(event) => setTagInput(event.target.value)}
                  placeholder="traffic, vietnam, dashcam"
                />
              </label>
            </div>

            <h3>Ngôn ngữ</h3>
            <div className="task-grid">
              {LANGUAGES.map((item) => (
                <button
                  type="button"
                  key={item.key}
                  className={`pill ${languages.includes(item.key) ? "selected" : ""}`}
                  onClick={() => setLanguages(toggle(languages, item.key))}
                >
                  <Icon name="globe" color="#60a5fa" />
                  {item.label}
                </button>
              ))}
            </div>

            <p className="empty-hint">
              Phạm vi và vòng đời hiện chỉ là dữ liệu mô tả — backend chưa có tầng
              authorization nào thi hành chúng.
            </p>

            <div className="wizard-actions">
              {!metaValid && (
                <span className="empty-hint" style={{ alignSelf: "center", margin: 0 }}>
                  Còn thiếu: {missing.join(", ")}
                </span>
              )}
              <button className="btn primary" disabled={!metaValid} onClick={() => setStep("task")}>
                Tiếp: chọn nhãn →
              </button>
            </div>
          </section>
        )}

        {step === "task" && (
          <section className="wizard-panel">
            <h2>Bộ dữ liệu này dùng cho task nào?</h2>
            <p className="empty-hint">
              Đánh dấu mọi task bộ này phục vụ. Task được chọn để nộp nhãn ở dưới sẽ
              quyết định định dạng file nhãn hợp lệ.
            </p>
            {taskGroups.map(([category, items]) => (
              <div key={category} className="section">
                <h3>{category}</h3>
                <div className="task-grid">
                  {items.map((task) => (
                    <button
                      type="button"
                      key={task.task}
                      className={`pill ${selectedTasks.includes(task.task) ? "selected" : ""}`}
                      onClick={() => {
                        const next = toggle(selectedTasks, task.task);
                        setSelectedTasks(next);
                        if (next.includes(task.task) && !labelTask) setLabelTask(task.task);
                        if (!next.includes(task.task) && labelTask === task.task)
                          setLabelTask(next[0] ?? "");
                      }}
                    >
                      {task.label}
                    </button>
                  ))}
                </div>
              </div>
            ))}

            {selectedTasks.length > 0 && (
              <div className="section">
                <h3>Nhãn sẽ nộp cho task nào?</h3>
                <div className="task-grid">
                  {selectedTasks.map((key) => {
                    const task = tasks.find((item) => item.task === key);
                    if (!task) return null;
                    return (
                      <button
                        type="button"
                        key={key}
                        className={`pill ${labelTask === key ? "selected" : ""}`}
                        onClick={() => setLabelTask(key)}
                      >
                        {task.label}
                      </button>
                    );
                  })}
                </div>

                {activeTask && (
                  <>
                    <h3>Định dạng file nhãn</h3>
                    <div className="format-list">
                      {activeTask.formats.map((format) => (
                        <label
                          key={format.annotation_format}
                          className={`format-option ${
                            labelFormat === format.annotation_format ? "selected" : ""
                          }`}
                        >
                          <input
                            type="radio"
                            name="labelFormat"
                            checked={labelFormat === format.annotation_format}
                            onChange={() => setLabelFormat(format.annotation_format)}
                          />
                          <div>
                            <div className="format-name">
                              {format.label}
                              <span className="tiny-pill">
                                {format.cardinality === "single_file"
                                  ? "1 file chung cho cả bộ"
                                  : "1 file cho mỗi ảnh"}
                              </span>
                            </div>
                            <div className="format-hint">
                              {format.file_extensions.join(", ")} · {format.media_type}
                            </div>
                          </div>
                        </label>
                      ))}
                    </div>
                    <p className="empty-hint">
                      Danh sách này do backend quy định (bảng <code>task_definitions</code>) —
                      nộp sai cặp task/format sẽ bị từ chối ở API, không chỉ ở UI.
                    </p>
                  </>
                )}
              </div>
            )}

            <div className="wizard-actions">
              <button className="btn" onClick={() => setStep("meta")}>
                ← Quay lại
              </button>
              <button className="btn primary" disabled={busy} onClick={handleCreate}>
                {busy ? "Đang tạo…" : "Tạo dataset & tiếp tục →"}
              </button>
            </div>
          </section>
        )}

        {step === "images" && (
          <section className="wizard-panel">
            <h2>Upload ảnh</h2>
            <div className="task-grid">
              {(
                [
                  ["files", "Chọn nhiều file"],
                  ["folder", "Chọn cả thư mục"],
                  ["zip", "Nộp file .zip"],
                  ["link", "Kéo từ link nguồn"],
                ] as const
              ).map(([key, label]) => (
                <button
                  type="button"
                  key={key}
                  className={`pill ${pickMode === key ? "selected" : ""}`}
                  onClick={() => {
                    setPickMode(key);
                    setImageFiles([]);
                    // Đổi khỏi "link" sau khi đã đăng ký nguồn: bỏ state cũ để
                    // bước "labels" không còn hiện nhầm thanh tiến độ của một
                    // nguồn người dùng đã không chọn nữa.
                    if (key !== "link") setRegisteredSource(null);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>

            {pickMode === "link" ? (
              <>
                <p className="empty-hint">
                  Dán link tới một prefix S3, một URL trực tiếp, hoặc một dataset Hugging
                  Face — NiFi sẽ kéo byte về, không đi qua trình duyệt. File .zip/.tar
                  trong nguồn được NiFi tự bung trước khi ghi vào bộ. Bộ dữ liệu tạo theo
                  đường này mặc định <b>chưa có nhãn</b>.
                </p>
                <div className="form-grid">
                  <label>
                    <span>Loại nguồn</span>
                    <select
                      value={sourceKind}
                      onChange={(event) =>
                        setSourceKind(event.target.value as typeof sourceKind)
                      }
                    >
                      <option value="huggingface">Hugging Face dataset</option>
                      <option value="http">URL trực tiếp</option>
                      <option value="s3">S3 prefix</option>
                    </select>
                  </label>
                  <label className="span-2">
                    <span>Link nguồn</span>
                    <input
                      value={sourceUri}
                      onChange={(event) => setSourceUri(event.target.value)}
                      placeholder={
                        sourceKind === "huggingface"
                          ? "https://huggingface.co/datasets/org/name"
                          : sourceKind === "s3"
                            ? "s3://bucket/prefix"
                            : "https://example.com/dataset.zip"
                      }
                    />
                  </label>
                </div>
              </>
            ) : (
              <>
                <label className={`upload-zone ${imageFiles.length > 0 ? "has-files" : ""}`}>
                  <input
                    // key ép React dựng lại input khi đổi chế độ: đổi thuộc tính
                    // webkitdirectory trên một input đang sống thì trình duyệt bỏ qua.
                    key={pickMode}
                    type="file"
                    multiple
                    accept={pickMode === "zip" ? ".zip" : "image/*"}
                    // webkitdirectory không có trong kiểu của React nên phải spread.
                    {...(pickMode === "folder"
                      ? ({ webkitdirectory: "", directory: "" } as Record<string, string>)
                      : {})}
                    onChange={(event) => setImageFiles([...(event.target.files ?? [])])}
                  />
                  <span className="upload-icon">
                    <Icon name="folderimg" color="var(--blue)" />
                  </span>
                  <strong>
                    {imageFiles.length > 0
                      ? `${imageFiles.length} file đã sẵn sàng`
                      : "Chọn dữ liệu để tải lên"}
                  </strong>
                  <span>
                    {pickMode === "folder"
                      ? "Chọn một thư mục, cấu trúc đường dẫn sẽ được giữ nguyên"
                      : pickMode === "zip"
                        ? "Chọn một hoặc nhiều file .zip chứa ảnh"
                        : "Chọn một hoặc nhiều file ảnh từ máy của bạn"}
                  </span>
                  <em>Duyệt file</em>
                </label>
                {imageFiles.length > 0 && (
                  <p className="stats">
                    Đã chọn {imageFiles.length} file
                    {pickMode === "zip"
                      ? " — server sẽ bung từng file, giữ nguyên cấu trúc thư mục"
                      : ""}
                    {pickMode === "folder" ? " — đường dẫn tương đối được giữ để khớp nhãn" : ""}
                  </p>
                )}
              </>
            )}

            <div className="wizard-actions">
              <button className="btn" onClick={() => setStep("labels")} disabled={busy}>
                Bỏ qua
              </button>
              {pickMode === "link" ? (
                <button
                  className="btn primary"
                  onClick={handleRegisterSource}
                  disabled={busy || sourceUri.trim() === ""}
                >
                  {busy ? "Đang đăng ký…" : "Đăng ký nguồn & theo dõi tiến độ →"}
                </button>
              ) : (
                <button className="btn primary" onClick={handleUploadImages} disabled={busy}>
                  {busy ? "Đang upload…" : "Upload & tiếp tục →"}
                </button>
              )}
            </div>
          </section>
        )}

        {step === "labels" && registeredSource && (
          <section className="wizard-panel">
            <h2>Đang tải dữ liệu từ nguồn</h2>
            <p className="empty-hint">
              NiFi đang kéo byte về từ <span className="mono">{registeredSource.uri}</span>.
              Bộ dữ liệu này mặc định <b>chưa có nhãn</b> — quay lại gắn nhãn sau khi dữ
              liệu đã về đủ, ở màn chi tiết dataset.
            </p>
            {(() => {
              const pct =
                registeredSource.n_items > 0
                  ? Math.round((registeredSource.n_fetched / registeredSource.n_items) * 100)
                  : 0;
              return (
                <div className="source-progress">
                  <span>
                    {registeredSource.n_fetched} / {registeredSource.n_items} file — {pct}%
                  </span>
                  <div>
                    <i style={{ width: `${Math.max(pct, registeredSource.n_fetched > 0 ? 4 : 0)}%` }} />
                  </div>
                </div>
              );
            })()}
            <div className="note">
              <b>
                {registeredSource.status === "done"
                  ? "Hoàn tất"
                  : registeredSource.status === "failed"
                    ? "Lỗi"
                    : "Đang chạy"}
              </b>
              <p>
                {registeredSource.status === "done" &&
                  `NiFi đã kéo xong ${registeredSource.n_fetched} file.`}
                {registeredSource.status === "failed" &&
                  (registeredSource.error_msg || "Nguồn gặp lỗi, xem log NiFi để biết chi tiết.")}
                {(registeredSource.status === "ready" || registeredSource.status === "listing" ||
                  registeredSource.status === "pending") &&
                  "Trang này tự cập nhật mỗi vài giây. Bạn có thể rời màn hình — tiến độ vẫn theo dõi được ở màn chi tiết dataset."}
              </p>
            </div>
            <div className="wizard-actions">
              <button className="btn primary" onClick={() => void finish()} disabled={busy}>
                Xong bước này →
              </button>
            </div>
          </section>
        )}

        {step === "labels" && !registeredSource && (
          <section className="wizard-panel">
            <h2>Upload nhãn</h2>
            {activeTask && activeFormat ? (
              <div className="note">
                <b>
                  {activeTask.label} → {activeFormat.label}
                </b>
                <p>
                  {activeFormat.cardinality === "single_file"
                    ? `Nộp MỘT file ${activeFormat.file_extensions.join("/")} chung cho cả bộ.`
                    : `Nộp một file ${activeFormat.file_extensions.join("/")} cho mỗi ảnh.`}{" "}
                  Nhãn sẽ được gắn vào {uploadedHashes.length} ảnh vừa upload.
                </p>
              </div>
            ) : (
              <p className="empty-hint">Chưa chọn task/format ở bước 2 — bỏ qua bước này.</p>
            )}
            <label className={`upload-zone compact ${labelFiles.length > 0 ? "has-files" : ""}`}>
              <input
                type="file"
                multiple={activeFormat?.cardinality === "per_asset"}
                accept={activeFormat?.file_extensions.join(",")}
                onChange={(event) => {
                  setLabelFiles([...(event.target.files ?? [])]);
                  setMatch(null);
                }}
              />
              <span className="upload-icon">
                <Icon name="doc" color="var(--violet)" />
              </span>
              <strong>
                {labelFiles.length > 0 ? `${labelFiles.length} file nhãn đã chọn` : "Chọn file nhãn"}
              </strong>
              <span>
                {activeFormat
                  ? `Hỗ trợ ${activeFormat.file_extensions.join(", ")}`
                  : "Chọn task và định dạng ở bước trước"}
              </span>
              <em>Duyệt file</em>
            </label>
            {uploadedHashes.length === 0 && labelFiles.length > 0 && (
              <div className="note error">
                Chưa có ảnh nào trong bộ này nên nhãn không có gì để trỏ tới. Quay lại
                bước 3 upload ảnh trước.
              </div>
            )}

            {checking && <p className="empty-hint">Đang đối chiếu nhãn với ảnh trong bộ…</p>}
            {match && !checking && (
              <div className={`note ${match.supported && !match.fits ? "error" : ""}`}>
                <b>
                  {!match.supported
                    ? "Không kiểm được"
                    : match.fits
                      ? "Nhãn khớp bộ dữ liệu"
                      : "Nhãn KHÔNG khớp bộ dữ liệu"}
                </b>
                {match.supported ? (
                  <p>
                    File nhãn nhắc tới {match.referenced_count} ảnh: khớp{" "}
                    {match.matched_count}, không tìm thấy {match.unmatched_count}. Phủ{" "}
                    {match.coverage_pct}% trong {match.dataset_asset_count} ảnh của bộ.
                    {match.unmatched_references.length > 0 && (
                      <>
                        {" "}
                        Không tìm thấy:{" "}
                        <span className="mono">
                          {match.unmatched_references.slice(0, 5).join(", ")}
                        </span>
                        {match.unmatched_count > 5 ? ` … và ${match.unmatched_count - 5} nữa` : ""}
                      </>
                    )}
                    {match.ambiguous_references.length > 0 && (
                      <>
                        {" "}
                        Tên trùng, khớp nhiều ảnh khác nhau (cần dùng đường dẫn đầy đủ):{" "}
                        <span className="mono">
                          {match.ambiguous_references.slice(0, 5).join(", ")}
                        </span>
                        {match.ambiguous_count > 5
                          ? ` … và ${match.ambiguous_count - 5} nữa`
                          : ""}
                      </>
                    )}
                  </p>
                ) : (
                  <p>{match.reason} — vẫn nộp được, nhưng không xác nhận được nó thuộc bộ này.</p>
                )}
              </div>
            )}
            <div className="wizard-actions">
              <button className="btn" onClick={() => void finish()} disabled={busy}>
                Bỏ qua
              </button>
              <button
                className="btn"
                onClick={handleCheckLabels}
                disabled={busy || checking || labelFiles.length === 0}
              >
                {checking ? "Đang kiểm…" : "Kiểm nhãn trước"}
              </button>
              <button
                className="btn primary"
                onClick={handleUploadLabels}
                disabled={busy || checking || (labelFiles.length > 0 && uploadedHashes.length === 0)}
              >
                {busy ? "Đang nộp…" : "Nộp nhãn & hoàn tất →"}
              </button>
            </div>
          </section>
        )}

        {step === "done" && (
          <section className="wizard-panel">
            <h2>Xong</h2>
            <div className="note">
              <b>{effectiveSlug}</b>
              <p>
                Tình trạng của bộ này được tính lại từ dữ liệu thật mỗi lần đọc — nếu còn
                ảnh chưa có nhãn thì nó sẽ hiện “Thiếu nhãn” cho tới khi đủ, và chỉ thành
                “Sẵn sàng train” khi mọi ảnh đều đã có nhãn.
              </p>
            </div>

            {provisioning && (
              <div className="note">
                <b>Đang mở không gian gán nhãn…</b>
                <p>Chia ảnh thành các phần và đẩy sang Label Studio.</p>
              </div>
            )}

            {!provisioning && labelProjects.length > 0 && (
              <div className="note">
                <b>Sẵn sàng gán nhãn — {labelProjects.length} phần trên Label Studio</b>
                <p>
                  Bộ được cắt thành nhiều phần để mở nhanh và chia được cho nhiều người
                  làm song song. <b>Mỗi phần có chuỗi version nhãn riêng</b>: gán nhãn xong
                  một phần là phần đó lên version mới trong Dataset Hub, không đụng tới các
                  phần khác.
                </p>
                <ul className="wizard-project-list">
                  {labelProjects.map((project) => (
                    <li key={project.project_id}>
                      <a
                        className="btn primary"
                        href={project.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Phần {project.shard_index + 1} · {project.asset_count} ảnh ↗
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {!provisioning && labelNote && (
              <div className="note">
                <b>Chưa mở được không gian gán nhãn</b>
                <p>{labelNote}</p>
                <p>
                  Bộ dữ liệu vẫn đã tạo xong. Mở lại bất cứ lúc nào ở tab “Gán nhãn” trong
                  màn chi tiết bộ.
                </p>
              </div>
            )}
            <div className="wizard-actions">
              <button className="btn" onClick={() => navigate("/datasets")}>
                Về danh sách
              </button>
              <button
                className="btn primary"
                onClick={() => navigate(`/datasets/${encodeURIComponent(datasetId)}`)}
              >
                Xem dataset →
              </button>
            </div>
          </section>
        )}

            {log.length > 0 && (
              <section className="wizard-log">
                <span className="wizard-log-title">Hoạt động gần đây</span>
                {log.map((line, index) => (
                  <div key={index}>✓ {line}</div>
                ))}
              </section>
            )}
          </main>
        </div>
      </div>
    </div>
  );
}
