import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, InputNumber, Select, Drawer, Table, Tag, Tabs } from "antd";
import { CheckCircleOutlined, CloseOutlined, CloudUploadOutlined, DeleteOutlined, FileOutlined, PlayCircleOutlined, PlusOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { createTrainingPlan, getTrainingConnection, getTrainingDefaults, getTrainingGpus, getTrainingPlans, getTrainingRuns, listDatasetVersions, listTasks, searchDatasets, startTraining } from "../api/client";
import type { TrainingDraft, TrainingSource, TrainingPlan, TrainingRun } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import DatasetTabHeader from "../components/DatasetTabHeader";
import TaskIllustration from "../components/TaskIllustration";
import "../components/task-cards.css";
import "../components/management-pages.css";
import TrainingGpuPanel from "./TrainingGpuPanel";
import TrainingMonitor from "./TrainingMonitor";
import TrainingModels from "./TrainingModels";
import ModelRegistry from "./ModelRegistry";
import "./training.css";

const RUN_LABELS = { waiting_data: "Đang tải dữ liệu", starting: "Đang khởi động", training: "Đang train",
  evaluating: "Đang eval", finished: "Hoàn tất", failed: "Lỗi", stopped: "Đã dừng" };
type TrainingItem = { key: string; plan?: TrainingPlan; run?: TrainingRun; date: string };
type TrainingFilter = "all" | "active" | "finished" | "draft" | "attention";

const NEW_DRAFT: TrainingDraft = { name: "", sources: [], recipe: "", task: null, seed: 42, gpu_count: 1,
    layout_prompt: "", kie_prompt: "", publish_to_ivp: false,
    yaml_config: "model: Qwen/Qwen2.5-VL-3B-Instruct\ntuner_type: lora\nlearning_rate: 0.0001\nnum_train_epochs: 1\nper_device_train_batch_size: 1\ngradient_accumulation_steps: 8\n" };

function SourceRow({ value, onChange, onRemove, index, task }: {
  value: TrainingSource; onChange: (next: TrainingSource) => void; onRemove: () => void; index: number; task: string | null;
}) {
  const user = useCurrentUser();
  const datasets = useQuery({ queryKey: ["training", user?.user_id, "datasets", task],
    queryFn: ({ signal }) => searchDatasets({ limit: 200, offset: 0, task_categories: [task!] }, signal),
    enabled: !!task, refetchOnWindowFocus: false });
  const versions = useQuery({ queryKey: ["training", "versions", value.dataset_id],
    queryFn: () => listDatasetVersions(value.dataset_id), enabled: !!value.dataset_id });
  const approved = (versions.data ?? []).filter((item) => item.release_status === "approved");
  const error = datasets.error ?? versions.error;
  return <div className="training-source" data-testid={`training-source-${index}`}>
    <div className="training-source-header"><strong>Nguồn {index + 1}</strong>
      <Button aria-label={`Bỏ nguồn ${index + 1}`} icon={<DeleteOutlined />} onClick={onRemove} /></div>
    <div className="training-source-fields">
      <label>Dataset<Select aria-label={`Dataset ${index + 1}`} data-testid={`training-dataset-${index}`} showSearch optionFilterProp="label"
        value={value.dataset_id || undefined} disabled={!task || !!datasets.error} loading={datasets.isFetching} placeholder={task ? "Chọn dataset phù hợp" : "Chọn loại task trước"}
        notFoundContent={datasets.isFetching ? "Đang tải dataset…" : "Chưa có dataset cho task này"}
        options={(datasets.data?.items ?? []).map((item) => ({ value: item.dataset_id, label: item.pretty_name,
          title: item.pretty_name, 'data-testid': `training-dataset-option-${item.dataset_id}` }))}
        onChange={(dataset_id: string) => onChange({ ...value, dataset_id, version: "" })} /></label>
      <label>Phiên bản đã duyệt<Select aria-label={`Phiên bản ${index + 1}`} data-testid={`training-version-${index}`}
        value={value.version || undefined} disabled={!value.dataset_id} loading={versions.isFetching}
        placeholder="Chọn phiên bản" options={approved.map((item) => ({ value: item.dataset_version, label: `${item.dataset_version} · ${item.member_count.toLocaleString()} ảnh` }))}
        onChange={(version: string) => onChange({ ...value, version })} /></label>
      {([['take_percent', 'Lấy dữ liệu (%)'], ['train', 'Train (%)'], ['val', 'Val (%)'], ['test', 'Test (%)']] as const).map(([key, title]) =>
        <label key={key}>{title}<InputNumber aria-label={`${title} nguồn ${index + 1}`} min={key === "take_percent" ? 1 : 0} max={100} precision={0}
          value={value[key]} onChange={(number) => { if (number !== null) onChange({ ...value, [key]: Number(number) }); }} /></label>)}
    </div>
    {value.train + value.val + value.test !== 100 && <p role="alert" className="training-error">Train + val + test phải bằng 100%.</p>}
    {value.dataset_id && !versions.isPending && !approved.length && !error && <p>Dataset chưa có phiên bản được duyệt để training.</p>}
    {error && <p role="alert" className="training-error">{error.message}</p>}
  </div>;
}

export default function TrainingPage() {
  const user = useCurrentUser();
  const cache = useQueryClient();
  const tasks = useQuery({ queryKey: ["hub", user?.user_id, "tasks"], queryFn: listTasks,
    enabled: !!user?.is_admin, staleTime: Infinity, refetchOnWindowFocus: false, refetchOnReconnect: false });
  const connection = useQuery({ queryKey: ["training", "connection"], queryFn: getTrainingConnection, enabled: !!user?.is_admin, retry: false });
  const gpus = useQuery({ queryKey: ["training", "gpus"], queryFn: getTrainingGpus, enabled: !!user?.is_admin, retry: false,
    refetchInterval: 5000 });
  const plans = useQuery({ queryKey: ["training", "plans"], queryFn: getTrainingPlans, enabled: !!user?.is_admin });
  const defaults = useQuery({ queryKey: ["training", "defaults"], queryFn: getTrainingDefaults, enabled: !!user?.is_admin,
    staleTime: Infinity });
  // Same query as the monitor's run picker: tells each saved plan whether it is training right now.
  const runs = useQuery({ queryKey: ["training", "runs"], queryFn: getTrainingRuns, enabled: !!user?.is_admin, retry: false,
    refetchInterval: (query) => (query.state.data?.some((run) => run.running) ? 10000 : 30000) });
  // The view and the watched run live in the URL, so a reload or a shared link opens the same chart.
  const history = useHistory();
  const params = new URLSearchParams(useLocation().search);
  const watched = params.get("run") ?? undefined;
  const tab = ["models", "registry"].includes(params.get("tab") ?? "") ? params.get("tab")! : "runs";
  const model = params.get("model");
  const tabPath = `/training?tab=${tab}${model ? `&model=${encodeURIComponent(model)}` : ""}`;
  const openRun = (run: string) => history.push(`${tabPath}&run=${encodeURIComponent(run)}`);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<TrainingFilter>("all");
  const [creating, setCreating] = useState(false);
  const [launching, setLaunching] = useState<string | null>(null);
  const [draft, setDraft] = useState<TrainingDraft>(NEW_DRAFT);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const selectedTask = tasks.data?.find((item) => item.task === draft.task);
  if (!user) return <p role="status">Đang tải tài khoản…</p>;
  if (!user.is_admin) return <Alert type="info" message="Training hiện dành cho Admin Hub sử dụng workspace chung." />;
  async function save(): Promise<void> {
    setBusy(true); setError(""); setSaved("");
    try {
      await createTrainingPlan({ ...draft, recipe: selectedTask!.label });
      setCreating(false);
      setSaved("Đã lưu lượt training dưới dạng nháp.");
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  async function launch(planId: string): Promise<void> {
    setLaunching(planId); setError("");
    try {
      const result = await startTraining(planId);
      await Promise.all([cache.invalidateQueries({ queryKey: ["training", "runs"] }),
        cache.invalidateQueries({ queryKey: ["training", "run", result.run] })]);
      openRun(result.run);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setLaunching(null); }
  }
  async function createAndStart(): Promise<void> {
    setBusy(true); setError(""); setSaved("");
    try {
      const plan = await createTrainingPlan({ ...draft, recipe: selectedTask!.label });
      setCreating(false);
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
      await launch(plan.id);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
  }
  function reuse(plan: TrainingPlan): void {
    setDraft({ ...plan.draft, name: `${plan.draft.name} · bản sao` });
    history.replace("/training"); setError(""); setSaved(""); setCreating(true);
  }
  async function readYaml(file: File): Promise<void> {
    setError("");
    if (file.size > 65536) { setError("YAML tối đa 64 KB."); return; }
    try { const content = await file.text(); setDraft((current) => ({ ...current, yaml_config: content })); }
    catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  // Saving a draft does not require GPUs to be available right now.
  const freeCards = gpus.data?.free_count ?? 0;
  const valid = selectedTask && draft.name.trim() && draft.sources.length && draft.sources.every((source) => source.dataset_id && source.version && source.train + source.val + source.test === 100);
  const formHint = ([
    [!!draft.name.trim(), "Đặt tên lượt training để tiếp tục."],
    [!!selectedTask, "Chọn loại task để lọc dataset."],
    [!!draft.sources.length, "Thêm ít nhất một dataset."],
    [!!valid, "Chọn phiên bản và kiểm tra tỷ lệ train / val / test."],
    [!!connection.data, "Cần kết nối máy training để lưu cấu hình."],
  ] as const).find(([ready]) => !ready)?.[1] ?? "Cấu hình sẵn sàng để lưu nháp.";
  const items: TrainingItem[] = [
    ...(runs.data ?? []).map((run) => ({ key: run.name, run,
      plan: plans.data?.find((plan) => plan.id === run.name.split("--")[0]), date: run.updated_at })),
    ...(runs.data ? plans.data ?? [] : []).filter((plan) => !runs.data?.some((run) => run.name === plan.id))
      .map<TrainingItem>((plan) => ({ key: plan.id, plan, date: plan.created_at })),
  ].sort((a, b) => Number(!!b.run?.running) - Number(!!a.run?.running) || Date.parse(b.date) - Date.parse(a.date));
  const visibleItems = items.filter((item) => {
    const matchesSearch = [item.key, item.plan?.draft.name, item.run?.plan_name, item.plan?.config.model,
      item.plan?.draft.base_model].some((value) => value?.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
    const matchesFilter = filter === "all" || (filter === "active" && item.run?.running)
      || (filter === "finished" && item.run?.phase === "finished") || (filter === "draft" && !item.run)
      || (filter === "attention" && ["failed", "stopped"].includes(item.run?.phase ?? ""));
    return matchesSearch && matchesFilter;
  });
  return <main className="hub-management-page training-page training-workspace" data-testid="training-page">
    <DatasetTabHeader title="Training" description="Quản lý lượt chạy, đánh giá model và phát hành lên IVP."
      actions={<><Button icon={<ReloadOutlined />} data-testid="training-refresh" onClick={() => { void connection.refetch(); void gpus.refetch(); void plans.refetch(); void runs.refetch(); }}>Làm mới</Button>
        <Button type="primary" icon={<PlusOutlined />} data-testid="training-create" onClick={() => {
          setDraft(NEW_DRAFT);
          setError(""); setSaved(""); setCreating(true);
        }}>Tạo lượt training</Button></>} />
    <Tabs className="training-tabs" activeKey={tab} onChange={(next) => history.push(`/training?tab=${next}`)} items={[
      { key: "runs", label: <span data-testid="training-tab-runs">Lượt training</span> },
      { key: "models", label: <span data-testid="training-tab-models">Model & Eval</span> },
      { key: "registry", label: <span data-testid="training-tab-registry">Version IVP</span> },
    ]} />
    {tab === "runs" && <div className="training-overview" data-testid="training-overview">
      <div><span className="training-overview-icon"><PlayCircleOutlined aria-hidden="true" /></span><div><span>Đang chạy</span><strong>{runs.data ? runs.data.filter((run) => run.running).length : "—"}</strong></div></div>
      <div><span className="training-overview-icon"><CheckCircleOutlined aria-hidden="true" /></span><div><span>Hoàn tất</span><strong>{runs.data ? runs.data.filter((run) => run.phase === "finished").length : "—"}</strong></div></div>
      <div><span className="training-overview-icon"><FileOutlined aria-hidden="true" /></span><div><span>Bản nháp</span><strong>{runs.data && plans.data ? items.filter((item) => !item.run).length : "—"}</strong></div></div>
    </div>}
    <TrainingGpuPanel connection={connection} gpus={gpus} />
    {error && !creating && <Alert type="error" showIcon message={error} description="Nếu lượt training đã được lưu, bạn có thể bấm Bắt đầu tại dòng đó để thử lại." />}
    {saved && <Alert type="success" showIcon message={saved} />}
    {(plans.error || runs.error) && <Alert type="error" showIcon message={plans.error?.message ?? runs.error?.message} />}
    {tab === "models" && (runs.isPending ? <p role="status">Đang đọc model từ máy training…</p>
      : <TrainingModels runs={runs.data ?? []} plans={plans.data ?? []} onOpen={openRun} />)}
    {tab === "registry" && <ModelRegistry />}
    {tab === "runs" && <>
    <section className="training-card" data-testid="training-list"><div className="training-list-heading"><div><h3>Lượt chạy</h3><p>Theo dõi tiến độ hoặc dùng lại cấu hình đã lưu.</p></div><span>{visibleItems.length}/{items.length} lượt</span></div>
      <div className="training-list-toolbar">
        <Input aria-label="Tìm lượt training" data-testid="training-search" prefix={<SearchOutlined aria-hidden="true" />} allowClear
          value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Tìm tên lượt chạy, model…" />
        <Select<TrainingFilter> aria-label="Lọc trạng thái training" data-testid="training-filter" value={filter} onChange={setFilter}
          options={([['all', 'Tất cả trạng thái'], ['active', 'Đang chạy'], ['finished', 'Hoàn tất'], ['draft', 'Bản nháp'], ['attention', 'Lỗi / đã dừng']] as const)
            .map(([value, label]) => ({ value, label, 'data-testid': `training-filter-option-${value}` }))} />
      </div>
      <Table<TrainingItem> rowKey="key" dataSource={visibleItems} loading={plans.isPending || runs.isPending}
        scroll={{ x: 760 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
        locale={{ emptyText: items.length ? "Không có lượt chạy phù hợp bộ lọc." : "Chưa có lượt training. Tạo lượt mới để bắt đầu." }}
        columns={[
          { title: "Lượt training", key: "name", width: 260, render: (_, item) => <div className="training-list-name"><strong>{item.plan?.draft.name ?? item.run?.plan_name ?? item.key}</strong>
            {item.plan?.draft.task && <small>{tasks.data?.find((task) => task.task === item.plan!.draft.task)?.label}</small>}</div> },
          { title: "Model", key: "model", width: 220, ellipsis: true, render: (_, item) => item.plan?.draft.base_model || item.plan?.config.model || "—" },
          { title: "Trạng thái", key: "state", width: 150, render: (_, item) => <Tag color={item.run?.running ? "processing" : item.run?.phase === "finished" ? "success" : item.run?.phase === "failed" ? "error" : "default"}>
            {item.run ? RUN_LABELS[item.run.phase] : "Nháp"}</Tag> },
          { title: "Thời gian", key: "date", width: 180, render: (_, item) => new Date(item.date).toLocaleString("vi-VN") },
          { title: "", key: "actions", width: 240, render: (_, item) => <div className="training-list-actions">
            {item.run ? <Button data-testid={`training-open-${item.key}`} onClick={() => openRun(item.key)}>Xem chi tiết</Button>
              : <Button type="primary" data-testid={`training-train-${item.key}`} loading={launching === item.key} disabled={!!launching}
                onClick={() => void launch(item.key)}>Bắt đầu</Button>}
            {item.plan && <Button data-testid={`training-reuse-${item.key}`} onClick={() => reuse(item.plan!)}>{item.run ? "Chạy lại" : "Tạo bản sao"}</Button>}
          </div> },
        ]} />
    </section>
    </>}
    <Drawer rootClassName="dataset-hub-page" closeIcon={<CloseOutlined data-testid="training-detail-close" />} title="Chi tiết lượt training" width="min(1120px, 100vw)" open={!!watched}
      onClose={() => history.push(tabPath)} destroyOnClose>
      {watched && <TrainingMonitor selected={watched} />}
    </Drawer>
    <Drawer rootClassName="dataset-hub-page training-session-drawer" closeIcon={<CloseOutlined data-testid="training-form-close" />} title="Tạo lượt training" width="min(1160px, 100vw)" open={creating} onClose={() => { if (!busy) setCreating(false); }}
      maskClosable={!busy} closable={!busy} destroyOnClose footer={<div className="training-form-actions">
        <span className="training-form-status" data-testid="training-form-status" role="status">{valid && connection.data && <CheckCircleOutlined aria-hidden="true" />}{formHint}</span>
        <Button data-testid="training-save" loading={busy} disabled={!valid || !connection.data} onClick={() => void save()}>Lưu nháp</Button>
        <Button type="primary" icon={<PlayCircleOutlined />} data-testid="training-start" loading={busy} disabled={!valid || !connection.data || !gpus.data || !!gpus.error || freeCards < draft.gpu_count || !!launching}
          onClick={() => void createAndStart()}>Bắt đầu training</Button>
      </div>}>
    <div className="training-page training-form">
      <div className="training-session-intro"><h2>Thiết lập lượt training</h2><p>Chọn task, ghép dữ liệu đã duyệt và cấu hình model trước khi chạy.</p></div>
      <div className="training-session-layout">
      <div className="training-session-main">
      <section className="training-form-section" aria-labelledby="training-data-heading">
      <div className="training-section-heading"><span>01</span><div><h3 id="training-data-heading">Bài toán & dữ liệu</h3><p>Dataset được lọc theo task bạn chọn.</p></div></div>
        <label htmlFor="training-session-name">Tên lượt training<Input id="training-session-name" data-testid="training-name" value={draft.name} maxLength={160}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder="Ví dụ: KIE hóa đơn · thử nghiệm 1" /></label>
      <label htmlFor="training-session-task">Loại task<Select id="training-session-task" aria-label="Loại task training" data-testid="training-task" showSearch optionFilterProp="label"
        value={draft.task ?? undefined} placeholder="Chọn loại task để lọc dataset" loading={tasks.isFetching}
        disabled={busy || !!tasks.error} options={[...new Set(tasks.data?.map((item) => item.category))].map((category) => ({
          label: category, options: tasks.data!.filter((item) => item.category === category).map((item) => ({
            value: item.task, label: item.label, 'data-testid': `training-task-option-${item.task}`,
          })),
        }))} onChange={(task: string) => setDraft({ ...draft, task,
          recipe: tasks.data!.find((item) => item.task === task)!.label,
          sources: draft.sources.map((source) => ({ ...source, dataset_id: "", version: "" })) })} /></label>
      {tasks.error && <Alert type="error" message={tasks.error.message}
        action={<Button onClick={() => void tasks.refetch()}>Tải lại bài toán</Button>} />}
      {selectedTask ? <div className="training-task-preview" data-testid="training-task-preview">
        <TaskIllustration task={selectedTask.task} /><div><strong>{selectedTask.label}</strong>
          <p className="training-hint">{selectedTask.annotation_contract.description}</p></div>
      </div> : <p className="training-hint">Chọn task trước khi thêm dataset. Đổi task sẽ bỏ dataset và phiên bản đang chọn.</p>}
      {draft.sources.length === 0 && <p className="training-empty-source">Thêm dataset và chọn phiên bản để chia tập train, val, test.</p>}
      {draft.sources.map((source, index) => <SourceRow key={index} index={index} value={source} task={draft.task ?? null}
        onChange={(next) => setDraft({ ...draft, sources: draft.sources.map((item, i) => i === index ? next : item) })}
        onRemove={() => setDraft({ ...draft, sources: draft.sources.filter((_, i) => i !== index) })} />)}
      <Button data-testid="training-add-source" icon={<PlusOutlined />} disabled={!selectedTask || draft.sources.length >= 30} onClick={() => setDraft({ ...draft,
        sources: [...draft.sources, { dataset_id: "", version: "", take_percent: 100, train: 80, val: 10, test: 10 }] })}>Thêm dataset</Button>
      <p className="training-hint">Các trang cùng tài liệu luôn ở cùng một tập. Tỷ lệ train / val / test áp dụng trên phần dữ liệu được chọn.</p>
      </section>
      <section className="training-form-section" aria-labelledby="training-model-heading">
      <div className="training-section-heading"><span>02</span><div><h3 id="training-model-heading">Model & đầu ra</h3><p>Chọn model gốc và nơi lưu phiên bản sau training.</p></div></div>
      <Checkbox data-testid="training-auto-publish" checked={draft.publish_to_ivp ?? false} disabled={busy}
        onChange={(event) => setDraft({ ...draft, publish_to_ivp: event.target.checked })}>Tự upload IVP sau training</Checkbox>
      {draft.publish_to_ivp ? <label className="training-yaml" htmlFor="training-model-repository">Repository trên IVP
        <Input id="training-model-repository" data-testid="training-model-repository" value={draft.model_repository ?? ""}
          placeholder="username/model-name" onChange={(event) => setDraft({ ...draft, model_repository: event.target.value })} />
      </label> : <p className="training-hint">Upload thủ công trong Model & Eval.</p>}
      <label className="training-yaml">Model gốc trên server
        <Input aria-label="Model gốc" data-testid="training-base-model" value={draft.base_model ?? ""}
          placeholder="/home/jovyan/models/Qwen3.5-0.8B"
          onChange={(event) => setDraft({ ...draft, base_model: event.target.value })} />
      </label>
      <p className="training-hint">Đường dẫn model trên máy training hoặc model ID. Để trống để dùng model trong YAML.</p>
      <details className="training-advanced" data-testid="training-advanced-yaml">
      <summary data-testid="training-yaml-toggle">Cấu hình MS-Swift <span>YAML nâng cao</span></summary>
      <div className="training-yaml">
        <div className="training-yaml-header"><label htmlFor="training-yaml-editor">Cấu hình MS-Swift</label>
        <label className="training-upload">Tải YAML lên<input data-testid="training-yaml-file" type="file" accept=".yaml,.yml" onChange={(event) => { const file = event.target.files?.[0]; if (file) void readYaml(file); }} /></label></div>
        <Input.TextArea id="training-yaml-editor" data-testid="training-yaml" value={draft.yaml_config} rows={9} maxLength={65536}
          onChange={(event) => setDraft({ ...draft, yaml_config: event.target.value })} />
      </div>
      <p className="training-hint">YAML khai báo model và tham số học. Dataset, đường dẫn đầu ra và cách chia dữ liệu do Hub quản lý.</p>
      </details>
      <details className="training-prompts training-advanced" open={!!(draft.layout_prompt || draft.kie_prompt)}>
        <summary>Prompt cho mẫu train <span>Tuỳ chọn</span></summary>
        <div className="training-prompt-fields">
        <p className="training-hint">Để trống thì dùng câu mặc định (hiện mờ trong ô). Mẫu QA luôn dùng câu hỏi có sẵn trong nhãn.</p>
        <label>Layout · vùng và bbox<Input.TextArea data-testid="training-layout-prompt" rows={3} maxLength={4000}
          value={draft.layout_prompt} placeholder={defaults.data?.layout_prompt}
          onChange={(event) => setDraft({ ...draft, layout_prompt: event.target.value })} /></label>
        <label>KIE · trích xuất trường<Input.TextArea data-testid="training-kie-prompt" rows={3} maxLength={4000}
          value={draft.kie_prompt} placeholder={defaults.data?.kie_prompt}
          onChange={(event) => setDraft({ ...draft, kie_prompt: event.target.value })} /></label>
        <p className="training-hint"><code>{"{keys}"}</code> được thay bằng tên các trường có trên trang.</p>
        </div>
      </details>
      </section>
      </div>
      <aside className="training-session-aside">
      <section className="training-form-section" aria-labelledby="training-settings-heading">
        <div className="training-section-heading"><span>03</span><h3 id="training-settings-heading">Tham số</h3></div>
        <div className="training-details">
          <label>Seed<InputNumber aria-label="Seed" data-testid="training-seed" min={0} max={2147483647} precision={0} value={draft.seed}
            onChange={(seed) => { if (seed !== null) setDraft({ ...draft, seed: Number(seed) }); }} /></label>
          <label>Số GPU<InputNumber aria-label="Số GPU" data-testid="training-gpu-count" min={1} max={8} precision={0} value={draft.gpu_count}
            onChange={(count) => { if (count !== null) setDraft({ ...draft, gpu_count: Number(count) }); }} /></label>
        </div>
        <p className="training-hint">{gpus.data ? `${freeCards}/${gpus.data.gpus.length} GPU trống` : "Đang đọc GPU…"}</p>
        {gpus.error && <p role="alert" className="training-error">{gpus.error.message}</p>}
        {gpus.data && draft.gpu_count > freeCards && <p role="alert" className="training-error">Thiếu GPU. Có thể lưu nháp.</p>}
        <label>Eval token<InputNumber title="Số token tối đa sinh cho mỗi mẫu eval" data-testid="training-eval-max-tokens" min={1} max={4096} precision={0}
          value={draft.evaluation_max_new_tokens ?? 1024} onChange={(value) => {
            if (value !== null) setDraft((current) => ({ ...current, evaluation_max_new_tokens: value }));
          }} /></label>
      </section>
      <section className="training-form-section training-session-summary" data-testid="training-session-summary" aria-labelledby="training-summary-heading">
        <h3 id="training-summary-heading">Tóm tắt</h3>
        <dl><div><dt>Task</dt><dd data-testid="training-summary-task">{selectedTask?.label ?? "Chưa chọn"}</dd></div>
          <div><dt>Dataset</dt><dd>{draft.sources.length} nguồn</dd></div>
          <div><dt>Version</dt><dd>{draft.sources.filter((source) => source.version).length}/{draft.sources.length}</dd></div>
          <div><dt>GPU</dt><dd>{draft.gpu_count} card</dd></div>
        </dl>
        <div className="training-session-flow"><CloudUploadOutlined aria-hidden="true" /><strong>{draft.publish_to_ivp ? "Train → Eval → IVP" : "Train → Eval"}</strong></div>
      </section>
      </aside>
      </div>
      {error && <Alert type="error" showIcon message={error} />}
    </div>
    </Drawer>
  </main>;
}
