import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useQuery } from "@tanstack/react-query";
import { AppstoreOutlined, BarsOutlined } from "@ant-design/icons";
import { Button } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useCurrentUser } from "../api/useCurrentUser";
import "../components/hf/hf-list.css";
import "./catalog-scrollcraft.css";
import { Icon, type IconName } from "../components/hf/icons";
import DatasetList, { DatasetListSkeleton } from "../components/hf/DatasetList";
import DatasetCards, { DatasetCardsSkeleton } from "../components/hf/DatasetCards";
import FilterSidebar, { type FilterGroup } from "../components/hf/FilterSidebar";
import { getDatasetOwners, listTasks, searchDatasets } from "../api/client";
import type {
  DatasetSearchRequest,
  DatasetStatus,
  Readiness,
  SizeBucket,
  Visibility,
} from "../api/types";
import {
  DATASET_STATUS,
  LANGUAGES,
  LICENSES,
  MODALITIES,
  READINESS,
  SIZE_BUCKETS,
  VISIBILITY,
  toggle,
} from "../vocab";

const CATEGORY_COLOR: Record<string, string> = {
  Multimodal: "var(--orange)",
  "Computer Vision": "var(--blue)",
  "Natural Language Processing": "var(--red)",
};

const TASK_ICON: Record<string, IconName> = {
  "key-information-extraction": "doc",
  "text-recognition": "text",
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

const PRIMARY_TASK_LABELS: Record<string, string> = {
  "key-information-extraction": "KIE",
  "object-detection": translate("Detection"),
  "text-recognition": "OCR",
  "visual-question-answering": translate("QA / VQA"),
  "image-text-to-text": translate("Image-to-Text"),
  "image-segmentation": translate("Segmentation"),
};

interface Filters {
  owners: string[];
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
  owners: [],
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
    owner_ids: filters.owners.length ? filters.owners : null,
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

export default function DatasetListPage(): React.JSX.Element {
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [query, setQuery] = useState("");
  const [view, setView] = useState<"cards" | "table">("cards");
  const user = useCurrentUser();
  const [debouncedQuery, setDebouncedQuery] = useState(query);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(query), 300);
    return () => window.clearTimeout(timer);
  }, [query]);
  const tasksQuery = useQuery({
    queryKey: ["hub", user?.user_id, "tasks"],
    queryFn: () => listTasks(),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const request = toRequest(filters, debouncedQuery);
  const ownersQuery = useQuery({
    queryKey: ["hub", user?.user_id, "catalog-owners"],
    queryFn: getDatasetOwners,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const datasetsQuery = useQuery({
    queryKey: ["hub", user?.user_id, "catalog", request],
    queryFn: ({ signal }) => searchDatasets(request, signal),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchOnMount: "always",
    placeholderData: (previous) => previous,
  });
  const datasets = datasetsQuery.data?.items ?? [];
  const total = datasetsQuery.data?.total ?? 0;
  const tasks = tasksQuery.data ?? [];
  const primaryTasks = Object.keys(PRIMARY_TASK_LABELS);
  const sortedTasks = [
    ...primaryTasks.flatMap((task) => tasks.filter((entry) => entry.task === task)),
    ...tasks.filter((entry) => !primaryTasks.includes(entry.task)),
  ];
  const tasksError = tasksQuery.error?.message;
  const error = datasetsQuery.error?.message;
  const loading = datasetsQuery.isFetching;

  // Danh sách format lấy từ chính từ vựng backend, không hardcode ở UI.
  const allFormats = useMemo(() => {
    const seen = new Map<string, string>();
    for (const task of tasks) {
      for (const format of task.formats) seen.set(format.annotation_format, format.label);
    }
    return [...seen.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [tasks]);

  const activeCount =
    filters.owners.length +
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

  // Ánh xạ task -> category để popover Tasks chia mục; danh sách task lấy
  // từ backend nên không hardcode được ở đây.
  const taskCategory = useMemo(() => {
    const map: Record<string, string> = {};
    for (const t of tasks) map[t.task] = t.category;
    return map;
  }, [tasks]);

  const filterGroups: FilterGroup[] = [
    {
      id: "tasks",
      label: translate("Loại task"),
      mode: "multi",
      searchable: true,
      groupBy: taskCategory,
      selected: filters.tasks,
      onToggle: (k) => setFilters({ ...filters, tasks: toggle(filters.tasks, k) }),
      options: sortedTasks.map((t) => ({
        key: t.task,
        label: PRIMARY_TASK_LABELS[t.task] ?? t.label,
        icon: TASK_ICON[t.task] ?? "text",
        color: CATEGORY_COLOR[t.category] ?? "var(--blue)",
        hint: formatMessage("{0} · Định dạng nhãn: {1}", [String(t.label), String(t.allowed_formats.join(", "))]),
      })),
      hint: tasksError ? formatMessage("Không tải được /v1/tasks: {0}", [String(tasksError)]) : translate("Bài toán đã khai báo hoặc task của bộ nhãn đã nộp."),
    },
    {
      id: "owners",
      label: translate("User · Chủ sở hữu"),
      mode: "multi",
      searchable: true,
      selected: filters.owners,
      onToggle: (key) => setFilters((current) => ({ ...current, owners: toggle(current.owners, key) })),
      options: (ownersQuery.data ?? []).map((owner) => ({ key: owner.user_id, label: owner.display_name })),
    },
    {
      id: "modalities",
      label: translate("Kiểu dữ liệu"),
      mode: "multi",
      selected: filters.modalities,
      onToggle: (k) => setFilters({ ...filters, modalities: toggle(filters.modalities, k) }),
      options: MODALITIES.map((o) => ({
        key: o.key, label: o.label, icon: o.icon, color: o.color,
      })),
      hint: translate("Suy ra từ dữ liệu thật, không phải khai báo."),
    },
    {
      id: "readiness",
      label: translate("Tình trạng"),
      mode: "multi",
      selected: filters.readiness,
      onToggle: (k) => setFilters({ ...filters, readiness: toggle(filters.readiness, k as Readiness) }),
      options: READINESS.map((o) => ({
        key: o.key,
        label: o.label,
        icon: o.icon,
        color: o.color,
        hint: o.hint,
      })),
      hint: translate("Bậc thang tính từ dữ liệu: có ảnh chưa → có nhãn chưa → duyệt hết chưa."),
    },
    {
      id: "size",
      label: translate("Kích thước"),
      mode: "multi",
      selected: filters.sizeBuckets,
      onToggle: (k) => setFilters({ ...filters, sizeBuckets: toggle(filters.sizeBuckets, k as SizeBucket) }),
      options: SIZE_BUCKETS.map((b) => ({ key: b, label: b })),
    },
    {
      id: "formats",
      label: translate("Định dạng nhãn"),
      mode: "multi",
      selected: filters.formats,
      onToggle: (k) => setFilters({ ...filters, formats: toggle(filters.formats, k) }),
      options: allFormats.map(([key, label]) => ({
        key, label: key, icon: "json", hint: label,
      })),
    },
    {
      id: "status",
      label: translate("Vòng đời"),
      mode: "single",
      selected: filters.status ? [filters.status] : [],
      onToggle: (k) => setFilters({ ...filters, status: filters.status === k ? null : (k as DatasetStatus) }),
      options: DATASET_STATUS.map((o) => ({ key: o.key, label: o.label })),
    },
    {
      // "Chỉ synthetic" là cờ boolean riêng nhưng người dùng nghĩ về nó cùng
      // nhóm phân loại nhạy cảm, nên gộp chung một menu thay vì tách nút lẻ.
      id: "visibility",
      label: translate("Nhạy cảm"),
      mode: "multi",
      selected: [
        ...(filters.visibility ? [filters.visibility] : []),
        ...(filters.syntheticOnly ? ["__synthetic"] : []),
      ],
      onToggle: (k) => {
        if (k === "__synthetic") {
          setFilters({ ...filters, syntheticOnly: !filters.syntheticOnly });
          return;
        }
        setFilters({ ...filters, visibility: filters.visibility === k ? null : (k as Visibility) });
      },
      options: [
        ...VISIBILITY.map((o) => ({ key: o.key, label: o.label })),
        { key: "__synthetic", label: translate("Chỉ synthetic") },
      ],
    },
    {
      id: "languages",
      label: translate("Ngôn ngữ"),
      mode: "multi",
      selected: filters.languages,
      onToggle: (k) => setFilters({ ...filters, languages: toggle(filters.languages, k) }),
      options: LANGUAGES.map((o) => ({
        key: o.key, label: o.label, icon: "globe", color: "#60a5fa",
      })),
    },
    {
      id: "license",
      label: translate("License"),
      mode: "single",
      selected: filters.license ? [filters.license] : [],
      onToggle: (k) => setFilters({ ...filters, license: filters.license === k ? null : k }),
      options: LICENSES.map((l) => ({ key: l, label: l })),
    },
  ];

  return (
    <>

      <div className="catalog-layout">
        {/* Bố cục hai cột kiểu HF: nhóm bộ lọc ở cột trái, danh sách bên
            phải. Sidebar dựng bằng chính filterGroups đang có, nên không
            phải khai báo lại bộ lọc lần thứ hai. */}
        <FilterSidebar
          groups={filterGroups}
          activeCount={activeCount}
          onClear={() => setFilters(EMPTY_FILTERS)}
        />

        <main className="main catalog-main">
          <header className="catalog-hero" data-testid="catalog-heading">
            <h1>{translate("Kho dữ liệu")}<span className="catalog-total">{total.toLocaleString(intlLocale)}</span>
            </h1>
            <div className="catalog-toolbar"><label className="search catalog-search">
              <Icon name="search" />
              <input
                data-testid="catalog-search"
                aria-label={translate("Tìm dataset")}
                placeholder={translate("Tìm theo tên, slug hoặc chủ sở hữu…")}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              {query && (
                <button type="button" onClick={() => setQuery("")} aria-label={translate("Xoá tìm kiếm")}>
                  ×
                </button>
              )}
            </label>
            <div className="catalog-view-switch" role="group" aria-label={translate("Cách hiển thị dataset")}>
              <Button data-testid="catalog-view-cards" icon={<AppstoreOutlined />} type={view === "cards" ? "primary" : "default"} aria-pressed={view === "cards"} onClick={() => setView("cards")}>{translate("Card")}</Button>
              <Button data-testid="catalog-view-table" icon={<BarsOutlined />} type={view === "table" ? "primary" : "default"} aria-pressed={view === "table"} onClick={() => setView("table")}>{translate("Bảng")}</Button>
            </div>
            </div>
          </header>

          {error && <div className="note">{`${translate("Lỗi gọi /v1/datasets/search:")} `}{error}</div>}
          {tasksError && <div className="note" role="alert">{`${translate("Không tải được loại task để lọc:")} `}{tasksError}</div>}
          {ownersQuery.error && <div className="note" role="alert">{`${translate("Không tải được User để lọc:")} `}{ownersQuery.error.message}</div>}

          <div className="cards catalog-cards">
            {/* Ba trạng thái loại trừ nhau. Trước đây bảng vẫn được vẽ
                khi rỗng nên người dùng thấy header cột lơ lửng dưới thông
                báo "không tìm thấy". */}
            {loading && datasets.length === 0 ? (
              view === "cards" ? <DatasetCardsSkeleton /> : <DatasetListSkeleton />
            ) : datasets.length === 0 && !error ? (
              <div className="catalog-empty">
                <span><Icon name="search" /></span>
                <strong>{translate("Không tìm thấy dataset")}</strong>
                <p>{translate("Thử thay đổi từ khoá hoặc xoá bớt bộ lọc đang chọn.")}</p>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setFilters(EMPTY_FILTERS);
                    setQuery("");
                  }}
                >{translate("Đặt lại bộ lọc")}</button>
              </div>
            ) : (
              view === "cards" ? <DatasetCards datasets={datasets} /> : <DatasetList datasets={datasets} />
            )}
          </div>

        </main>
      </div>
    </>
  );
}
