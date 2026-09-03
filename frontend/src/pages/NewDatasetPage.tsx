import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import "../components/hf/hf-list.css";
import { Icon } from "../components/hf/icons";
import {
  ApiError,
  commitAnnotation,
  commitIngest,
  createDataset,
  discardSource,
  listSourceItems,
  listSources,
  listTasks,
  provisionLabelStudio,
  registerSource,
  startSource,
  updateSourceItemSelection,
  uploadDirect,
  validateAnnotation,
} from "../api/client";
import type {
  AnnotationMatchReport,
  DatasetStatus,
  IngestSourceItem,
  IngestSourceItemsResponse,
  IngestSourceResponse,
  LabelStudioProjectSummary,
  TaskInfo,
  Visibility,
} from "../api/types";
import { useCurrentUser } from "../api/useCurrentUser";
import { DATASET_STATUS, LANGUAGES, LICENSES, toggle } from "../vocab";
import { uuid4 } from "../uuid";

type Step = "meta" | "task" | "images" | "review" | "labels" | "done";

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
  { key: "review", label: "Duyệt file", description: "Chọn file sẽ kéo về" },
  { key: "labels", label: "Tiến độ tải", description: "NiFi kéo dữ liệu về" },
];

const REVIEW_PAGE_SIZE = 100;

function expiryWarning(items: IngestSourceItem[]): string | null {
  const signed = items.filter((item) => item.is_signed_url);
  if (signed.length === 0) return null;
  const stamps = signed
    .map((item) => (item.expires_at === null ? null : Date.parse(item.expires_at)))
    .filter((value): value is number => value !== null && !Number.isNaN(value));
  if (stamps.length === 0) {
    return `${signed.length} link có chữ ký và sẽ hết hạn — bấm bắt đầu sớm.`;
  }
  const soonest = Math.min(...stamps);
  const hours = (soonest - Date.now()) / 3_600_000;
  if (hours <= 0) {
    return `Link đã HẾT HẠN lúc ${new Date(soonest).toLocaleString()} — kéo về sẽ lỗi 403. Dán lại link mới.`;
  }
  return `Link hết hạn lúc ${new Date(soonest).toLocaleString()} (còn ~${hours.toFixed(1)} giờ) — bấm bắt đầu trước lúc đó.`;
}

function formatBytes(value: number | null): string {
  if (value === null) return "—";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

// Locator của nguồn http/huggingface là URL đầy đủ (có cả query string của
// presigned URL) — hiển thị nguyên thì mỗi dòng dài vài trăm ký tự và không
// đọc được cái gì. Phần đuôi mới là thứ phân biệt các file với nhau.
function displayLocator(locator: string): string {
  const withoutQuery = locator.split("?")[0];
  const segments = withoutQuery.split("/").filter(Boolean);
  return segments.slice(-2).join("/") || withoutQuery;
}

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

  // Remote source used when pickMode === "link". Collection archives are
  // downloaded and unpacked by the archive worker; detected labels remain
  // pending until the user reviews them in the annotation tab.
  // Bước cuối — mở không gian gán nhãn trên Label Studio. `note` giữ lý do khi
  // KHÔNG mở được (vd task không xuất được COCO): đó không phải lỗi của việc
  // tạo bộ, nên không chặn wizard, chỉ nói rõ ra.
  const [provisioning, setProvisioning] = useState(false);
  const [labelProjects, setLabelProjects] = useState<LabelStudioProjectSummary[]>([]);
  const [labelNote, setLabelNote] = useState<string | null>(null);

  const [sourceKind, setSourceKind] = useState<"http" | "s3" | "huggingface" | "modelscope">("huggingface");
  const [sourceUri, setSourceUri] = useState("");
  const [registeredSource, setRegisteredSource] = useState<IngestSourceResponse | null>(null);

  // Bước duyệt file — nguồn đang ở 'pending', NiFi chưa được giao việc nào.
  const [reviewPage, setReviewPage] = useState<IngestSourceItemsResponse | null>(null);
  const [reviewOffset, setReviewOffset] = useState(0);
  const [reviewFilter, setReviewFilter] = useState<"all" | "selected" | "excluded">("all");
  const [reviewGlob, setReviewGlob] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);

  useEffect(() => {
    listTasks()
      .then(setTasks)
      .catch((err) => setError(String(err)));
  }, []);

  // Poll trạng thái nguồn mỗi 3s cho tới khi NiFi báo done/failed. Đây là
  // "thanh tiến độ" của bước labels khi dataset được tạo từ link nguồn.
  //
  // 'pending' cũng dừng poll: nguồn đang chờ người duyệt file, không có tiến
  // độ nào để đợi và một tick vào giữa lúc người dùng đang tick chọn sẽ ghi
  // đè state bằng bản chụp cũ hơn.
  useEffect(() => {
    if (
      !registeredSource ||
      registeredSource.status === "done" ||
      registeredSource.status === "failed" ||
      registeredSource.status === "pending"
    ) {
      return;
    }
    const timer = window.setInterval(() => {
      listSources(datasetId)
        .then((rows) => {
          const row = rows.find((item) => item.source_id === registeredSource.source_id);
          if (row === undefined) {
            setError(`Không tìm thấy nguồn ${registeredSource.source_id} khi cập nhật tiến độ.`);
            return;
          }
          setRegisteredSource(row);
          setError(null);
        })
        .catch((err) =>
          setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)),
        );
    }, 3000);
    return () => window.clearInterval(timer);
  }, [registeredSource, datasetId]);

  // Nạp lại danh sách mỗi khi đổi trang hoặc đổi bộ lọc. Phụ thuộc vào
  // `source_id` (chuỗi ổn định) chứ không phải cả object `registeredSource`:
  // loadReview() tự ghi lại object đó, nên phụ thuộc vào nó sẽ thành vòng lặp.
  useEffect(() => {
    if (step !== "review" || !registeredSource) return;
    void loadReview(reviewOffset, reviewFilter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, registeredSource?.source_id, reviewOffset, reviewFilter]);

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
            `(${result.pushed_asset_count} ảnh, ` +
            `${result.pushed_preannotation_count} vùng nhãn có sẵn)`,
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
      await discardPendingSource();
      // auto_start: false — nguồn dừng ở 'pending' để người dùng duyệt danh
      // sách file trước. Không có cờ này thì NiFi nhận việc ngay ở lượt poll
      // kế tiếp (≤30 giây) và màn duyệt không còn gì để duyệt.
      const source = await registerSource(datasetId, {
        kind: sourceKind,
        uri: sourceUri.trim(),
        source_system: `link-${sourceKind}`,
        created_by: owner.trim(),
        auto_start: false,
      });
      setRegisteredSource(source);
      push(`Đã liệt kê ${source.n_items} file từ ${sourceUri.trim()} — chờ bạn duyệt`);
      setReviewPage(null);
      setReviewOffset(0);
      setReviewFilter("all");
      setStep("review");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  /**
   * Nạp một trang danh sách file của nguồn đang chờ duyệt.
   *
   * Gọi lại sau MỌI thay đổi lựa chọn thay vì tự sửa state tại chỗ: `match_glob`
   * có thể đổi hàng nghìn dòng nằm ngoài trang đang xem, nên các con số tổng
   * (n_selected, selected_bytes) chỉ server mới biết đúng.
   */
  async function loadReview(
    offset: number,
    only: "all" | "selected" | "excluded",
  ) {
    if (!registeredSource) return;
    setReviewBusy(true);
    try {
      const page = await listSourceItems(datasetId, registeredSource.source_id, {
        limit: REVIEW_PAGE_SIZE,
        offset,
        only,
      });
      setReviewPage(page);
      setRegisteredSource(page.source);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setReviewBusy(false);
    }
  }

  async function applySelection(
    excluded: boolean,
    selector: { item_indexes?: number[]; match_glob?: string },
  ) {
    if (!registeredSource) return;
    setReviewBusy(true);
    setError(null);
    try {
      const result = await updateSourceItemSelection(datasetId, registeredSource.source_id, {
        excluded,
        ...selector,
      });
      setRegisteredSource(result.source);
      if (selector.match_glob !== undefined) {
        push(
          `${excluded ? "Đã bỏ" : "Đã chọn lại"} ${result.n_changed} file khớp ` +
            `${selector.match_glob}`,
        );
      }
      await loadReview(reviewOffset, reviewFilter);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setReviewBusy(false);
    }
  }

  /** 'pending' -> 'ready'. Từ đây NiFi nhận việc, không rút lại được. */
  async function handleStartSource() {
    if (!registeredSource) return;
    setReviewBusy(true);
    setError(null);
    try {
      const source = await startSource(datasetId, registeredSource.source_id);
      setRegisteredSource(source);
      push(`Bắt đầu kéo ${source.n_items} file từ ${source.uri}`);
      setStep("labels");
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setReviewBusy(false);
    }
  }

  async function discardPendingSource() {
    if (registeredSource === null || registeredSource.status !== "pending") return;
    await discardSource(datasetId, registeredSource.source_id);
    setRegisteredSource(null);
    setReviewPage(null);
  }

  async function handlePickModeChange(
    nextMode: "files" | "folder" | "zip" | "link",
  ) {
    if (nextMode === pickMode) return;
    setBusy(true);
    setError(null);
    try {
      if (nextMode !== "link") await discardPendingSource();
      setPickMode(nextMode);
      setImageFiles([]);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleSkipImages() {
    setBusy(true);
    setError(null);
    try {
      await discardPendingSource();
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
                  disabled={busy || reviewBusy}
                  onClick={() => void handlePickModeChange(key)}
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
                      <option value="modelscope">ModelScope dataset</option>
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
              <button className="btn" onClick={() => void handleSkipImages()} disabled={busy}>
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

        {step === "review" && registeredSource && (
          <section className="wizard-panel">
            <h2>Duyệt file trước khi kéo</h2>
            <p className="empty-hint">
              Đã liệt kê <b>{reviewPage?.n_total ?? registeredSource.n_items}</b> file trong{" "}
              <span className="mono">{registeredSource.uri}</span>. Bỏ những file không cần rồi
              bấm bắt đầu — NiFi chỉ nhận việc cho phần bạn giữ lại. Chưa có byte nào được tải
              về ở bước này.
            </p>

            {reviewPage !== null && expiryWarning(reviewPage.items) !== null && (
              <div className="note warn">
                <b>Link có hạn dùng</b>
                <p>{expiryWarning(reviewPage.items)}</p>
              </div>
            )}

            <div className="review-summary">
              <div>
                <strong>{reviewPage?.n_selected ?? 0}</strong>
                <span>sẽ kéo về</span>
              </div>
              <div>
                <strong>{reviewPage?.n_excluded ?? 0}</strong>
                <span>đã bỏ</span>
              </div>
              <div>
                <strong>{formatBytes(reviewPage?.selected_bytes ?? null)}</strong>
                <span>dung lượng phần giữ lại</span>
              </div>
            </div>

            {reviewPage !== null && reviewPage.n_selected_archives > 0 && (
              <div className={`note ${reviewPage.n_selected === 1 && reviewPage.n_selected_archives === 1 ? "" : "warn"}`}>
                <b>Một archive là một dataset</b>
                <p>
                  {reviewPage.n_selected === 1 && reviewPage.n_selected_archives === 1
                    ? "Sau khi bung, các nhãn phát hiện được sẽ chờ bạn chọn Sử dụng hoặc Bỏ qua."
                    : "Hãy giữ đúng một file .zip/.tar và bỏ các file còn lại. Mỗi archive phải được tạo thành một dataset riêng."}
                </p>
              </div>
            )}

            <div className="review-tools">
              <input
                type="text"
                value={reviewGlob}
                placeholder="Bỏ theo mẫu: *.txt, train/*, *.zip"
                onChange={(event) => setReviewGlob(event.target.value)}
              />
              <button
                className="btn"
                disabled={reviewBusy || reviewGlob.trim() === ""}
                onClick={() => void applySelection(true, { match_glob: reviewGlob.trim() })}
              >
                Bỏ file khớp
              </button>
              <button
                className="btn"
                disabled={reviewBusy || (reviewPage?.n_excluded ?? 0) === 0}
                onClick={() => void applySelection(false, { match_glob: "*" })}
              >
                Chọn lại tất cả
              </button>
            </div>

            <div className="review-filters">
              {([
                { key: "all", label: "Tất cả" },
                { key: "selected", label: "Sẽ kéo" },
                { key: "excluded", label: "Đã bỏ" },
              ] as const).map((option) => (
                <button
                  key={option.key}
                  type="button"
                  className={`pill ${reviewFilter === option.key ? "selected" : ""}`}
                  onClick={() => {
                    setReviewOffset(0);
                    setReviewFilter(option.key);
                  }}
                >
                  {option.label}
                </button>
              ))}
            </div>

            {reviewPage === null ? (
              <p className="empty-hint">Đang tải danh sách…</p>
            ) : reviewPage.items.length === 0 ? (
              <p className="empty-hint">Không có file nào trong bộ lọc này.</p>
            ) : (
              <table className="data-table review-table">
                <thead>
                  <tr>
                    <th>Kéo</th>
                    <th>File</th>
                    <th>Dung lượng</th>
                  </tr>
                </thead>
                <tbody>
                  {reviewPage.items.map((item) => (
                    <tr key={item.item_index} className={item.status === "excluded" ? "muted" : ""}>
                      <td>
                        <input
                          type="checkbox"
                          checked={item.status !== "excluded"}
                          disabled={reviewBusy}
                          aria-label={`Kéo ${displayLocator(item.locator)}`}
                          onChange={() =>
                            void applySelection(item.status !== "excluded", {
                              item_indexes: [item.item_index],
                            })
                          }
                        />
                      </td>
                      <td className="mono" title={item.locator}>
                        {displayLocator(item.locator)}
                        {item.is_archive && <small> archive · 1 dataset</small>}
                      </td>
                      <td>{formatBytes(item.size_bytes)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            <div className="review-pager">
              <button
                className="btn"
                disabled={reviewBusy || reviewOffset === 0}
                onClick={() => setReviewOffset(Math.max(0, reviewOffset - REVIEW_PAGE_SIZE))}
              >
                Trang trước
              </button>
              <span>
                {reviewPage === null
                  ? "—"
                  : `${reviewOffset + 1}–${reviewOffset + reviewPage.items.length}`}
              </span>
              <button
                className="btn"
                disabled={reviewBusy || reviewPage?.next_offset == null}
                onClick={() => setReviewOffset(reviewPage?.next_offset ?? reviewOffset)}
              >
                Trang sau
              </button>
            </div>

            <div className="wizard-actions">
              <button className="btn" disabled={reviewBusy} onClick={() => setStep("images")}>
                Quay lại
              </button>
              <button
                className="btn primary"
                disabled={
                  reviewBusy ||
                  (reviewPage?.n_selected ?? 0) === 0 ||
                  ((reviewPage?.n_selected_archives ?? 0) > 0 &&
                    ((reviewPage?.n_selected_archives ?? 0) !== 1 || reviewPage?.n_selected !== 1))
                }
                onClick={() => void handleStartSource()}
              >
                Bắt đầu tải {reviewPage?.n_selected ?? 0} file
              </button>
            </div>
          </section>
        )}

        {step === "labels" && registeredSource && (
          <section className="wizard-panel">
            <h2>
              {(reviewPage?.n_selected_archives ?? 0) > 0
                ? "Đang tải và giải nén dataset"
                : "Đang tải dữ liệu từ nguồn"}
            </h2>
            <p className="empty-hint">
              Hệ thống đang lấy dữ liệu từ <span className="mono">{registeredSource.uri}</span>.
              {(reviewPage?.n_selected_archives ?? 0) > 0
                ? " Ảnh sẽ được giải nén theo đúng đường dẫn trong archive; file nhãn nhận diện được sẽ chờ bạn duyệt."
                : " Bộ dữ liệu mặc định chưa có nhãn; bạn có thể gắn nhãn sau khi dữ liệu về đủ."}
            </p>
            {(() => {
              // Mẫu số đếm CẢ item bị loại: một item quarantine (link chết,
              // không phải ảnh) vẫn là item NiFi đã xử lý xong, và
              // _recompute_source_progress() dùng đúng tổng đó để quyết định
              // 'done'. Chỉ đếm n_fetched thì thanh dừng ở 90% trong khi
              // trạng thái ngay bên dưới đã ghi "Hoàn tất".
              const resolved = registeredSource.n_fetched + registeredSource.n_quarantined;
              const pct =
                registeredSource.n_items > 0
                  ? Math.round((resolved / registeredSource.n_items) * 100)
                  : 0;
              return (
                <div className="source-progress">
                  <span>
                    {registeredSource.n_fetched} / {registeredSource.n_items} file — {pct}%
                    {registeredSource.n_quarantined > 0 &&
                      ` (${registeredSource.n_quarantined} bị loại)`}
                  </span>
                  <div>
                    <i style={{ width: `${Math.max(pct, resolved > 0 ? 4 : 0)}%` }} />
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
                  ((reviewPage?.n_selected_archives ?? 0) > 0
                    ? "Archive đã được tải và giải nén xong. Hãy kiểm tra các file nhãn được phát hiện trước khi tạo version."
                    : `NiFi đã kéo xong ${registeredSource.n_fetched} file.`)}
                {registeredSource.status === "failed" &&
                  (registeredSource.error_msg || "Nguồn gặp lỗi, xem log NiFi để biết chi tiết.")}
                {(registeredSource.status === "ready" || registeredSource.status === "listing" ||
                  registeredSource.status === "pending") &&
                  "Trang này tự cập nhật mỗi vài giây. Bạn có thể rời màn hình — tiến độ vẫn theo dõi được ở màn chi tiết dataset."}
              </p>
            </div>
            <div className="wizard-actions">
              {(reviewPage?.n_selected_archives ?? 0) > 0 && registeredSource.status === "done" ? (
                <Link
                  className="btn primary"
                  to={`/datasets/${datasetId}?tab=annotations`}
                  data-testid="review-archive-labels"
                >
                  Kiểm tra nhãn phát hiện →
                </Link>
              ) : (
                <button className="btn primary" onClick={() => void finish()} disabled={busy}>
                  Xong bước này →
                </button>
              )}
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
