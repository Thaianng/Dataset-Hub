import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Checkbox, Input, InputNumber, Select,
} from "antd";
import {
  CheckCircleOutlined, CloudUploadOutlined, DatabaseOutlined, DeleteOutlined, PlayCircleOutlined, PlusOutlined,
} from "@ant-design/icons";
import {
  createTrainingPlan, getTrainingDefaults, listDatasetVersions, listTasks, searchDatasets, startTraining,
} from "../api/client";
import type { TrainingDraft, TrainingSource, GpuStatus } from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import TaskIllustration from "../components/TaskIllustration";
import "../components/task-cards.css";

const NEW_DRAFT: TrainingDraft = {
  name: "",
  sources: [],
  recipe: "",
  task: null,
  seed: 42,
  gpu_count: 1,
  layout_prompt: "",
  kie_prompt: "",
  publish_to_ivp: false,
  yaml_config:
     "model: Qwen/Qwen2.5-VL-3B-Instruct\ntuner_type: lora\nlearning_rate: 0.0001\nnum_train_epochs: 1\nper_device_train_batch_size: 1\ngradient_accumulation_steps: 8\n",
};
const QUICK_TASKS = ["object-detection", "text-recognition", "visual-question-answering", "key-information-extraction"];

function SourceRow({
  value, onChange, onRemove, index, task,
}: {
  value: TrainingSource; onChange: (next: TrainingSource) => void; onRemove: () => void; index: number; task:
     string | null;
}): React.JSX.Element {
  const user = useCurrentUser();
  const datasets = useQuery({
    queryKey: ["training", user?.user_id, "datasets", task],
    queryFn: ({ signal }) => searchDatasets({ limit: 200, offset: 0, task_categories: [task!] }, signal),
    enabled: !!task,
    refetchOnWindowFocus: false,
  });
  const versions = useQuery({
    queryKey: ["training", "versions", value.dataset_id],
    queryFn: () => listDatasetVersions(value.dataset_id),
    enabled: !!value.dataset_id,
  });
  const approved = (versions.data ?? []).filter((item) => item.release_status === "approved");
  const error = datasets.error ?? versions.error;
  return <div className="training-source" data-testid={`training-source-${index}`}>
    <div className="training-source-header"><strong>{`${translate("Nguồn")} `}{index + 1}</strong>
      <Button aria-label={formatMessage("Bỏ nguồn {0}", [String(index + 1)])} icon={<DeleteOutlined />} onClick={onRemove} /></div>
    <div className="training-source-fields">
      <label>{translate("Dataset")}<Select aria-label={formatMessage("Dataset {0}", [String(index + 1)])} data-testid={`training-dataset-${index}`}
        showSearch optionFilterProp="label"
        value={value.dataset_id || undefined} disabled={!task || !!datasets.error} loading={datasets.isFetching}
        placeholder={task ? translate("Chọn dataset phù hợp") : translate("Chọn loại task trước")}
        notFoundContent={datasets.isFetching ? "Đang tải dataset…" : translate("Chưa có dataset cho task này")}
        options={(datasets.data?.items ?? []).map((item) => ({
          value: item.dataset_id,
          label: item.pretty_name,
          title: item.pretty_name,
          "data-testid": `training-dataset-option-${item.dataset_id}`,
        }))}
        onChange={(dataset_id: string) => onChange({ ...value, dataset_id, version: "" })} /></label>
      <label>{translate("Phiên bản đã duyệt")}<Select aria-label={formatMessage("Phiên bản {0}", [String(index + 1)])} data-testid={`training-version-${index}`}
        value={value.version || undefined} disabled={!value.dataset_id} loading={versions.isFetching}
        placeholder={translate("Chọn phiên bản")} options={approved.map((item) => ({
          value: item.dataset_version,
          label:
           formatMessage("{0} · {1} ảnh", [String(item.dataset_version), String(item.member_count.toLocaleString(intlLocale))]),
        }))}
        onChange={(version: string) => onChange({ ...value, version })} /></label>
      {([["take_percent", translate("Lấy dữ liệu (%)")], ["train", translate("Train (%)")], ["val", translate("Val (%)")], ["test",
        translate("Test (%)")]] as const).map(([key, title]) => <label key={key}>{title}<InputNumber aria-label={
        formatMessage("{0} nguồn {1}", [String(title), String(index + 1)])} min={key === "take_percent" ? 1 : 0} max={100} precision={0}
      value={value[key]} onChange={(number) => {
        if (number !== null) {
          onChange({ ...value, [key]: Number(number) },
          );
        }
      }} /></label>)}
    </div>
    {value.train + value.val + value.test !== 100 && <p role="alert" className=
      "training-error">{translate("Train + val + test phải bằng 100%.")}</p>}
    {value.dataset_id && !versions.isPending && !approved.length && !error &&
       <p>{translate("Dataset chưa có phiên bản được duyệt để training.")}</p>}
    {error && <p role="alert" className="training-error">{error.message}</p>}
  </div>;
}

export default function TrainingSetupForm({
  gpus, connected, initialDraft, onSaved, onStarted,
}: {
  gpus: GpuStatus | undefined; connected: boolean; initialDraft: TrainingDraft | null;
  onSaved: () => void; onStarted: (run: string) => void;
}): React.JSX.Element {
  const user = useCurrentUser();
  const cache = useQueryClient();
  const tasks = useQuery({
    queryKey: ["hub", user?.user_id, "tasks"],
    queryFn: listTasks,
    enabled: !!user?.is_admin,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const defaults = useQuery({ queryKey: ["training", "defaults"], queryFn: getTrainingDefaults, staleTime: Infinity });
  const [draft, setDraft] = useState<TrainingDraft>(initialDraft ?? NEW_DRAFT);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selectedTask = tasks.data?.find((item) => item.task === draft.task);
  function selectTask(task: string): void {
    const selected = tasks.data?.find((item) => item.task === task);
    if (!selected) throw new RangeError(formatMessage("Training task is not in the catalog: {0}", [String(task)]));
    setDraft((current) => ({
      ...current,
      task,
      recipe: selected.label,
      sources: current.task === task ? current.sources : current.sources.map((source) => ({
        ...source,
        dataset_id:
         "",
        version: "",
      })),
    }));
  }
  async function save(): Promise<void> {
    setBusy(true); setError("");
    try {
      await createTrainingPlan({ ...draft, recipe: selectedTask!.label });
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
      onSaved();
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  async function createAndStart(): Promise<void> {
    setBusy(true); setError("");
    try {
      const plan = await createTrainingPlan({ ...draft, recipe: selectedTask!.label });
      await cache.invalidateQueries({ queryKey: ["training", "plans"] });
      const result = await startTraining(plan.id);
      await cache.invalidateQueries({ queryKey: ["training"] });
      onStarted(result.run);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  async function readYaml(file: File): Promise<void> {
    setError("");
    if (file.size > 65536) { setError(translate("YAML tối đa 64 KB.")); return; }
    try {
      const content = await file.text(); setDraft((current) => ({ ...current, yaml_config: content }));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  const freeCards = gpus?.free_count ?? 0;
  const dataReady = !!draft.sources.length &&
    draft.sources.every((source) => source.dataset_id && source.version && source.train + source.val +
       source.test === 100);
  const valid = !!selectedTask && !!draft.name.trim() && dataReady && !!draft.yaml_config.trim();
  const formHint = ([
    [!!draft.name.trim(), translate("Đặt tên lượt training để tiếp tục.")],
    [!!selectedTask, translate("Chọn loại task để lọc dataset.")],
    [!!draft.sources.length, translate("Thêm ít nhất một dataset.")],
    [dataReady, translate("Chọn phiên bản và kiểm tra tỷ lệ train / val / test.")],
    [!!draft.yaml_config.trim(), translate("Thêm cấu hình YAML cho model.")],
    [connected, translate("Cần kết nối máy training để lưu cấu hình.")],
  ] as const).find(([ready]) => !ready)?.[1] ?? translate("Cấu hình sẵn sàng để lưu nháp.");
  return <section className="training-form training-setup-form" data-testid="training-setup-form">
    <header className=
      "training-session-intro"><h2>{translate("Tạo lượt training")}</h2></header>
    <div className="training-session-layout">
      <div className="training-session-main">
        <section className="training-form-section" aria-labelledby="training-data-heading">
          <div className="training-section-heading"><div><h3 id=
            "training-data-heading">{translate("Bài toán")}</h3></div></div>
          <div className="training-setup-identity">
            <label htmlFor="training-session-name">{translate("Tên lượt training")}<Input id="training-session-name" data-testid=
              "training-name" value={draft.name} maxLength={160}
            onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder=
              {translate("Ví dụ: OCR viết tay · v1")} /></label>
            <label htmlFor="training-session-task">{translate("Loại task")}<Select id="training-session-task" aria-label=
              {translate("Loại task training")} data-testid="training-task" showSearch optionFilterProp="label"
            value={draft.task ?? undefined} placeholder={translate("Chọn loại task để lọc dataset")} loading={tasks.isFetching}
            disabled={busy || !!tasks.error} options={[...new Set(tasks.data?.map((item) => item.category))].map((
              category) => ({
              label: category,
              options: tasks.data!.filter((item) => item.category === category).map((item) => ({
                value: item.task, label: item.label, "data-testid": `training-task-option-${item.task}`,
              })),
            }))} onChange={selectTask} /></label>
          </div>
          {tasks.error && <Alert type="error" message={tasks.error.message}
            action={<Button onClick={() => { void tasks.refetch(); }}>{translate("Tải lại bài toán")}</Button>} />}
          <div className="training-task-choices" data-testid="training-task-choices" aria-label={translate("Chọn nhanh loại task")}>
            {tasks.isPending && <p role="status" className="training-hint">{translate("Đang tải các loại task…")}</p>}
            {QUICK_TASKS.map((task) => tasks.data?.find((item) => item.task === task)).filter((item) => !!item).map(
              (item) => <button type="button" key={item.task} className={
                `training-task-choice${draft.task === item.task ? " selected" : ""}`}
              data-testid={`training-task-quick-${item.task}`} aria-pressed={draft.task === item.task} disabled={busy}
              onClick={() => selectTask(item.task)}><TaskIllustration task={item.task} /><span>{item.label}</span>
                {draft.task === item.task && <CheckCircleOutlined aria-hidden="true" />}</button>)}
          </div>
          {selectedTask && <p className="training-hint training-setup-task-description" data-testid=
            "training-task-preview">{selectedTask.annotation_contract.description}</p>}
        </section>
        <section className="training-form-section" aria-labelledby="training-sources-heading">
          <div className="training-setup-source-heading"><div><h3 id=
            "training-sources-heading">{translate("Dữ liệu training")}</h3></div>
          <Button data-testid="training-add-source" icon={<PlusOutlined />} disabled={busy || !selectedTask ||
               draft.sources.length >= 30} onClick={() => setDraft({
            ...draft,
            sources: [...draft.sources, {
              dataset_id: "", version: "", take_percent: 100, train: 80, val: 10, test: 10,
            }],
          })}>{translate("Thêm dataset")}</Button></div>
          {draft.sources.length === 0 && <div className="training-setup-data-empty" data-testid=
            "training-data-empty"><DatabaseOutlined aria-hidden="true" />
            <div><strong>{selectedTask ? translate("Chưa chọn dataset") : translate("Chọn task trước")}</strong></div></div>}
          {draft.sources.map((source, index) => <SourceRow key={index} index={index} value={source} task={
            draft.task ?? null}
          onChange={(next) => setDraft({
            ...draft,
            sources: draft.sources.map((item, i) => (i === index ? next :
              item)),
          })}
          onRemove={() => setDraft({ ...draft, sources: draft.sources.filter((_, i) => i !== index) })} />)}
          {draft.sources.length > 0 && <p className=
            "training-hint">{translate("Các trang cùng tài liệu luôn ở cùng một tập. Đổi task sẽ bỏ dataset và phiên bản đang chọn.")}</p>}
        </section>
        <section className="training-form-section" aria-labelledby="training-model-heading">
          <div className="training-section-heading"><div><h3 id=
            "training-model-heading">{translate("Model & cấu hình")}</h3><p>{translate("Model gốc và tham số học được khai báo trong YAML MS-Swift.")}</p></div></div>
          <div className="training-yaml">
            <div className="training-yaml-header"><label htmlFor="training-yaml-editor">{
              draft.yaml_config === NEW_DRAFT.yaml_config ? translate("Cấu hình khởi đầu · Qwen2.5-VL / LoRA") :
                translate("YAML của lượt training")}</label>
            <label className="training-upload">{translate("Tải YAML lên")}<input data-testid="training-yaml-file" type="file"
              accept=".yaml,.yml" onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) void readYaml(file);
              }} /></label></div>
            <Input.TextArea id="training-yaml-editor" data-testid="training-yaml" value={draft.yaml_config} rows={7}
              maxLength={65536}
              onChange={(event) => setDraft({ ...draft, yaml_config: event.target.value })} />
          </div>
          <p className="training-hint">{translate("Hub quản lý dataset, cách chia tập và thư mục đầu ra.")}</p>
          <label className="training-yaml"><span>{`${translate("Ghi đè model gốc")} `}<span className=
            "training-field-optional">{translate("Tuỳ chọn")}</span></span>
          <Input aria-label={translate("Model gốc")} data-testid="training-base-model" value={draft.base_model ?? ""}
            placeholder={translate("Dùng model trong YAML · hoặc nhập đường dẫn / model ID")}
            onChange={(event) => setDraft({ ...draft, base_model: event.target.value })} />
          </label>
          <details className="training-prompts training-advanced" open={!!(draft.layout_prompt || draft.kie_prompt)}>
            <summary>{`${translate("Prompt cho mẫu train")} `}<span>{translate("Tuỳ chọn")}</span></summary>
            <div className="training-prompt-fields">
              <p className=
                "training-hint">{translate("Để trống thì dùng câu mặc định (hiện mờ trong ô). Mẫu QA luôn dùng câu hỏi có sẵn trong nhãn.")}</p>
              <label>{translate("Layout · vùng và bbox")}<Input.TextArea data-testid="training-layout-prompt" rows={3} maxLength={4000}
                value={draft.layout_prompt} placeholder={defaults.data?.layout_prompt}
                onChange={(event) => setDraft({ ...draft, layout_prompt: event.target.value })} /></label>
              <label>{translate("KIE · trích xuất trường")}<Input.TextArea data-testid="training-kie-prompt" rows={3} maxLength={4000}
                value={draft.kie_prompt} placeholder={defaults.data?.kie_prompt}
                onChange={(event) => setDraft({ ...draft, kie_prompt: event.target.value })} /></label>
              <p className="training-hint"><code>{"{keys}"}</code>{` ${translate("được thay bằng tên các trường có trên trang.")}`}</p>
            </div>
          </details>
        </section>
      </div>
      <aside className="training-session-aside training-setup-aside">
        <section className="training-form-section" aria-labelledby="training-settings-heading">
          <div className="training-section-heading"><h3 id="training-settings-heading">{translate("Tài nguyên")}</h3></div>
          <div className="training-details">
            <label>{translate("Seed")}<InputNumber aria-label={translate("Seed")} data-testid="training-seed" min={0} max={2147483647}
              precision={0} value={draft.seed}
              onChange={(seed) => { if (seed !== null) setDraft({ ...draft, seed: Number(seed) }); }} /></label>
            <label>{translate("Số GPU")}<InputNumber aria-label={translate("Số GPU")} data-testid="training-gpu-count" min={1} max={8}
              precision={0} value={draft.gpu_count}
              onChange={(count) => { if (count !== null) setDraft({ ...draft, gpu_count: Number(count) }); }} /></label>
          </div>
          <p className="training-hint">{gpus ? formatMessage("{0}/{1} GPU trống", [String(freeCards), String(gpus.gpus.length)]) : translate("Đang đọc GPU…")}</p>
          {gpus && draft.gpu_count > freeCards && <p role="status" className=
            "training-setup-gpu-note">{translate("GPU đang bận. Bạn vẫn có thể lưu nháp.")}</p>}
          <label>{translate("Eval token")}<InputNumber title={translate("Số token tối đa sinh cho mỗi mẫu eval")} data-testid=
            "training-eval-max-tokens" min={1} max={4096} precision={0}
          value={draft.evaluation_max_new_tokens ?? 1024} onChange={(value) => {
            if (value !== null) setDraft((current) => ({ ...current, evaluation_max_new_tokens: value }));
          }} /></label>
        </section>
        <section className="training-form-section" aria-labelledby="training-output-heading">
          <h3 id="training-output-heading">{translate("Sau training")}</h3>
          <p className="training-hint">{translate("Eval tự động · Xem kết quả trong Model & Eval")}</p>
          <Checkbox data-testid="training-auto-publish" checked={draft.publish_to_ivp ?? false} disabled={busy}
            onChange={(event) => setDraft({ ...draft, publish_to_ivp: event.target.checked })}
          >{translate("Tự upload lên IVP")}</Checkbox>
          {draft.publish_to_ivp ? <label htmlFor="training-model-repository">{translate("Repository trên IVP")}<Input id="training-model-repository" data-testid="training-model-repository" value={
            draft.model_repository ?? ""}
          placeholder="username/model-name" onChange={(event) => setDraft({
            ...draft,
            model_repository:
                 event.target.value,
          })} />
          </label> : <p className="training-hint">{translate("Chọn model để upload sau.")}</p>}
        </section>
        <section className="training-form-section training-session-summary" data-testid="training-session-summary"
          aria-labelledby="training-summary-heading">
          <h3 id="training-summary-heading">{translate("Trước khi chạy")}</h3>
          <ul className="training-setup-checklist">
            <li className={selectedTask ? "is-ready" : ""}><CheckCircleOutlined aria-hidden="true" /><span
              data-testid="training-summary-task">{selectedTask?.label ?? translate("Chọn bài toán")}</span></li>
            <li className={dataReady ? "is-ready" : ""}><CheckCircleOutlined aria-hidden="true" /><span>{dataReady ?
              formatMessage("{0} nguồn dữ liệu sẵn sàng", [String(draft.sources.length)]) : translate("Chọn dataset & phiên bản")}</span></li>
            <li className={draft.yaml_config.trim() ? "is-ready" : ""}><CheckCircleOutlined aria-hidden=
              "true" /><span>{draft.yaml_config.trim() ? translate("Đã có cấu hình YAML") : translate("Thêm cấu hình YAML")}</span></li>
          </ul>
          <div className="training-session-flow"><CloudUploadOutlined aria-hidden="true" /><strong>{
            draft.publish_to_ivp ? translate("Train → Eval → IVP") : translate("Train → Eval")}</strong></div>
        </section>
      </aside>
    </div>
    {error && <Alert type="error" showIcon message={error} />}
    <div className="training-form-actions">
      <span className="training-form-status" data-testid="training-form-status" role="status">{valid && connected &&
         <CheckCircleOutlined aria-hidden="true" />}{formHint}</span>
      <Button data-testid="training-save" loading={busy} disabled={!valid || !connected} onClick={() => {
        void save();
      }}>{translate("Lưu nháp")}</Button>
      <Button type="primary" icon={<PlayCircleOutlined />} data-testid="training-start" loading={busy} disabled={
        !valid || !connected || !gpus || freeCards < draft.gpu_count}
      onClick={() => { void createAndStart(); }}>{translate("Bắt đầu training")}</Button>
    </div>
  </section>;
}
