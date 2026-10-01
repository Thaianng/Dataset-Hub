import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, AutoComplete, Button, Input, InputNumber, Select, Drawer, Table, Tag, Tabs } from "antd";
import { CloseOutlined, DeleteOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { createTrainingPlan, getTrainingConnection, getTrainingDefaults, getTrainingGpus, getTrainingPlans, getTrainingRuns, listDatasetVersions, searchDatasets, startTraining } from "../api/client";
import type { TrainingDraft, TrainingSource, TrainingPlan, TrainingRun } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import TrainingGpuPanel from "./TrainingGpuPanel";
import TrainingMonitor from "./TrainingMonitor";
import TrainingModels from "./TrainingModels";
import "./training.css";

// Only suggestions: the user may type any task name.
const RUN_LABELS = { waiting_data: "Đang tải dữ liệu", starting: "Đang khởi động", training: "Đang train",
  evaluating: "Đang eval", finished: "Hoàn tất", failed: "Lỗi", stopped: "Đã dừng" };
type TrainingItem = { key: string; plan?: TrainingPlan; run?: TrainingRun; date: string };

const RECIPE_SUGGESTIONS = ["KIE · Key–value", "QA · Hỏi đáp", "Bảng · HTML"];

const NEW_DRAFT: TrainingDraft = { name: "", sources: [], recipe: "", seed: 42, gpu_count: 1,
    layout_prompt: "", kie_prompt: "",
    yaml_config: "model: Qwen/Qwen2.5-VL-3B-Instruct\ntuner_type: lora\nlearning_rate: 0.0001\nnum_train_epochs: 1\nper_device_train_batch_size: 1\ngradient_accumulation_steps: 8\n" };

function SourceRow({ value, onChange, onRemove, index }: {
  value: TrainingSource; onChange: (next: TrainingSource) => void; onRemove: () => void; index: number;
}) {
  const datasets = useQuery({ queryKey: ["training", "datasets"], queryFn: ({ signal }) => searchDatasets({ limit: 200, offset: 0 }, signal) });
  const versions = useQuery({ queryKey: ["training", "versions", value.dataset_id],
    queryFn: () => listDatasetVersions(value.dataset_id), enabled: !!value.dataset_id });
  const approved = (versions.data ?? []).filter((item) => item.release_status === "approved");
  const error = datasets.error ?? versions.error;
  return <div className="training-source" data-testid={`training-source-${index}`}>
    <div className="training-source-header"><strong>Nguồn {index + 1}</strong>
      <Button aria-label={`Bỏ nguồn ${index + 1}`} icon={<DeleteOutlined />} onClick={onRemove} /></div>
    <div className="training-source-fields">
      <label>Dataset<Select aria-label={`Dataset ${index + 1}`} data-testid={`training-dataset-${index}`} showSearch optionFilterProp="label"
        value={value.dataset_id || undefined} loading={datasets.isPending} placeholder="Chọn dataset"
        options={(datasets.data?.items ?? []).map((item) => ({ value: item.dataset_id, label: item.pretty_name }))}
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
  const tab = params.get("tab") === "models" ? "models" : "runs";
  const openRun = (run: string) => history.push(`/training?tab=${tab}&run=${encodeURIComponent(run)}`);
  const [creating, setCreating] = useState(false);
  const [launching, setLaunching] = useState<string | null>(null);
  const [draft, setDraft] = useState<TrainingDraft>(NEW_DRAFT);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  if (!user) return <p role="status">Đang tải tài khoản…</p>;
  if (!user.is_admin) return <Alert type="info" message="Training hiện dành cho Admin Hub sử dụng workspace chung." />;
  async function save(): Promise<void> {
    setBusy(true); setError(""); setSaved("");
    try {
      await createTrainingPlan(draft);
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
      const plan = await createTrainingPlan(draft);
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
  const valid = draft.name.trim() && draft.recipe.trim() && draft.sources.length && draft.sources.every((source) => source.dataset_id && source.version && source.train + source.val + source.test === 100);
  const items: TrainingItem[] = [
    ...(runs.data ?? []).map((run) => ({ key: run.name, run,
      plan: plans.data?.find((plan) => plan.id === run.name.split("--")[0]), date: run.updated_at })),
    ...(runs.data ? plans.data ?? [] : []).filter((plan) => !runs.data?.some((run) => run.name === plan.id))
      .map<TrainingItem>((plan) => ({ key: plan.id, plan, date: plan.created_at })),
  ].sort((a, b) => Number(!!b.run?.running) - Number(!!a.run?.running) || Date.parse(b.date) - Date.parse(a.date));
  return <main className="hub-management-page training-page" data-testid="training-page">
    <DatasetTabHeader title="Training" description="Tạo lượt training, theo dõi tiến trình và xem lại kết quả."
      actions={<><Button icon={<ReloadOutlined />} onClick={() => { void connection.refetch(); void gpus.refetch(); void plans.refetch(); void runs.refetch(); }}>Làm mới</Button>
        <Button type="primary" icon={<PlusOutlined />} data-testid="training-create" onClick={() => {
          setDraft(NEW_DRAFT);
          setError(""); setSaved(""); setCreating(true);
        }}>Tạo lượt training</Button></>} />
    <TrainingGpuPanel connection={connection} gpus={gpus} />
    {error && !creating && <Alert type="error" showIcon message={error} description="Nếu lượt training đã được lưu, bạn có thể bấm Bắt đầu tại dòng đó để thử lại." />}
    {saved && <Alert type="success" showIcon message={saved} />}
    <Tabs activeKey={tab} onChange={(next) => history.push(`/training?tab=${next}`)} items={[
      { key: "runs", label: <span data-testid="training-tab-runs">Training</span> },
      { key: "models", label: <span data-testid="training-tab-models">Model & Eval</span> },
    ]} />
    {tab === "models" ? <TrainingModels runs={runs.data ?? []} plans={plans.data ?? []} onOpen={openRun} /> : <>
    <section className="training-card" data-testid="training-list"><h3>Các lần training</h3>
      {(plans.error || runs.error) && <Alert type="error" message={plans.error?.message ?? runs.error?.message} />}
      <Table<TrainingItem> rowKey="key" dataSource={items} loading={plans.isPending || runs.isPending}
        scroll={{ x: 850 }} pagination={{ pageSize: 10, hideOnSinglePage: true }} locale={{ emptyText: "Chưa có lượt training. Bấm Tạo lượt training để bắt đầu." }}
        columns={[
          { title: "Lượt training", key: "name", width: 260, render: (_, item) => <strong>{item.plan?.draft.name ?? item.run?.plan_name ?? item.key}</strong> },
          { title: "Model", key: "model", width: 220, ellipsis: true, render: (_, item) => item.plan?.draft.base_model || item.plan?.config.model || "—" },
          { title: "GPU", key: "gpu", width: 70, render: (_, item) => item.plan?.draft.gpu_count ?? "—" },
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
      onClose={() => history.push(`/training?tab=${tab}`)} destroyOnClose>
      {watched && <TrainingMonitor selected={watched} />}
    </Drawer>
    <Drawer rootClassName="dataset-hub-page" closeIcon={<CloseOutlined data-testid="training-form-close" />} title="Tạo lượt training" width="min(1000px, 100vw)" open={creating} onClose={() => { if (!busy) setCreating(false); }}
      maskClosable={!busy} closable={!busy} destroyOnClose footer={<div className="training-form-actions">
        <Button data-testid="training-save" loading={busy} disabled={!valid || !connection.data} onClick={() => void save()}>Lưu nháp</Button>
        <Button type="primary" data-testid="training-start" loading={busy} disabled={!valid || !connection.data || !!launching}
          onClick={() => void createAndStart()}>Bắt đầu training</Button>
      </div>}>
    <div className="training-page training-form">
      <section className="training-form-section">
      <h3>Thông tin lượt chạy</h3>
      <div className="training-details">
        <label className="training-name-field">Tên lượt training<Input data-testid="training-name" value={draft.name} maxLength={160}
          onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder="Ví dụ: KIE hóa đơn · thử nghiệm 1" /></label>
        <label>Bài toán<AutoComplete aria-label="Bài toán" data-testid="training-recipe" value={draft.recipe} maxLength={80}
          placeholder="Ví dụ: KIE hóa đơn" options={RECIPE_SUGGESTIONS.map((value) => ({ value }))}
          filterOption={(input, option) => (option?.value ?? "").toLowerCase().includes(input.toLowerCase())}
          onChange={(recipe: string) => setDraft({ ...draft, recipe })} /></label>
        <label>Seed<InputNumber aria-label="Seed" min={0} max={2147483647} precision={0} value={draft.seed}
          onChange={(seed) => { if (seed !== null) setDraft({ ...draft, seed: Number(seed) }); }} /></label>
        <label>Số GPU<InputNumber aria-label="Số GPU" data-testid="training-gpu-count" min={1} max={8} precision={0}
          value={draft.gpu_count}
          onChange={(count) => { if (count !== null) setDraft({ ...draft, gpu_count: Number(count) }); }} /></label>
      </div>
      {gpus.data && (freeCards === 0
        ? <p className="training-hint">Hiện không có card nào dưới 75% VRAM. Bạn vẫn có thể lưu cấu hình; chỉ chạy khi đủ card dùng được.</p>
        : draft.gpu_count > freeCards && <p role="alert" className="training-error">Chỉ còn {freeCards} card dùng được; cần đủ GPU trước khi chạy.</p>)}
      <label>Token tối đa mỗi mẫu eval<InputNumber data-testid="training-eval-max-tokens" min={1} max={4096} precision={0}
        value={draft.evaluation_max_new_tokens ?? 1024} onChange={(value) => {
          if (value !== null) setDraft((current) => ({ ...current, evaluation_max_new_tokens: value }));
        }} /></label>
      </section>
      <section className="training-form-section">
      <h3>Dữ liệu training</h3>
      {draft.sources.length === 0 && <p className="training-empty-source">Thêm dataset và chọn phiên bản để chia tập train, val, test.</p>}
      {draft.sources.map((source, index) => <SourceRow key={index} index={index} value={source}
        onChange={(next) => setDraft({ ...draft, sources: draft.sources.map((item, i) => i === index ? next : item) })}
        onRemove={() => setDraft({ ...draft, sources: draft.sources.filter((_, i) => i !== index) })} />)}
      <Button data-testid="training-add-source" icon={<PlusOutlined />} disabled={draft.sources.length >= 30} onClick={() => setDraft({ ...draft,
        sources: [...draft.sources, { dataset_id: "", version: "", take_percent: 100, train: 80, val: 10, test: 10 }] })}>Thêm dataset</Button>
      <p className="training-hint">Các trang cùng tài liệu luôn ở cùng một tập. Tỷ lệ train / val / test áp dụng trên phần dữ liệu được chọn.</p>
      </section>
      <section className="training-form-section">
      <h3>Model & tham số</h3>
      <label className="training-yaml" htmlFor="training-model-repository">Repository lưu model trên IVP
        <Input id="training-model-repository" data-testid="training-model-repository" value={draft.model_repository ?? ""}
          placeholder="username/model-name" onChange={(event) => setDraft({ ...draft, model_repository: event.target.value })} />
      </label>
      <p className="training-hint">Training xong sẽ tự đóng gói và upload một revision riêng tư. Dùng cùng repository để quản lý nhiều phiên bản; để trống để tạo repository riêng cho lượt này.</p>
      <label className="training-yaml">Model gốc trên server
        <Input aria-label="Model gốc" data-testid="training-base-model" value={draft.base_model ?? ""}
          placeholder="/home/jovyan/models/Qwen3.5-0.8B"
          onChange={(event) => setDraft({ ...draft, base_model: event.target.value })} />
      </label>
      <p className="training-hint">Đường dẫn model trên máy training hoặc model ID. Để trống để dùng model trong YAML.</p>
      <div className="training-yaml">
        <div className="training-yaml-header"><label htmlFor="training-yaml-editor">Cấu hình MS-Swift</label>
        <label className="training-upload">Tải YAML lên<input data-testid="training-yaml-file" type="file" accept=".yaml,.yml" onChange={(event) => { const file = event.target.files?.[0]; if (file) void readYaml(file); }} /></label></div>
        <Input.TextArea id="training-yaml-editor" data-testid="training-yaml" value={draft.yaml_config} rows={9} maxLength={65536}
          onChange={(event) => setDraft({ ...draft, yaml_config: event.target.value })} />
      </div>
      <p className="training-hint">YAML khai báo model và tham số học. Dataset, đường dẫn đầu ra và cách chia dữ liệu do Hub quản lý.</p>
      </section>
      <details className="training-prompts" open={!!(draft.layout_prompt || draft.kie_prompt)}>
        <summary>Prompt cho mẫu train (tuỳ chọn)</summary>
        <p className="training-hint">Để trống thì dùng câu mặc định (hiện mờ trong ô). Mẫu QA luôn dùng câu hỏi có sẵn trong nhãn.</p>
        <label>Layout · vùng và bbox<Input.TextArea data-testid="training-layout-prompt" rows={3} maxLength={4000}
          value={draft.layout_prompt} placeholder={defaults.data?.layout_prompt}
          onChange={(event) => setDraft({ ...draft, layout_prompt: event.target.value })} /></label>
        <label>KIE · trích xuất trường<Input.TextArea data-testid="training-kie-prompt" rows={3} maxLength={4000}
          value={draft.kie_prompt} placeholder={defaults.data?.kie_prompt}
          onChange={(event) => setDraft({ ...draft, kie_prompt: event.target.value })} /></label>
        <p className="training-hint"><code>{"{keys}"}</code> được thay bằng tên các trường có trên trang.</p>
      </details>
      {error && <Alert type="error" showIcon message={error} />}
    </div>
    </Drawer>
  </main>;
}
