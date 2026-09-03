import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import "../components/hf/hf-list.css";
import { Icon, type IconName } from "../components/hf/icons";
import { ApiError, listTasks, searchDatasets } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import type {
  DatasetResponse,
  DatasetSearchRequest,
  DatasetStatus,
  Readiness,
  SizeBucket,
  TaskInfo,
  Visibility,
} from "../api/types";
import {
  DATASET_STATUS,
  LANGUAGES,
  LICENSES,
  MODALITIES,
  READINESS,
  READINESS_BY_KEY,
  SENSITIVE_VISIBILITY_BY_KEY,
  SIZE_BUCKETS,
  SYNTHETIC_BADGE,
  VISIBILITY,
  labelCoverage,
  toggle,
} from "../vocab";

type SideTab = "main" | "status" | "tasks" | "languages" | "licenses";

const SIDE_TABS: { key: SideTab; label: string }[] = [
  { key: "main", label: "Main" },
  { key: "status", label: "Tình trạng" },
  { key: "tasks", label: "Tasks" },
  { key: "languages", label: "Languages" },
  { key: "licenses", label: "Licenses" },
];

const CATEGORY_COLOR: Record<string, string> = {
  Multimodal: "var(--orange)",
  "Computer Vision": "var(--blue)",
  "Natural Language Processing": "var(--red)",
};

const TASK_ICON: Record<string, IconName> = {
  "object-detection": "bbox",
  "zero-shot-object-detection": "bbox",
  "image-segmentation": "image",
  "image-classification": "image",
  "image-to-image": "image",
  "image-feature-extraction": "image",
  "depth-estimation": "layers",
  "video-classification": "video",
  "image-text-to-text": "spark",
  "visual-question-answering": "camera",
  "visual-document-retrieval": "doc",
  "table-question-answering": "table",
  summarization: "doc",
  "token-classification": "bbox",
  "zero-shot-classification": "spark",
  "zero-shot-image-classification": "bbox",
  "fill-mask": "bbox",
};

interface Filters {
  modalities: string[];
  formats: string[];
  sizeBuckets: SizeBucket[];
  tasks: string[];
  languages: string[];
  readiness: Readiness[];
  status: DatasetStatus | null;
  license: string | null;
  visibility: Visibility | null;
  syntheticOnly: boolean;
}

const EMPTY_FILTERS: Filters = {
  modalities: [],
  formats: [],
  sizeBuckets: [],
  tasks: [],
  languages: [],
  readiness: [],
  status: null,
  license: null,
  visibility: null,
  syntheticOnly: false,
};

function toRequest(filters: Filters, query: string): DatasetSearchRequest {
  // Chỉ gửi field có giá trị: backend coi null là "không lọc", còn mảng rỗng
  // vẫn là một điều kiện nên gửi lên sẽ loại sạch kết quả.
  return {
    query: query.trim() || null,
    modalities: filters.modalities.length ? filters.modalities : null,
    formats: filters.formats.length ? filters.formats : null,
    size_buckets: filters.sizeBuckets.length ? filters.sizeBuckets : null,
    task_categories: filters.tasks.length ? filters.tasks : null,
    languages: filters.languages.length ? filters.languages : null,
    readiness: filters.readiness.length ? filters.readiness : null,
    status: filters.status,
    license: filters.license,
    visibility: filters.visibility,
    is_synthetic: filters.syntheticOnly ? true : null,
    limit: 200,
  } as DatasetSearchRequest;
}

function ReadinessBadge({ dataset }: { dataset: DatasetResponse }) {
  const info = READINESS_BY_KEY.get(dataset.readiness);
  if (!info) return null;
  const coverage = labelCoverage(dataset.n_labeled_assets, dataset.n_assets);
  return (
    <span className="tiny-pill" style={{ borderColor: info.color, color: info.color }}>
      <Icon name={info.icon} color={info.color} />
      {info.label}
      {dataset.n_assets > 0 && dataset.readiness !== "ready" ? ` · ${coverage}%` : ""}
    </span>
  );
}

function SensitivityBadge({ dataset }: { dataset: DatasetResponse }) {
  const info = SENSITIVE_VISIBILITY_BY_KEY.get(dataset.visibility);
  if (!info) return null;
  return (
    <span
      className="tiny-pill"
      title={info.hint}
      style={{ borderColor: info.color, color: info.color }}
    >
      <Icon name={info.icon} color={info.color} />
      {info.label}
    </span>
  );
}

function SyntheticBadge({ dataset }: { dataset: DatasetResponse }) {
  if (!dataset.is_synthetic) return null;
  const info = SYNTHETIC_BADGE;
  return (
    <span
      className="tiny-pill"
      title={info.hint}
      style={{ borderColor: info.color, color: info.color }}
    >
      <Icon name={info.icon} color={info.color} />
      {info.label}
    </span>
  );
}

export default function DatasetListPage() {
  const user = useCurrentUser();
  const [sideTab, setSideTab] = useState<SideTab>("main");
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [query, setQuery] = useState("");
  const [taskQuery, setTaskQuery] = useState("");
  const [datasets, setDatasets] = useState<DatasetResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [tasksError, setTasksError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listTasks()
      .then((response) => {
        setTasks(response);
        setTasksError(null);
      })
      .catch((err) =>
        setTasksError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err)),
      );
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    searchDatasets(toRequest(filters, query))
      .then((response) => {
        if (cancelled) return;
        setDatasets(response.items);
        setTotal(response.total);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [filters, query]);

  // Danh sách format lấy từ chính từ vựng backend, không hardcode ở UI.
  const allFormats = useMemo(() => {
    const seen = new Map<string, string>();
    for (const task of tasks) {
      for (const format of task.formats) seen.set(format.annotation_format, format.label);
    }
    return [...seen.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [tasks]);

  const taskGroups = useMemo(() => {
    const groups = new Map<string, TaskInfo[]>();
    for (const task of tasks) {
      if (!task.label.toLowerCase().includes(taskQuery.toLowerCase())) continue;
      const list = groups.get(task.category) ?? [];
      list.push(task);
      groups.set(task.category, list);
    }
    return [...groups.entries()];
  }, [tasks, taskQuery]);

  const activeCount =
    filters.modalities.length +
    filters.formats.length +
    filters.sizeBuckets.length +
    filters.tasks.length +
    filters.languages.length +
    filters.readiness.length +
    (filters.status ? 1 : 0) +
    (filters.license ? 1 : 0) +
    (filters.visibility ? 1 : 0) +
    (filters.syntheticOnly ? 1 : 0);

  return (
    <div className="hf-scope catalog-page">
      <header className="topbar catalog-topbar">
        <Link className="brand" to="/datasets">
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <div className="spacer" />
        <span className="toplink active">Kho dữ liệu</span>
        <Link className="toplink" to="/datasets/trash">Trash</Link>
        {user?.is_admin && (
          <Link className="toplink" to="/admin/prelabel">Prelabel</Link>
        )}
        {user?.is_admin && (
          <Link className="toplink" to="/admin/users">Users</Link>
        )}
        <Link className="btn primary catalog-create" to="/datasets/new">
          <span aria-hidden="true">+</span> Tạo dataset
        </Link>
        <div className="avatar">DH</div>
      </header>

      <div className="layout catalog-layout">
        <aside className="sidebar catalog-sidebar">
          <div className="filter-heading">
            <div>
              <span>Bộ lọc</span>
              <strong>Tinh chỉnh kết quả</strong>
            </div>
            {activeCount > 0 && <span className="filter-count">{activeCount}</span>}
          </div>
          <div className="side-tabs">
            {SIDE_TABS.map((tab) => (
              <button
                type="button"
                key={tab.key}
                className={`side-tab ${sideTab === tab.key ? "active" : ""}`}
                onClick={() => setSideTab(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {sideTab === "main" && (
            <div className="tab-panel active">
              <section className="section">
                <h3>Modalities</h3>
                <div className="task-grid">
                  {MODALITIES.map((option) => (
                    <button
                      type="button"
                      key={option.key}
                      className={`pill ${filters.modalities.includes(option.key) ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({
                          ...filters,
                          modalities: toggle(filters.modalities, option.key),
                        })
                      }
                    >
                      <Icon name={option.icon} color={option.color} />
                      {option.label}
                    </button>
                  ))}
                </div>
                <p className="empty-hint">Suy ra từ dữ liệu thật, không phải khai báo.</p>
              </section>

              <section className="section">
                <h3>Size (ảnh)</h3>
                <div className="task-grid">
                  {SIZE_BUCKETS.map((bucket) => (
                    <button
                      type="button"
                      key={bucket}
                      className={`pill ${filters.sizeBuckets.includes(bucket) ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({ ...filters, sizeBuckets: toggle(filters.sizeBuckets, bucket) })
                      }
                    >
                      {bucket}
                    </button>
                  ))}
                </div>
              </section>

              <section className="section">
                <h3>Định dạng nhãn</h3>
                <div className="task-grid">
                  {allFormats.map(([key, label]) => (
                    <button
                      type="button"
                      key={key}
                      className={`pill ${filters.formats.includes(key) ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({ ...filters, formats: toggle(filters.formats, key) })
                      }
                      title={label}
                    >
                      <Icon name="json" />
                      {key}
                    </button>
                  ))}
                </div>
              </section>
            </div>
          )}

          {sideTab === "status" && (
            <div className="tab-panel active">
              <section className="section">
                <h3>Tình trạng dữ liệu</h3>
                <div className="task-grid">
                  {READINESS.map((option) => (
                    <button
                      type="button"
                      key={option.key}
                      className={`pill ${filters.readiness.includes(option.key) ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({ ...filters, readiness: toggle(filters.readiness, option.key) })
                      }
                      title={option.hint}
                    >
                      <Icon name={option.icon} color={option.color} />
                      {option.label}
                    </button>
                  ))}
                </div>
                <p className="empty-hint">
                  Bậc thang tính từ dữ liệu: có ảnh chưa → có nhãn chưa → duyệt hết chưa.
                  Không ai đặt tay được.
                </p>
              </section>

              <section className="section">
                <h3>Vòng đời (do người đặt)</h3>
                <div className="task-grid">
                  {DATASET_STATUS.map((option) => (
                    <button
                      type="button"
                      key={option.key}
                      className={`pill ${filters.status === option.key ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({
                          ...filters,
                          status: filters.status === option.key ? null : option.key,
                        })
                      }
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </section>

              <section className="section">
                <h3>Phân loại nhạy cảm</h3>
                <div className="task-grid">
                  {VISIBILITY.map((option) => (
                    <button
                      type="button"
                      key={option.key}
                      className={`pill ${filters.visibility === option.key ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({
                          ...filters,
                          visibility: filters.visibility === option.key ? null : option.key,
                        })
                      }
                    >
                      {option.label}
                    </button>
                  ))}
                  <button
                    type="button"
                    className={`pill ${filters.syntheticOnly ? "selected" : ""}`}
                    onClick={() =>
                      setFilters({ ...filters, syntheticOnly: !filters.syntheticOnly })
                    }
                  >
                    Chỉ synthetic
                  </button>
                </div>
              </section>
            </div>
          )}

          {sideTab === "tasks" && (
            <div className="tab-panel active">
              <label className="search task-search">
                <Icon name="search" />
                <input
                  placeholder="Lọc task theo tên"
                  value={taskQuery}
                  onChange={(event) => setTaskQuery(event.target.value)}
                />
              </label>
              {taskGroups.map(([category, items]) => (
                <section className="section" key={category}>
                  <h3>{category}</h3>
                  <div className="task-grid">
                    {items.map((task) => (
                      <button
                        type="button"
                        key={task.task}
                        className={`pill ${filters.tasks.includes(task.task) ? "selected" : ""}`}
                        onClick={() =>
                          setFilters({ ...filters, tasks: toggle(filters.tasks, task.task) })
                        }
                        title={`Định dạng nhãn: ${task.allowed_formats.join(", ")}`}
                      >
                        <Icon
                          name={TASK_ICON[task.task] ?? "text"}
                          color={CATEGORY_COLOR[category] ?? "var(--blue)"}
                        />
                        {task.label}
                      </button>
                    ))}
                  </div>
                </section>
              ))}
              {tasksError !== null && (
                <p className="empty-hint">Không tải được /v1/tasks: {tasksError}</p>
              )}
            </div>
          )}

          {sideTab === "languages" && (
            <div className="tab-panel active">
              <section className="section">
                <h3>Languages</h3>
                <div className="task-grid">
                  {LANGUAGES.map((option) => (
                    <button
                      type="button"
                      key={option.key}
                      className={`pill ${filters.languages.includes(option.key) ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({ ...filters, languages: toggle(filters.languages, option.key) })
                      }
                    >
                      <Icon name="globe" color="#60a5fa" />
                      {option.label}
                    </button>
                  ))}
                </div>
              </section>
            </div>
          )}

          {sideTab === "licenses" && (
            <div className="tab-panel active">
              <section className="section">
                <h3>Licenses</h3>
                <div className="task-grid">
                  {LICENSES.map((license) => (
                    <button
                      type="button"
                      key={license}
                      className={`pill ${filters.license === license ? "selected" : ""}`}
                      onClick={() =>
                        setFilters({
                          ...filters,
                          license: filters.license === license ? null : license,
                        })
                      }
                    >
                      {license}
                    </button>
                  ))}
                </div>
              </section>
            </div>
          )}
        </aside>

        <main className="main catalog-main">
          <section className="catalog-hero">
            <span className="catalog-eyebrow">Data discovery</span>
            <h1>Khám phá kho dữ liệu</h1>
            <p>Tìm kiếm, đánh giá và chọn bộ dữ liệu phù hợp cho mô hình của bạn.</p>
            <label className="search catalog-search">
              <Icon name="search" />
              <input
                placeholder="Tìm theo tên, slug hoặc chủ sở hữu…"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              {query && (
                <button type="button" onClick={() => setQuery("")} aria-label="Xoá tìm kiếm">
                  ×
                </button>
              )}
            </label>
          </section>

          <div className="meta catalog-toolbar">
            <div className="result-count">
              <strong>{total.toLocaleString()}</strong>
              <span>dataset được tìm thấy</span>
            </div>
            {activeCount > 0 && (
              <button type="button" className="clear-filters" onClick={() => setFilters(EMPTY_FILTERS)}>
                Xoá {activeCount} bộ lọc
              </button>
            )}
            <span className="meta-spacer" />
            {loading && <span className="loading-state"><i /> Đang tải dữ liệu</span>}
          </div>

          {error && <div className="note">Lỗi gọi /v1/datasets/search: {error}</div>}

          <div className="cards catalog-cards">
            {!loading && datasets.length === 0 && !error && (
              <div className="catalog-empty">
                <span><Icon name="search" /></span>
                <strong>Không tìm thấy dataset</strong>
                <p>Thử thay đổi từ khoá hoặc xoá bớt bộ lọc đang chọn.</p>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setFilters(EMPTY_FILTERS);
                    setQuery("");
                  }}
                >
                  Đặt lại bộ lọc
                </button>
              </div>
            )}
            {datasets.map((dataset) => (
              <Link
                key={dataset.dataset_id}
                to={`/datasets/${encodeURIComponent(dataset.dataset_id)}`}
                className="card dataset-card"
              >
                <div className="card-head">
                  <div className="glyph dataset-glyph" style={{ color: "var(--blue)" }}>
                    <Icon name="layers" />
                  </div>
                  <div className="dataset-title-block">
                    <div className="owner">{dataset.owner} · {dataset.visibility}</div>
                    <div className="name">{dataset.pretty_name}</div>
                  </div>
                  <span className="card-arrow" aria-hidden="true">↗</span>
                </div>
                <div className="desc">{dataset.description || "Chưa có mô tả."}</div>
                <div className="tags">
                  <ReadinessBadge dataset={dataset} />
                  <SensitivityBadge dataset={dataset} />
                  <SyntheticBadge dataset={dataset} />
                  {dataset.task_categories.map((task) => (
                    <span className="tag" key={task}>
                      {task}
                    </span>
                  ))}
                  {dataset.tags.map((tag) => (
                    <span className="tag" key={tag}>
                      {tag}
                    </span>
                  ))}
                </div>
                <div className="coverage-row">
                  <span>Độ phủ nhãn</span>
                  <strong>{labelCoverage(dataset.n_labeled_assets, dataset.n_assets)}%</strong>
                  <div>
                    <i style={{ width: `${labelCoverage(dataset.n_labeled_assets, dataset.n_assets)}%` }} />
                  </div>
                </div>
                <div className="dataset-stats">
                  <div><strong>{dataset.n_assets.toLocaleString()}</strong><span>Ảnh</span></div>
                  <div><strong>{dataset.n_annotation_sets}</strong><span>Bộ nhãn</span></div>
                  <div><strong>{dataset.n_frozen_versions}</strong><span>Version</span></div>
                  <time dateTime={dataset.updated_at}>{new Date(dataset.updated_at).toLocaleDateString()}</time>
                </div>
              </Link>
            ))}
          </div>
        </main>
      </div>
    </div>
  );
}
