import { formatMessage, translate } from "i18n";
import { useEffect, useMemo, useState } from "react";
import { useHistory } from "react-router-dom";
import SyntheticToggle from "../components/SyntheticToggle";
import TaskIllustration from "../components/TaskIllustration";
import AnnotationGuide from "../components/AnnotationGuide";
import "../components/task-cards.css";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import "../components/hf/hf-list.css";
import { Icon } from "../components/hf/icons";
import {
  ApiError,
  commitAnnotation,
  commitIngest,
  createDataset,
  listTasks,
  provisionCVAT,
  registerSource,
  uploadDirect,
  validateAnnotation,
} from "../api/client";
import type {
  AnnotationMatchReport,
  DatasetStatus,
  CVATTask,
  TaskInfo,
  Visibility,
} from "../api/types";
import { useCurrentUser } from "../api/useCurrentUser";
import {
  DATASET_STATUS, LANGUAGES, LICENSES, toggle,
} from "../vocab";
import { uuid4 } from "../uuid";

type Step = "meta" | "task" | "images" | "labels" | "done";

const STEPS: { key: Step; label: string; description: string }[] = [
  { key: "meta", label: translate("Thông tin"), description: translate("Tên, quyền truy cập và mô tả") },
  { key: "task", label: translate("Task & nhãn"), description: translate("Mục đích và định dạng nhãn") },
  { key: "images", label: translate("Dữ liệu ảnh"), description: translate("Chọn file hoặc thư mục ảnh") },
  { key: "labels", label: translate("Nhãn dữ liệu"), description: translate("Kiểm tra và tải file nhãn") },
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

export default function NewDatasetPage(): React.JSX.Element {
  const history = useHistory();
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

  // Remote source used when pickMode === "link". Collection archives are
  // downloaded and unpacked by the archive worker; detected labels remain
  // pending until the user reviews them in the annotation tab.
  const [provisioning, setProvisioning] = useState(false);
  const [labelProjects, setLabelProjects] = useState<CVATTask[]>([]);
  const [labelNote, setLabelNote] = useState<string | null>(null);

  const [sourceKind, setSourceKind] = useState<"http" | "s3" | "huggingface" | "modelscope">("huggingface");
  const [sourceUri, setSourceUri] = useState("");
  useEffect(() => {
    listTasks()
      .then(setTasks)
      .catch((err) => setError(String(err)));
  }, []);

  const effectiveSlug = slugTouched ? slug : slugify(prettyName);
  const tags = useMemo(
    () => tagInput
      .split(",")
      .map((tag) => slugify(tag))
      .filter(Boolean),
    [tagInput],
  );

  const taskGroups = useMemo(() => {
    const groups = new Map<string, TaskInfo[]>();
    for (const task of tasks) {
      if (!task.selectable && !selectedTasks.includes(task.task)) continue;
      const list = groups.get(task.category) ?? [];
      list.push(task);
      groups.set(task.category, list);
    }
    return [...groups.entries()];
  }, [tasks, selectedTasks]);

  const activeTask = tasks.find((task) => task.task === labelTask);
  // A speech task makes this an audio dataset: the server then accepts only recordings (and the reverse).
  const audioTask = (name: string): boolean => tasks.find((task) => task.task === name)?.modalities.includes("audio") ?? false;
  const isAudio = selectedTasks.some(audioTask);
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

  function push(message: string): void {
    setLog((previous) => [...previous, message]);
  }

  /** Provision the first CVAT shard after committing the dataset. */
  async function finish(id: string): Promise<void> {
    setStep("done");
    if (!id || !labelTask) return;
    if (!activeTask?.annotation_contract.cvat_formats.includes(labelFormat)) {
      setLabelNote(activeTask?.annotation_contract.limitations ?? translate("Chọn task để xem khả năng gán nhãn."));
      return;
    }
    setProvisioning(true);
    setLabelNote(null);
    try {
      const result = await provisionCVAT(id, { task: labelTask, labels: [], capacity: 500 });
      setLabelProjects(result);
      if (result.length > 0) push(formatMessage("Đã mở {0} task gán nhãn trên CVAT", [String(result.length)]));
      if (result.length === 0) {
        setLabelNote(translate("Chưa có ảnh trong bộ để gán nhãn. Mở tab Gán nhãn sau khi ảnh về đủ."));
      }
    } catch (err) {
      setLabelNote(err instanceof ApiError ? err.message : String(err));
    } finally {
      setProvisioning(false);
    }
  }

  const missing = [
    prettyName.trim() === "" && translate("tên hiển thị"),
    effectiveSlug === "" && "slug",
    owner.trim() === "" && translate("danh tính người dùng (đang tải /v1/me)"),
  ].filter((value): value is string => typeof value === "string");
  const metaValid = missing.length === 0;
  const activeSteps = isAudio ? STEPS.map((item) => (item.key === "images" ? {
    ...item, label: translate("Dữ liệu âm thanh"), description: translate("Chọn file ghi âm hoặc file .zip"),
  } : item)) : STEPS;
  const currentStepIndex =
    step === "done" ? activeSteps.length : activeSteps.findIndex((item) => item.key === step);
  const progress = Math.round((currentStepIndex / activeSteps.length) * 100);

  async function handleCreate(): Promise<void> {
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
        media_kind: isAudio ? "audio" : "image",
        languages,
        tags,
        task_categories: selectedTasks,
      });
      setDatasetId(id);
      push(formatMessage("Đã đăng ký dataset {0}", [String(effectiveSlug)]));
      setStep(activeTask && !activeTask.modalities.includes("image") && !isAudio ? "labels" : "images");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  // Start remote downloads immediately and use the Sources tab for progress and archive review.
  async function handleRegisterSource(): Promise<void> {
    if (sourceUri.trim() === "") return;
    setBusy(true);
    setError(null);
    try {
      await registerSource(datasetId, {
        kind: sourceKind,
        uri: sourceUri.trim(),
        source_system: `link-${sourceKind}`,
        created_by: owner.trim(),
        auto_start: true,
      });
      history.push(`/datasets/${datasetId}?tab=sources`);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handlePickModeChange(
    nextMode: "files" | "folder" | "zip" | "link",
  ): Promise<void> {
    if (nextMode === pickMode) return;
    setBusy(true);
    setError(null);
    try {
      setPickMode(nextMode);
      setImageFiles([]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSkipImages(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      setStep("labels");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleUploadImages(): Promise<void> {
    if (imageFiles.length === 0) {
      setStep("labels");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // Chia lô để một lần upload không dựng một request khổng lồ.
      const hashes: string[] = [];
      // Recordings are far larger than images; smaller batches keep each request under the direct-upload cap.
      const CHUNK = isAudio ? 5 : 25;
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
  async function handleCheckLabels(): Promise<void> {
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

  async function handleUploadLabels(): Promise<void> {
    if (labelFiles.length === 0 || !activeTask || !activeFormat) {
      void finish(datasetId);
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
              "(thư mục con) lúc upload để phân biệt, thay vì tên file trần.",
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
          formatMessage("Đã nộp {0} ({1}) — gắn {2} ảnh{3}", [String(file.name), String(activeFormat.label), String(assets.length), String(report.supported ? `, phủ ${report.coverage_pct}% bộ` : ", không đối chiếu được")]),
        );
      }
      void finish(datasetId);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>

      <div className="wizard hub-management-page" data-testid="NewDatasetPage">
        <DatasetTabHeader title={translate("Tạo dataset")} description={null}
          actions={<span className="hub-tab-count">{`${translate("Bước")} `}{Math.min(currentStepIndex + 1, activeSteps.length)} / {activeSteps.length}</span>} />

        <div className="wizard-layout">
          <aside className="wizard-sidebar" aria-label={translate("Các bước tạo dataset")}>
            <div className="wizard-steps">
              {activeSteps.map((item, index) => {
                const isDone = currentStepIndex > index;
                const isActive = step === item.key;
                return (
                  <button
                    type="button"
                    key={item.key}
                    data-testid={`create-step-${item.key}`}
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

                    </span>
                  </button>
                );
              })}
            </div>
          </aside>

          <main className="wizard-content">
            <div className="wizard-mobile-progress">
              <span>{`${translate("Bước")} `}{Math.min(currentStepIndex + 1, activeSteps.length)} / {activeSteps.length}</span>
              <div>
                <i style={{ width: `${Math.max(progress, 8)}%` }} />
              </div>
            </div>

            {error && <div className="note error wizard-error">{error}</div>}

            {step === "meta" && (
              <section className="wizard-panel">
                <h2>{translate("Thông tin bộ dữ liệu")}</h2>
                <p className="empty-hint">{translate("Những thông tin này giúp mọi người tìm kiếm và sử dụng bộ dữ liệu đúng mục đích.")}</p>
                <div className="form-grid">
                  <label>
                    <span>{translate("Tên hiển thị *")}</span>
                    <input
                      data-testid="dataset-new-name" value={prettyName}
                      onChange={(event) => setPrettyName(event.target.value)}
                      placeholder={translate("Road Signs VN")}
                    />
                  </label>
                  <label>
                    <span>{translate("Slug *")}</span>
                    <input
                      data-testid="dataset-new-slug" value={effectiveSlug}
                      onChange={(event) => {
                        setSlugTouched(true);
                        setSlug(slugify(event.target.value));
                      }}
                      placeholder="vtsai/road-signs"
                    />
                  </label>
                  <label>
                    <span>{translate("Người tạo")}</span>
                    <input value={owner || "đang tải…"} readOnly disabled />
                    <small className="hint">{translate("Tài khoản đang đăng nhập.")}</small>
                  </label>
                  <label>
                    <span>{translate("License")}</span>
                    <select value={license} onChange={(event) => setLicense(event.target.value)}>
                      {LICENSES.map((item) => (
                        <option key={item} value={item}>
                          {item}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span>{translate("Vòng đời")}</span>
                    <select
                      value={status}
                      onChange={(event) => setStatus(event.target.value as DatasetStatus)}
                    >
                      {DATASET_STATUS.filter((item) => item.key !== "published").map((item) => (
                        <option key={item.key} value={item.key}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span>{translate("Phạm vi")}</span>
                    <select
                      value={visibility}
                      onChange={(event) => setVisibility(event.target.value as Visibility)}
                    >
                      <option value={"private"}>{translate("private")}</option>
                      <option value={"internal"}>{translate("internal")}</option>
                      <option value={"public"}>{translate("public")}</option>
                      <option value="restricted">{translate("restricted (hạn chế)")}</option>
                      <option value="confidential">{translate("confidential (mật)")}</option>
                    </select>
                  </label>
                  <SyntheticToggle checked={isSynthetic} onChange={setIsSynthetic} testId="dataset-new-synthetic" />
                  <label className="span-2">
                    <span>{translate("Mô tả")}</span>
                    <textarea
                      rows={3}
                      value={description}
                      onChange={(event) => setDescription(event.target.value)}
                      placeholder={translate("Ảnh biển báo giao thông chụp từ camera hành trình…")}
                    />
                  </label>
                  <label className="span-2">
                    <span>{translate("Tags (phân tách bằng dấu phẩy)")}</span>
                    <input
                      value={tagInput}
                      onChange={(event) => setTagInput(event.target.value)}
                      placeholder="traffic, vietnam, dashcam"
                    />
                  </label>
                </div>

                <h3>{translate("Ngôn ngữ")}</h3>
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

                <div className="wizard-actions">
                  {!metaValid && (
                    <span className="empty-hint" style={{ alignSelf: "center", margin: 0 }}>{`${translate("Còn thiếu:")} `}{missing.join(", ")}
                    </span>
                  )}
                  <button className="btn primary" data-testid="dataset-new-next" disabled={!metaValid} onClick={() => setStep("task")}>{translate("Tiếp: chọn nhãn →")}</button>
                </div>
              </section>
            )}

            {step === "task" && (
              <section className="wizard-panel">
                <h2>{`${translate("Tác vụ")} `}<small>{translate("Chọn nhiều")}</small></h2>
                {taskGroups.map(([category, items]) => (
                  <div key={category} className="section">
                    <h3>{category}</h3>
                    <div className="task-visual-grid">
                      {items.map((task) => (
                        <button
                          type="button"
                          key={task.task}
                          className={`task-visual-card ${selectedTasks.includes(task.task) ? "selected" : ""}`}
                          data-testid={`task-card-${task.task}`}
                          aria-pressed={selectedTasks.includes(task.task)}
                          onClick={() => {
                            // One dataset holds one media kind, so audio and image tasks do not mix.
                            const next = toggle(selectedTasks, task.task)
                              .filter((name) => audioTask(name) === audioTask(task.task));
                            setSelectedTasks(next);
                            if (next.includes(task.task) && !labelTask) setLabelTask(task.task);
                            if (!next.includes(labelTask)) setLabelTask(next[0] ?? "");
                          }}
                        >
                          <TaskIllustration task={task.task} />
                          <span className="task-card-check" aria-hidden="true">{selectedTasks.includes(task.task) ? "✓" : ""}</span>
                          <strong>{task.label}</strong>
                          <span className={`task-card-support ${task.annotation_contract.cvat_formats.length ? "editable" : ""}`}>{task.annotation_contract.cvat_formats.length ? translate("Gán nhãn · Save · Version") : task.task === "video-classification" ? translate("Chưa có ingest video") : translate("Nhận file · chưa có editor")}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}

                {selectedTasks.length > 0 && (
                  <div className="section">
                    <h3>{translate("Nhãn sẽ nộp cho task nào?")}</h3>
                    <div className="task-grid">
                      {selectedTasks.map((key) => {
                        const task = tasks.find((item) => item.task === key);
                        if (!task) return null;
                        return (
                          <button
                            type="button"
                            key={key}
                            data-testid={`label-task-${key}`}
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
                        <h3>{translate("Định dạng file nhãn")}</h3>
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
                                data-testid={`label-format-${format.annotation_format}`}
                                name="labelFormat"
                                checked={labelFormat === format.annotation_format}
                                onChange={() => setLabelFormat(format.annotation_format)}
                              />
                              <div>
                                <div className="format-name">
                                  {format.label}
                                  <span className="tiny-pill">
                                    {format.cardinality === "single_file" ?
                                      translate("1 file chung cho cả bộ") :
                                      translate("1 file cho mỗi ảnh")}
                                  </span>
                                </div>
                                <div className="format-hint">
                                  {format.file_extensions.join(", ")} · {format.media_type}
                                </div>
                              </div>
                            </label>
                          ))}
                        </div>
                        <AnnotationGuide key={activeTask.task} task={activeTask} />
                      </>
                    )}
                  </div>
                )}

                <div className="wizard-actions">
                  <button className="btn" onClick={() => setStep("meta")}>{translate("← Quay lại")}</button>
                  <button className="btn primary" data-testid="dataset-new-create" disabled={busy} onClick={handleCreate}>
                    {busy ? translate("Đang tạo…") : translate("Tạo dataset & tiếp tục →")}
                  </button>
                </div>
              </section>
            )}

            {step === "images" && (
              <section className="wizard-panel">
                <h2>{isAudio ? translate("Upload file ghi âm") : translate("Upload ảnh")}</h2>
                {isAudio && <p className="empty-hint" data-testid="dataset-audio-hint">{translate("Nhận WAV, MP3, FLAC, M4A, OGG/Opus, AAC. Mỗi file được kiểm tra phát được, đo thời lượng và tần số lấy mẫu; file hỏng hoặc không phải âm thanh bị cách ly.")}</p>}
                <div className="task-grid">
                  {(
                    [
                      ["files", translate("Chọn nhiều file")],
                      ["folder", translate("Chọn cả thư mục")],
                      ["zip", translate("Nộp file .zip")],
                      ["link", translate("Kéo từ link nguồn")],
                    ] as const
                  ).filter(([key]) => !isAudio || key !== "link").map(([key, label]) => (
                    <button
                      type="button"
                      key={key}
                      data-testid={`dataset-pick-${key}`}
                      className={`pill ${pickMode === key ? "selected" : ""}`}
                      disabled={busy}
                      onClick={() => { void handlePickModeChange(key); }}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {pickMode === "link" ? (
                  <>
                    <p className="empty-hint">{translate("Dán link tới một prefix S3, một URL trực tiếp, hoặc một dataset Hugging Face. Nguồn bắt đầu tải ngay; theo dõi tại tab Nguồn. Với gói dữ liệu từ URL trực tiếp, chọn ảnh và nhãn sau khi giải nén.")}</p>
                    <div className="form-grid">
                      <label>
                        <span>{translate("Loại nguồn")}</span>
                        <select
                          data-testid="dataset-source-kind" value={sourceKind}
                          onChange={(event) => setSourceKind(event.target.value as typeof sourceKind)
                          }
                        >
                          <option value="huggingface">{translate("Hugging Face dataset")}</option>
                          <option value="modelscope">{translate("ModelScope dataset")}</option>
                          <option value="http">{translate("URL trực tiếp")}</option>
                          <option value="s3">{translate("S3 prefix")}</option>
                        </select>
                      </label>
                      <label className="span-2">
                        <span>{translate("Link nguồn")}</span>
                        <input
                          data-testid="dataset-source-uri" value={sourceUri}
                          onChange={(event) => setSourceUri(event.target.value)}
                          placeholder={
                            sourceKind === "huggingface" ?
                              "https://huggingface.co/datasets/org/name" :
                              sourceKind === "s3" ?
                                "s3://bucket/prefix" :
                                "https://example.com/dataset.zip"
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
                        type={"file"}
                        multiple
                        accept={pickMode === "zip" ? ".zip" : isAudio ? "audio/*,.opus,.m4a" : "image/*"}
                        // webkitdirectory không có trong kiểu của React nên phải spread.
                        {...(pickMode === "folder" ?
                          ({ webkitdirectory: "", directory: "" } as Record<string, string>) :
                          {})}
                        onChange={(event) => setImageFiles([...(event.target.files ?? [])])}
                      />
                      <span className="upload-icon">
                        <Icon name="folderimg" color="var(--blue)" />
                      </span>
                      <strong>
                        {imageFiles.length > 0 ?
                          formatMessage("{0} file đã sẵn sàng", [String(imageFiles.length)]) :
                          translate("Chọn dữ liệu để tải lên")}
                      </strong>
                      <span>
                        {pickMode === "folder" ?
                          translate("Chọn một thư mục, cấu trúc đường dẫn sẽ được giữ nguyên") :
                          pickMode === "zip" ?
                            (isAudio ? translate("Chọn một hoặc nhiều file .zip chứa file ghi âm") :
                              translate("Chọn một hoặc nhiều file .zip chứa ảnh")) :
                            (isAudio ? translate("Chọn một hoặc nhiều file ghi âm từ máy của bạn") :
                              translate("Chọn một hoặc nhiều file ảnh từ máy của bạn"))}
                      </span>
                      <em>{translate("Duyệt file")}</em>
                    </label>
                    {imageFiles.length > 0 && (
                      <p className="stats">{`${translate("Đã chọn")} `}{imageFiles.length}{` ${translate("file")}`}{pickMode === "zip" ?
                        ` ${translate("— server sẽ bung từng file, giữ nguyên cấu trúc thư mục")}` :
                        ""}
                      {pickMode === "folder" ? ` ${translate("— đường dẫn tương đối được giữ để khớp nhãn")}` : ""}
                      </p>
                    )}
                  </>
                )}

                <div className="wizard-actions">
                  <button className="btn" onClick={() => { void handleSkipImages(); }} disabled={busy}>{translate("Bỏ qua")}</button>
                  {pickMode === "link" ? (
                    <button
                      className="btn primary"
                      data-testid="dataset-source-download" onClick={handleRegisterSource}
                      disabled={busy || sourceUri.trim() === ""}
                    >
                      {busy ? translate("Đang đăng ký…") : translate("Tải dữ liệu →")}
                    </button>
                  ) : (
                    <button className="btn primary" onClick={handleUploadImages} disabled={busy}>
                      {busy ? translate("Đang upload…") : translate("Upload & tiếp tục →")}
                    </button>
                  )}
                </div>
              </section>
            )}

            {step === "labels" && (
              <section className="wizard-panel">
                <h2>{translate("Upload nhãn")}</h2>
                {activeTask && activeFormat ? (
                  <div className="note">
                    <b>
                      {activeTask.label} → {activeFormat.label}
                    </b>
                    <p>
                      {activeFormat.cardinality === "single_file" ?
                        formatMessage("Nộp MỘT file {0} chung cho cả bộ.", [String(activeFormat.file_extensions.join("/"))]) :
                        formatMessage("Nộp một file {0} cho mỗi ảnh.", [String(activeFormat.file_extensions.join("/"))])}{" "}{`${translate("Nhãn sẽ được gắn vào")} `}{uploadedHashes.length}{` ${translate("ảnh vừa upload.")}`}</p>
                  </div>
                ) : (
                  <p className="empty-hint">{translate("Chưa chọn task/format ở bước 2 — bỏ qua bước này.")}</p>
                )}
                {activeTask && <AnnotationGuide key={activeTask.task} task={activeTask} />}
                <label className={`upload-zone compact ${labelFiles.length > 0 ? "has-files" : ""}`}>
                  <input
                    type={"file"}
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
                    {labelFiles.length > 0 ? formatMessage("{0} file nhãn đã chọn", [String(labelFiles.length)]) : translate("Chọn file nhãn")}
                  </strong>
                  <span>
                    {activeFormat ?
                      formatMessage("Hỗ trợ {0}", [String(activeFormat.file_extensions.join(", "))]) :
                      translate("Chọn task và định dạng ở bước trước")}
                  </span>
                  <em>{translate("Duyệt file")}</em>
                </label>
                {activeTask?.modalities.includes("image") && uploadedHashes.length === 0 && labelFiles.length > 0 && (
                  <div className="note error">{translate("Chưa có ảnh nào trong bộ này nên nhãn không có gì để trỏ tới. Quay lại bước 3 upload ảnh trước.")}</div>
                )}

                {checking && <p className="empty-hint">{translate("Đang đối chiếu nhãn với ảnh trong bộ…")}</p>}
                {match && !checking && (
                  <div className={`note ${match.supported && !match.fits ? "error" : ""}`}>
                    <b>
                      {!match.supported ?
                        translate("Không kiểm được") :
                        match.fits ?
                          translate("Nhãn khớp bộ dữ liệu") :
                          translate("Nhãn KHÔNG khớp bộ dữ liệu")}
                    </b>
                    {match.record_count !== null ? <p>{match.reason}</p> : match.supported ? (
                      <p>{`${translate("File nhãn nhắc tới")} `}{match.referenced_count}{` ${translate("ảnh: khớp")}`}{" "}
                        {match.matched_count}{`${translate(", không tìm thấy")} `}{match.unmatched_count}{translate(". Phủ")}{" "}
                        {match.coverage_pct}{`${translate("% trong")} `}{match.dataset_asset_count}{` ${translate("ảnh của bộ.")}`}{match.unmatched_references.length > 0 && (
                          <>
                            {" "}{translate("Không tìm thấy:")}{" "}
                            <span className="mono">
                              {match.unmatched_references.slice(0, 5).join(", ")}
                            </span>
                            {match.unmatched_count > 5 ? ` … và ${match.unmatched_count - 5} nữa` : ""}
                          </>
                        )}
                        {match.ambiguous_references.length > 0 && (
                          <>
                            {" "}{translate("Tên trùng, khớp nhiều ảnh khác nhau (cần dùng đường dẫn đầy đủ):")}{" "}
                            <span className="mono">
                              {match.ambiguous_references.slice(0, 5).join(", ")}
                            </span>
                            {match.ambiguous_count > 5 ?
                              ` … và ${match.ambiguous_count - 5} nữa` :
                              ""}
                          </>
                        )}
                      </p>
                    ) : (
                      <p>{match.reason}{` ${translate("— vẫn nộp được, nhưng không xác nhận được nó thuộc bộ này.")}`}</p>
                    )}
                  </div>
                )}
                <div className="wizard-actions">
                  <button className="btn" onClick={() => { void finish(datasetId); }} disabled={busy}>{translate("Bỏ qua")}</button>
                  <button
                    className="btn"
                    onClick={handleCheckLabels}
                    disabled={busy || checking || labelFiles.length === 0}
                  >
                    {checking ? translate("Đang kiểm…") : translate("Kiểm nhãn trước")}
                  </button>
                  <button
                    className="btn primary"
                    onClick={handleUploadLabels}
                    disabled={busy || checking || (activeTask?.modalities.includes("image") && labelFiles.length > 0 && uploadedHashes.length === 0)}
                  >
                    {busy ? translate("Đang nộp…") : translate("Nộp nhãn & hoàn tất →")}
                  </button>
                </div>
              </section>
            )}

            {step === "done" && (
              <section className="wizard-panel">
                <h2>{translate("Xong")}</h2>
                <div className="note">
                  <b>{effectiveSlug}</b>
                  <p>{translate("Tình trạng của bộ này được tính lại từ dữ liệu thật mỗi lần đọc — nếu còn ảnh chưa có nhãn thì nó sẽ hiện “Thiếu nhãn” cho tới khi đủ, và chỉ thành “Sẵn sàng train” khi mọi ảnh đều đã có nhãn.")}</p>
                </div>

                {provisioning && (
                  <div className="note">
                    <b>{translate("Đang mở không gian gán nhãn…")}</b>
                    <p>{translate("Đang giao tối đa 500 ảnh đầu tiên cùng nhãn có sẵn vào CVAT.")}</p>
                  </div>
                )}

                {!provisioning && labelProjects.length > 0 && (
                  <div className="note">
                    <b>{`${translate("Sẵn sàng gán nhãn —")} `}{labelProjects.length}{` ${translate("task trên CVAT")}`}</b>
                    <p>{translate("Hoàn thành các job CVAT rồi chốt version trong Dataset Hub. Nếu còn ảnh chưa phân công, giao tiếp ở tab Gán nhãn của bộ.")}</p>
                    <ul className="wizard-project-list">
                      {labelProjects.map((project) => (
                        <li key={project.task_id}>
                          <a
                            className="btn primary"
                            href={`/tasks/${project.task_id}`}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {project.title} ↗
                          </a>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {!provisioning && labelNote && (
                  <div className="note">
                    <b>{translate("Chưa mở được không gian gán nhãn")}</b>
                    <p>{labelNote}</p>
                    <p>{translate("Bộ dữ liệu vẫn đã tạo xong. Mở lại bất cứ lúc nào ở tab “Gán nhãn” trong màn chi tiết bộ.")}</p>
                  </div>
                )}
                <div className="wizard-actions">
                  <button className="btn" onClick={() => history.push("/datasets")}>{translate("Về danh sách")}</button>
                  <button
                    className="btn primary"
                    onClick={() => history.push(`/datasets/${encodeURIComponent(datasetId)}`)}
                  >{translate("Xem dataset →")}</button>
                </div>
              </section>
            )}

            {log.length > 0 && (
              <section className="wizard-log">
                <span className="wizard-log-title">{translate("Hoạt động gần đây")}</span>
                {log.map((line, index) => (
                  <div key={index}>✓ {line}</div>
                ))}
              </section>
            )}
          </main>
        </div>
      </div>
    </>
  );
}
