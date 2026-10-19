import { useState } from "react";
import {
  Alert, Button, Checkbox, Input, Select, Tag,
} from "antd";
import {
  CheckCircleOutlined, CodeOutlined, FileTextOutlined, FolderOpenOutlined, PlayCircleOutlined, ReloadOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import { inspectTrainingScript, startScriptTraining } from "../api/client";
import type { GpuStatus, InspectedScriptPath, ScriptInspection } from "../api/client";

function parseEnvironment(content: string): Record<string, string> {
  const entries = content.split("\n").filter((line) => line.trim()).map((line, index) => {
    const match = /^([A-Z][A-Z0-9_]*)=(.*)$/.exec(line);
    if (!match) throw new Error(`Biến môi trường dòng ${index + 1} cần có dạng KEY=value.`);
    return [match[1], match[2]] as const;
  });
  if (new Set(entries.map(([key]) => key)).size !== entries.length) throw new Error("Biến môi trường bị trùng tên.");
  return Object.fromEntries(entries);
}

const PATH_LABELS = {
  model: "Model gốc",
  output: "Thư mục output",
  environment_file: "File môi trường",
  virtual_environment: "Môi trường Python",
  train_dataset: "Dữ liệu train",
  val_dataset: "Dữ liệu validation",
  working_directory: "Thư mục làm việc",
  data_root: "Dữ liệu trong script",
};
const PATH_STATES = {
  directory: "Có thư mục",
  file: "Có file",
  missing: "Chưa tồn tại",
  unresolved: "Cần kiểm tra",
  declared:
     "Trong script",
};
type ScriptFile = { filename: string; content: string };

function ScriptPath({ item }: { item: InspectedScriptPath }): React.JSX.Element {
  const path = item.kind === "virtual_environment" ? item.path?.replace(/\/bin\/activate$/, "") : item.path;
  return <div className="training-script-path" data-testid={`training-script-path-${item.kind}`}>
    <div><span>{PATH_LABELS[item.kind]}</span><Tag color={["directory", "file"].includes(item.status) ? "success" :
      "warning"}>{PATH_STATES[item.status]}</Tag></div>
    <code>{path ?? item.expression}</code><small>{item.name}{item.line !== null ? ` · dòng ${item.line}` : ""}</small>
  </div>;
}

export default function TrainingScriptForm({ gpus, connected, onStarted }: {
  gpus: GpuStatus | undefined; connected: boolean; onStarted: (run: string) => void;
}): React.JSX.Element {
  const [file, setFile] = useState<ScriptFile | null>(null);
  const [inspection, setInspection] = useState<ScriptInspection | null>(null);
  const [workingDirectory, setWorkingDirectory] = useState("");
  const [dataRoot, setDataRoot] = useState("");
  const [devices, setDevices] = useState<number[]>([]);
  const [environment, setEnvironment] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [checked, setChecked] = useState(false);
  const [analysing, setAnalysing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function analyse(source: ScriptFile, cwd: string | null, data: string | null, variables: Record<string,
    string>): Promise<void> {
    setAnalysing(true); setConfirmed(false); setChecked(false); setError("");
    try {
      const result = await inspectTrainingScript({
        ...source, working_directory: cwd, data_root: data, environment: variables,
      });
      setInspection(result); setWorkingDirectory(result.working_directory); setDataRoot(result.data_root ?? "");
      setChecked(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setAnalysing(false);
    }
  }
  async function read(fileToRead: File): Promise<void> {
    setError(""); setFile(null); setInspection(null); setChecked(false); setConfirmed(false);
    setWorkingDirectory(""); setDataRoot("");
    if (!fileToRead.name.endsWith(".sh") || fileToRead.size > 262144) {
      setError("Chọn file .sh UTF-8, tối đa 256 KB."); return;
    }
    try {
      const content = new TextDecoder("utf-8", { fatal: true }).decode(await fileToRead.arrayBuffer());
      const source = { filename: fileToRead.name, content };
      setFile(source); await analyse(source, null, null, parseEnvironment(environment));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
  }
  async function recheck(): Promise<void> {
    if (!file) return;
    try {
      await analyse(file, workingDirectory.trim() || null, dataRoot.trim() || null, parseEnvironment(environment));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message :
        String(reason));
    }
  }
  async function start(): Promise<void> {
    if (!file || !inspection) return;
    setBusy(true); setError("");
    try {
      const variables = parseEnvironment(environment);
      const output = inspection.paths.find((item) => item.kind === "output")?.path;
      const result = await startScriptTraining({
        ...file,
        working_directory: workingDirectory,
        data_root: dataRoot,
        gpu_devices: devices,
        environment: output && !variables.OUTPUT_DIR ? { ...variables, OUTPUT_DIR: output } : variables,
      });
      onStarted(result.run);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }
  function settingsChanged(): void { setChecked(false); setConfirmed(false); }
  const locked = busy || analysing;
  const directoryReady = inspection?.paths.find((item) => item.kind === "working_directory")?.status === "directory";
  const dataReady = inspection?.data_root_valid && inspection.data_root === dataRoot;
  const ready = !!file && checked && confirmed && directoryReady && dataReady && !!devices.length && connected &&
     !locked &&
    devices.every((index) => gpus?.gpus.some((gpu) => gpu.index === index && gpu.free));
  const paths = inspection?.paths.filter((item) => item.kind !== "working_directory" &&
     (item.kind !== "data_root" || item.path !== inspection?.data_root)) ?? [];
  return <section className="training-script-form training-card" data-testid="training-script-form">
    <div className="training-list-heading"><div><h3><CodeOutlined aria-hidden=
      "true" /> Training bằng script</h3><p>Upload file, xác nhận môi trường và chọn GPU để chạy trên Frontier.</p></div><Tag>Bash · tmux</Tag></div>
    <div className="training-script-layout">
      <div className="training-script-main">
        <label className={`training-script-upload${file ? " has-file" : ""}`} htmlFor="training-script-file">
          <span className="training-script-file-icon">{file ? <FileTextOutlined aria-hidden="true" /> :
            <UploadOutlined aria-hidden="true" />}</span>
          <span><strong>{file?.filename ?? "Chọn script training"}</strong><small>{file ? "Đổi file .sh" :
            "File .sh · UTF-8 · tối đa 256 KB"}</small></span>
          <span className="training-script-file-action">{file ? "Đổi file" : "Chọn file"}</span>
          <input className="training-script-file-input" id="training-script-file" data-testid=
            "training-script-file" type="file" accept=".sh" disabled={locked}
          onChange={(event) => { const selected = event.target.files?.[0]; if (selected) void read(selected); }}
          /></label>
        {analysing && <p role="status" className=
          "training-hint">Đang đọc script và kiểm tra đường dẫn trên Frontier…</p>}
        {file && <details className="training-advanced"><summary data-testid=
          "training-script-preview">Xem script <span>{file.content.split("\n").length} dòng</span></summary><pre
          className="training-script-preview">{file.content}</pre></details>}
        {file && <div className="training-script-fields">
          <div className="training-script-section-title"><FolderOpenOutlined aria-hidden=
            "true" /><h4>Đường dẫn & môi trường</h4><Button data-testid="training-script-inspect" icon={
            <ReloadOutlined />} loading={analysing} disabled={busy} onClick={() => { void recheck(); }}
          >Kiểm tra lại</Button></div>
          <p className=
            "training-hint">Đọc từ script và kiểm tra trên Frontier. Thư mục Data bên dưới dùng để đồng bộ lên Hub.</p>
          <div className="training-script-directories">
            <label htmlFor="training-script-cwd">Thư mục làm việc<Input id="training-script-cwd" data-testid=
              "training-script-cwd" value={workingDirectory} disabled={locked} placeholder=
              "Đọc tự động từ cd hoặc REPO_ROOT"
            onChange={(event) => { setWorkingDirectory(event.target.value); settingsChanged(); }} /><small>{
              checked ? directoryReady ? "Đã tìm thấy trên Frontier" :
                "Chưa tìm thấy thư mục; kiểm tra đường dẫn" : "Xác nhận bằng nút Kiểm tra lại"}</small></label>
            <label htmlFor="training-script-data">Data đồng bộ lên Hub<Input id="training-script-data" data-testid=
              "training-script-data" value={dataRoot} disabled={locked} placeholder=
              "Đọc tự động từ DATA_ROOT hoặc DATA_DIR"
            onChange={(event) => { setDataRoot(event.target.value); settingsChanged(); }} /><small>{checked ?
              dataReady ? "Đã tìm thấy trên Frontier" : "Cần chọn thư mục Data có images/ và labels/" :
              "Xác nhận bằng nút Kiểm tra lại"}</small></label>
          </div>
          {paths.length > 0 && <div className="training-script-paths" data-testid="training-script-paths">{
            paths.map((item, index) => <ScriptPath key={`${item.kind}-${index}`} item={item} />)}</div>}
          {inspection?.notes.map((note) => <p key={note} className="training-hint">{note}</p>)}
          <details className="training-advanced"><summary>Biến môi trường <span>Tuỳ chọn</span></summary><label
            className="training-script-env" htmlFor="training-script-env">Mỗi dòng KEY=value<Input.TextArea id=
              "training-script-env" data-testid="training-script-env" rows={4} value={environment} disabled={locked}
            placeholder={"MODEL_PATH=/home/jovyan/weights/chandra_v2_model\nOUTPUT_DIR=/home/jovyan/outputs/experiment"}
            onChange={(event) => { setEnvironment(event.target.value); settingsChanged(); }} /></label><p className=
            "training-hint">OUTPUT_DIR nhận diện được sẽ liên kết checkpoint với Model & Eval. GPU lấy từ lựa chọn bên cạnh.</p></details>
          <Checkbox data-testid="training-script-confirm" checked={confirmed} disabled={!checked || locked}
            onChange={(event) => setConfirmed(event.target.checked)}
          >Tôi xác nhận các đường dẫn và môi trường trên đúng cho lượt này.</Checkbox>
        </div>}
      </div>
      <aside className="training-script-summary"><h4>Máy & tài nguyên</h4>
        <label htmlFor="training-script-gpus">GPU<Select<number[]> mode="multiple" id="training-script-gpus"
          data-testid="training-script-gpus" value={devices} disabled={locked || !gpus}
          placeholder="Chọn card trống" onChange={setDevices} options={(gpus?.gpus ?? []).map((gpu) => ({
            value: gpu.index,
            disabled: !gpu.free,
            label: `GPU ${gpu.index} · ${gpu.name} · ${gpu.free ? "Dùng được" : "Đang bận"}`,
            "data-testid": `training-script-gpu-option-${gpu.index}`,
          }))} /></label>
        <dl><div><dt>Số tiến trình</dt><dd>{devices.length || "—"}
        </dd></div><div><dt>Chạy nền</dt><dd>tmux</dd></div><div><dt>Data → Hub</dt><dd>Song song</dd></div></dl>
        <p>GPU và số tiến trình dùng lựa chọn tại đây, thay thiết lập tương ứng trong script.</p>
        <div className="training-script-summary-status"><CheckCircleOutlined aria-hidden="true" /><span>{confirmed ?
          "Đã xác nhận cấu hình" : "Chờ xác nhận cấu hình"}</span></div>
      </aside>
    </div>
    {error && <Alert data-testid="training-script-error" type="error" showIcon message={error} />}
    <div className="training-form-actions"><code>{file ? `bash ${file.filename}` : "Upload script để bắt đầu"}
    </code><Button data-testid="training-script-start" type="primary" icon={<PlayCircleOutlined />} loading={busy}
      disabled={!ready} onClick={() => { void start(); }}>Chạy training</Button></div>
  </section>;
}
