import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Link, useHistory, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Input, Popconfirm, Select, Table, Tag, Tabs,
} from "antd";
import {
  CloseOutlined, DeleteOutlined, PlusOutlined, ReloadOutlined, SearchOutlined,
} from "@ant-design/icons";
import {
  deleteTrainingRun, getTrainingConnection, getTrainingGpus, getTrainingPlans, getTrainingRuns,
  getScriptTrainingRuns, retryTrainingSync, startTraining,
} from "../api/client";
import type {
  TrainingPlan, TrainingRun, ScriptTrainingRun, TrainingDraft, RunPhase,
} from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import TrainingGpuPanel from "./TrainingGpuPanel";
import TrainingMonitor from "./TrainingMonitor";
import TrainingModels from "./TrainingModels";
import TrainingModelVersions from "./TrainingModelVersions";
import ModelRegistry from "./ModelRegistry";
import TrainingScriptForm from "./TrainingScriptForm";
import TrainingSetupForm from "./TrainingSetupForm";
import "./training.css";

const RUN_LABELS = {
  waiting_data: translate("Đang tải dữ liệu"),
  starting: translate("Đang khởi động"),
  training: translate("Đang train"),
  evaluating: translate("Đang eval"),
  finished: translate("Hoàn tất"),
  failed: translate("Lỗi"),
  stopped: translate("Đã dừng"),
};
type TrainingItem = { key: string; name: string; plan?: TrainingPlan; run?: TrainingRun; script?: ScriptTrainingRun;
  date: string };
type TrainingFilter = "all" | "active" | "finished" | "draft" | "attention";

export default function TrainingPage(): React.JSX.Element {
  const user = useCurrentUser();
  const cache = useQueryClient();
  const history = useHistory();
  const params = new URLSearchParams(useLocation().search);
  const watched = params.get("run") ?? undefined;
  const tab = ["setup", "scripts", "models", "registry", "versions"].includes(params.get("tab") ?? "") ? params.get("tab")! :
    "runs";
  const workspaceTab = tab !== "versions";
  const model = params.get("model");
  const tabPath = `/training?tab=${tab}${model ? `&model=${encodeURIComponent(model)}` : ""}`;
  const openRun = (run: string): void => history.push(`${tabPath}&run=${encodeURIComponent(run)}`);
  const connection = useQuery({
    queryKey: ["training", "connection"], queryFn: getTrainingConnection, enabled: !!user?.is_admin && workspaceTab, retry: false,
  });
  const gpus = useQuery({
    queryKey: ["training", "gpus"],
    queryFn: getTrainingGpus,
    enabled: !!user?.is_admin && workspaceTab,
    retry: false,
    refetchInterval: 5000,
  });
  const plans = useQuery({ queryKey: ["training", "plans"], queryFn: getTrainingPlans, enabled: !!user?.is_admin && workspaceTab });
  const runs = useQuery({
    queryKey: ["training", "runs"],
    queryFn: getTrainingRuns,
    enabled: !!user?.is_admin && workspaceTab,
    retry: false,
    refetchInterval: (query) => (query.state.data?.some((run) => run.running) ? 5000 : 30000),
  });
  const scripts = useQuery({
    queryKey: ["training", "scripts"],
    queryFn: getScriptTrainingRuns,
    enabled: !!user?.is_admin && workspaceTab,
    retry: false,
    refetchInterval: (query) => (query.state.data?.some((run) => ["starting", "training"].includes(run.phase) ||
       run.sync_running) ? 5000 : 30000),
  });
  const [setupDraft, setSetupDraft] = useState<TrainingDraft | null>(null);
  const [setupKey, setSetupKey] = useState(0);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<TrainingFilter>("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  if (!user) return <p role="status">{translate("Đang tải tài khoản…")}</p>;
  if (!user.is_admin) return <Alert type="info" message={translate("Training hiện dành cho Admin Hub sử dụng workspace chung.")} />;
  const items: TrainingItem[] = [
    ...(runs.data ?? []).map((run) => ({
      key: run.name,
      name: run.plan_name ?? run.name,
      run,
      plan: plans.data?.find((plan) => plan.id === run.name.split("--")[0]),
      script: scripts.data?.find((script) => script.id === run.name),
      date: run.updated_at,
    })),
    ...(scripts.data ?? []).filter((script) => !runs.data?.some((run) => run.name === script.id))
      .map((script) => ({
        key: script.id, name: script.filename, script, date: script.created_at,
      })),
    ...(plans.data ?? []).filter((plan) => !runs.data?.some((run) => run.name === plan.id))
      .map((plan) => ({
        key: plan.id, name: plan.draft.name, plan, date: plan.created_at,
      })),
  ].sort((a, b) => Date.parse(b.date) - Date.parse(a.date));
  const active = (item: TrainingItem): boolean => !!item.run?.running || ["starting",
    "training"].includes(item.script?.phase ?? "") || !!item.script?.sync_running;
  const phase = (item: TrainingItem): RunPhase | undefined => item.run?.phase ?? item.script?.phase;
  const oldJobs = items.filter((item) => !active(item));
  const visibleItems = items.filter((item) => item.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()) &&
    (filter === "all" || (filter === "active" && active(item)) || (filter === "finished" &&
       phase(item) === "finished") ||
      (filter === "draft" && !!item.plan && !item.run) ||
      (filter === "attention" && (["failed", "stopped"].includes(phase(item) ?? "") ||
         item.script?.sync?.state === "failed"))));
  const selectedScript = scripts.data?.find((script) => script.id === watched);
  async function removeJobs(selected: TrainingItem[]): Promise<void> {
    setBusy(true); setError(""); setSaved("");
    let count = 0;
    try {
      for (const item of selected) { await deleteTrainingRun(item.key); count += 1; }
      setSaved(formatMessage("Đã xoá {0} job khỏi danh sách Training.", [String(count)]));
    } catch (reason) {
      setError(formatMessage("Đã xoá {0}/{1} job. {2}", [String(count), String(selected.length), String(reason instanceof Error ? reason.message :
        String(reason))]));
    } finally { await cache.invalidateQueries({ queryKey: ["training"] }); setBusy(false); }
  }
  async function synchronize(id: string): Promise<void> {
    setBusy(true); setError("");
    try { await retryTrainingSync(id); await cache.invalidateQueries({ queryKey: ["training", "scripts"] }); } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  async function launch(id: string): Promise<void> {
    setBusy(true); setError("");
    try {
      const result = await startTraining(id); await cache.invalidateQueries({ queryKey: ["training"] });
      openRun(result.run);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }
  return <main className="hub-management-page training-page training-workspace" data-testid="training-page">
    <DatasetTabHeader title={translate("Training")} description={null}
      actions={<>{workspaceTab && <Popconfirm title={formatMessage("Xoá {0} job cũ khỏi danh sách?", [String(oldJobs.length)])} description=
        {translate("Checkpoint, log và model trên IVP được giữ lại.")}
      onConfirm={() => removeJobs(oldJobs)} okText={translate("Xoá job cũ")} cancelText={translate("Huỷ")} okButtonProps={{
        danger: true,
        "data-testid": "training-clear-confirm",
      }}>
        <Button danger icon={<DeleteOutlined />} data-testid="training-clear-old" disabled={!oldJobs.length ||
           busy || runs.isPending || scripts.isPending || !!runs.error || !!scripts.error} loading={busy}
        >{translate("Dọn job cũ")}</Button>
      </Popconfirm>}<Button icon={<ReloadOutlined />} data-testid="training-refresh" onClick={() => {
        void cache.invalidateQueries({ queryKey: ["training"] });
      }}>{translate("Làm mới")}</Button>
      {!["setup", "scripts"].includes(tab) && <Button type="primary" icon={<PlusOutlined />} data-testid=
        "training-create" onClick={() => {
        setSetupDraft(null); setSetupKey((key) => key + 1);
        history.push("/training?tab=setup");
      }}>{translate("Tạo lượt training")}</Button>}</>} />
    <Tabs activeKey={tab} onChange={(next) => history.push(`/training?tab=${next}`)} items={[
      { key: "runs", label: <span data-testid="training-tab-runs">{translate("Lượt training")}</span> },
      { key: "setup", label: <span data-testid="training-tab-setup">{translate("Thiết lập training")}</span> },
      { key: "scripts", label: <span data-testid="training-tab-scripts">{translate("Upload .sh")}</span> },
      { key: "models", label: <span data-testid="training-tab-models">{translate("Model & Eval")}</span> },
      { key: "versions", label: <span data-testid="training-tab-versions">{translate("Phiên bản DLA / KIE")}</span> },
      { key: "registry", label: <span data-testid="training-tab-registry">{translate("Version IVP")}</span> },
    ]} />
    {workspaceTab && <TrainingGpuPanel connection={connection} gpus={gpus} />}
    {workspaceTab && (error || runs.error || scripts.error || plans.error) && <Alert type="error" showIcon message={error ||
       runs.error?.message || scripts.error?.message || plans.error?.message} />}
    {saved && <Alert type="success" showIcon message={saved} />}
    {tab === "setup" && <TrainingSetupForm key={setupKey} gpus={gpus.error ? undefined : gpus.data} connected={
      !!connection.data}
    initialDraft={setupDraft} onSaved={() => {
      setSaved(translate("Đã lưu lượt training dưới dạng nháp."));
      history.push("/training?tab=runs");
    }}
    onStarted={(run) => history.push(`/training?tab=runs&run=${encodeURIComponent(run)}`)} />}
    {tab === "scripts" && <TrainingScriptForm gpus={gpus.error ? undefined : gpus.data} connected={!!connection.data}
      onStarted={(run) => {
        void cache.invalidateQueries({ queryKey: ["training"] });
        history.push(`/training?tab=runs&run=${encodeURIComponent(run)}`);
      }} />}
    {tab === "models" && <TrainingModels runs={runs.data ?? []} plans={plans.data ?? []} onOpen={openRun} />}
    {tab === "versions" && <TrainingModelVersions />}
    {tab === "registry" && <ModelRegistry />}
    {tab === "runs" && <section className="training-card" data-testid="training-list">
      <div className=
        "training-list-heading"><div><h3>{translate("Lượt chạy")}</h3></div><span>{items.filter(active).length}{` ${translate("đang hoạt động ·")} `}{items.length}{` ${translate("lượt")}`}</span></div>
      <div className="training-list-toolbar"><Input aria-label={translate("Tìm lượt training")} data-testid="training-search"
        prefix={<SearchOutlined />} value={search} onChange={(event) => setSearch(event.target.value)} placeholder=
          {translate("Tìm tên script, lượt chạy…")} />
      <Select<TrainingFilter> aria-label={translate("Lọc trạng thái training")} data-testid="training-filter" value={filter}
        onChange={setFilter} options={[
          { value: "all", label: translate("Tất cả") }, { value: "active", label: translate("Đang hoạt động") }, {
            value: "finished",
            label: translate("Train hoàn tất"),
            "data-testid": "training-filter-option-finished",
          }, {
            value: "draft",
            label:
             translate("Bản nháp"),
            "data-testid": "training-filter-option-draft",
          }, {
            value: "attention",
            label:
             translate("Lỗi / đã dừng"),
          }]} /></div>
      <Table<TrainingItem> rowKey={translate("key")} dataSource={visibleItems} loading={runs.isPending || scripts.isPending}
        scroll={{ x: 900 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
        locale={{ emptyText: translate("Chưa có lượt chạy. Upload script .sh để bắt đầu.") }} columns={[
          {
            title: translate("Lượt training"),
            key: "name",
            width: 260,
            render: (_, item) => <div className=
              "training-list-name"><strong>{item.name}</strong><small>{item.script ?
                `GPU ${item.script.gpu_devices.join(", ")}` : item.plan?.config.model}</small></div>,
          },
          {
            title: translate("Training"),
            key: "phase",
            width: 140,
            render: (_, item) => <Tag data-testid={
              `training-state-${item.key}`} color={phase(item) === "finished" ? "success" :
              phase(item) === "failed" ? "error" : item.run?.running ? "processing" : "default"}>{phase(item) ?
                RUN_LABELS[phase(item)!] : "Nháp"}</Tag>,
          },
          {
            title: translate("Data → Hub"),
            key: "sync",
            width: 180,
            render: (_, item) => (item.script ? <div><Tag data-testid=
              {`training-sync-state-${item.key}`} color={item.script.sync?.state === "succeeded" ? "success" :
              item.script.sync?.state === "failed" ? "error" : "processing"}>{
                item.script.sync?.state === "succeeded" ? "Đã đồng bộ" : item.script.sync?.state === "failed" ?
                  translate("Đồng bộ lỗi") : translate("Đang đồng bộ")}</Tag><small>{item.script.sync?.datasets.length ??
               0}{` ${translate("dataset")}`}</small></div> : "—"),
          },
          {
            title: translate("Thời gian"),
            key: "date",
            width: 180,
            render: (_, item) => new Date(item.date).toLocaleString(intlLocale),
          },
          {
            title: "",
            key: "actions",
            width: 230,
            render: (_, item) => <div className="training-list-actions"><Button data-testid={
              `training-open-${item.key}`} onClick={() => openRun(item.key)}>{translate("Chi tiết")}</Button>
            {!item.run && item.plan && <Button data-testid={`training-train-${item.key}`} disabled={busy} onClick=
              {() => { void launch(item.key); }}>{translate("Chạy")}</Button>}
            {item.plan && <Button data-testid={`training-reuse-${item.key}`} disabled={busy} onClick={() => {
              setSetupDraft({ ...item.plan!.draft, name: formatMessage("{0} · bản sao", [String(item.plan!.draft.name)]) });
              setSetupKey((key) => key + 1); history.push("/training?tab=setup");
            }}>{item.run ? "Chạy lại" : translate("Bản sao")}</Button>}
            <Popconfirm title={translate("Xoá job khỏi danh sách?")} description=
              {translate("Checkpoint, log và model trên IVP được giữ lại.")} onConfirm={() => removeJobs([item])} okText={translate("Xoá")}
            cancelText={translate("Huỷ")} okButtonProps={{ danger: true, "data-testid": `training-delete-confirm-${item.key}` }}>
              <Button danger icon={<DeleteOutlined />} aria-label={translate("Xoá job training")} data-testid={
                `training-delete-${item.key}`} disabled={active(item) || busy} /></Popconfirm></div>,
          },
        ]} /></section>}
    <Drawer rootClassName="dataset-hub-page" closeIcon={<CloseOutlined data-testid="training-detail-close" />}
      title={selectedScript?.filename ?? translate("Chi tiết lượt training")} width="min(1120px, 100vw)" open={!!watched}
      onClose={() => history.push(tabPath)} destroyOnClose>
      {selectedScript && <section className="training-card training-sync-detail" data-testid="training-sync-detail">
        <div className="training-list-heading"><div><h3>{translate("Đồng bộ Data")}</h3><p>{selectedScript.data_root}
        </p></div><Button data-testid="training-sync-retry" icon={<ReloadOutlined />} disabled={busy ||
           selectedScript.sync_running} onClick={() => { void synchronize(selectedScript.id); }}
        >{translate("Đồng bộ lại")}</Button></div>
        {selectedScript.launch_error && <Alert type="error" message={selectedScript.launch_error} />}
        {selectedScript.sync?.error && <Alert type="error" message={selectedScript.sync.error} />}
        {selectedScript.sync?.state === "succeeded" && <Alert type="success" message=
          {translate("Data đã đồng bộ. Các version dưới đây ghi nhận thư mục Data đã đồng bộ.")} />}
        {(selectedScript.sync?.datasets ?? []).map((dataset) => <div key={dataset.dataset_id} className=
          "training-sync-version"><Link to={`/datasets/${dataset.dataset_id}?tab=versions`}>{dataset.directory}
          </Link><code>{dataset.version}</code><span>{dataset.images.toLocaleString(intlLocale)}{` ${translate("ảnh ·")} `}{dataset.reused ?
            translate("Dùng lại version") : `${dataset.uploaded_files.toLocaleString(intlLocale)} file upload`}</span></div>)}
        <details><summary data-testid="training-sync-log-toggle">{translate("Log đồng bộ")}</summary><pre className=
          "training-script-preview" data-testid="training-sync-log">{selectedScript.sync_log || translate("Đang chờ log…")}
        </pre></details>
      </section>}
      {watched && <TrainingMonitor selected={watched} />}
    </Drawer>
  </main>;
}
