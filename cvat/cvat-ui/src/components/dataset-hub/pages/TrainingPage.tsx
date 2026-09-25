import { useState } from "react";
import { useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, AutoComplete, Button, Input, InputNumber, Select, Tabs, Tag } from "antd";
import { DeleteOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { createTrainingPlan, getTrainingConnection, getTrainingDefaults, getTrainingGpus, getTrainingPlans, getTrainingRuns, listDatasetVersions, searchDatasets } from "../api/client";
import type { TrainingDraft, TrainingSource } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import TrainingGpuPanel from "./TrainingGpuPanel";
import TrainingMonitor from "./TrainingMonitor";
import TrainingPrepare from "./TrainingPrepare";
import "./training.css";

// Only suggestions: the user may type any task name.
const RECIPE_SUGGESTIONS = ["KIE · Key–value", "QA · Hỏi đáp", "Bảng · HTML"];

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
  const view = params.get("view") === "monitor" ? "monitor" : "setup";
  const watched = params.get("run") ?? undefined;
  const openView = (next: string, run?: string) => history.push(`/training${next === "monitor"
    ? `?view=monitor${run ? `&run=${encodeURIComponent(run)}` : ""}` : ""}`);
  const [draft, setDraft] = useState<TrainingDraft>({ name: "", sources: [], recipe: "", seed: 42, gpu_count: 1,
    layout_prompt: "", kie_prompt: "",
    yaml_config: "model: Qwen/Qwen2.5-VL-3B-Instruct\ntuner_type: lora\nlearning_rate: 0.0001\nnum_train_epochs: 1\nper_device_train_batch_size: 1\ngradient_accumulation_steps: 8\n" });
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  if (!user) return <p role="status">Đang tải tài khoản…</p>;
  if (!user.is_admin) return <Alert type="info" message="Training hiện dành cho Admin Hub sử dụng workspace chung." />;
  async function save(): Promise<void> {
    setBusy(true); setError(""); setSaved("");
    try {
      const plan = await createTrainingPlan(draft);
      setSaved(`Đã lưu cấu hình ${plan.draft.name}. Bấm Train ở danh sách bên dưới để chạy.`);
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(false); }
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
  return <main className="hub-management-page training-page" data-testid="training-page">
    <DatasetTabHeader title="Training" description="Cấu hình, chạy và theo dõi training MS-Swift trên workspace Coder."
      actions={<Button icon={<ReloadOutlined />} onClick={() => { void connection.refetch(); void gpus.refetch(); void plans.refetch(); void runs.refetch(); }}>Làm mới</Button>} />
    <TrainingGpuPanel connection={connection} gpus={gpus} />
    <Tabs className="training-views" activeKey={view} onChange={(next) => openView(next, watched)} items={[
      { key: "setup", label: "Cấu hình & chạy" },
      { key: "monitor", label: <span data-testid="training-view-monitor">Theo dõi training</span> },
    ]} />
    {view === "monitor" ? <TrainingMonitor selected={watched} onSelect={(run) => openView("monitor", run)} /> : <>
    <Alert type="info" showIcon message="Lưu cấu hình rồi bấm Train"
      description="Hub tải các phiên bản dữ liệu vào workspace bằng quyền của bạn (token tạm, hết hạn sau 12 giờ) nếu chưa tải, chia train/val/test với seed đã chọn, chọn đủ số card có VRAM đã dùng ≤ 75% rồi chạy ms-swift. Màn hình tự chuyển sang Theo dõi training." />
    <section className="training-card">
      <h3>Dữ liệu & cấu hình</h3>
      <div className="training-details">
        <label>Tên lượt training<Input data-testid="training-name" value={draft.name} maxLength={160}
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
      {draft.sources.map((source, index) => <SourceRow key={index} index={index} value={source}
        onChange={(next) => setDraft({ ...draft, sources: draft.sources.map((item, i) => i === index ? next : item) })}
        onRemove={() => setDraft({ ...draft, sources: draft.sources.filter((_, i) => i !== index) })} />)}
      <Button data-testid="training-add-source" icon={<PlusOutlined />} disabled={draft.sources.length >= 30} onClick={() => setDraft({ ...draft,
        sources: [...draft.sources, { dataset_id: "", version: "", take_percent: 100, train: 80, val: 10, test: 10 }] })}>Thêm dataset</Button>
      <p className="training-hint">Các trang có document_id được giữ cùng tập; ảnh không có document_id được chia riêng. Tỷ lệ train/val/test áp dụng trên phần dữ liệu đã lấy. Chọn 100/0/0 để dùng riêng cho train; 0/100/0 cho val; 0/0/100 cho test.</p>
      <label className="training-yaml">Model gốc trên server
        <Input aria-label="Model gốc" data-testid="training-base-model" value={draft.base_model ?? ""}
          placeholder="/home/jovyan/models/Qwen3.5-0.8B"
          onChange={(event) => setDraft({ ...draft, base_model: event.target.value })} />
      </label>
      <p className="training-hint">Đường dẫn thư mục trên workspace Coder (có config.json), hoặc model ID. Nếu nhập, giá trị này thay thế model trong YAML; để trống để dùng YAML.</p>
      <label className="training-yaml">Cấu hình MS-Swift (.yaml)
        <input data-testid="training-yaml-file" type="file" accept=".yaml,.yml" onChange={(event) => { const file = event.target.files?.[0]; if (file) void readYaml(file); }} />
        <Input.TextArea data-testid="training-yaml" value={draft.yaml_config} rows={9} maxLength={65536}
          onChange={(event) => setDraft({ ...draft, yaml_config: event.target.value })} />
      </label>
      <p className="training-hint">YAML khai báo model và tham số học. Dataset, đường dẫn đầu ra và cách chia dữ liệu do Hub quản lý.</p>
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
      {saved && <Alert type="success" showIcon message={saved} />}
      <Button type="primary" data-testid="training-save" loading={busy} disabled={!valid || !connection.data} onClick={() => void save()}>Lưu cấu hình nháp</Button>
    </section>
    <section className="training-card"><h3>Cấu hình đã lưu</h3>
      {plans.error && <Alert type="error" message={plans.error.message} />}
      {plans.isPending ? <p>Đang tải…</p> : !plans.data?.length ? <p>Chưa có cấu hình training.</p> : plans.data.map((plan) =>
        <article className="training-plan" key={plan.id}>
          <div className="training-plan-head"><div><strong>{plan.draft.name}</strong> <Tag>Bản nháp</Tag>
            <p>{plan.workspace} · {plan.sources.length} nguồn · {plan.draft.gpu_count} GPU · {new Date(plan.created_at).toLocaleString("vi-VN")}</p></div>
            <Button onClick={() => { setDraft(plan.draft); setSaved(""); setError(""); }} data-testid={`training-reuse-${plan.id}`}>Dùng làm mẫu</Button></div>
          <TrainingPrepare plan={plan} run={runs.data?.find((run) => run.name === plan.id)}
            onMonitor={(run) => openView("monitor", run)} />
        </article>)}
    </section>
    </>}
  </main>;
}
