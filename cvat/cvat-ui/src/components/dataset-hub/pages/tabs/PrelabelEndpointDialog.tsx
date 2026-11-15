import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Drawer, Input, InputNumber, Segmented, Select, Spin,
} from "antd";
import { DeleteOutlined, ExperimentOutlined, PlayCircleOutlined, PlusOutlined } from "@ant-design/icons";
import {
  getImageUrl, getInferEndpoints, getPrelabelDefaults, previewPrelabel, searchAssets, startEndpointPrelabel,
  getPrelabelFailures, retryEndpointPrelabel,
} from "../../api/client";
import type { PrelabelPreview } from "../../api/client";
import type { DatasetResponse, PrelabelEndpointConfig, PrelabelRunResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import InferCanvas, { NO_SELECTION, useSideWidth } from "../InferCanvas";
import type { Selection } from "../InferCanvas";
import InferBlocks from "../InferBlocks";
import InferTiming from "../InferTiming";
import "../infer.css";
import "./prelabel-endpoint.css";

function savedEndpoint(key: string): string {
  try { return localStorage.getItem(key) ?? ""; } catch { return ""; }
}

export default function PrelabelEndpointDialog({
  dataset, initial, retryRunId, onClose, onStarted,
}: {
  dataset: DatasetResponse; initial: PrelabelEndpointConfig | null; onClose: () => void;
  retryRunId: string | null;
  onStarted: (run: PrelabelRunResponse) => Promise<void>;
}): React.JSX.Element {
  const user = useCurrentUser();
  const [config, setConfig] = useState<Omit<PrelabelEndpointConfig, "prompt"> & { prompt: string | null }>(() => initial ?? {
    preset: null,
    url: savedEndpoint("dh-infer-endpoint-url"),
    model: savedEndpoint("dh-infer-endpoint-model"),
    task: "object-detection",
    prompt: null,
    max_tokens: 8192,
    temperature: 0,
    concurrency: 6,
    additional_endpoints: [],
  });
  const [hash, setHash] = useState("");
  const [preview, setPreview] = useState<PrelabelPreview | null>(null);
  const [busy, setBusy] = useState<"preview" | "start" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [raw, setRaw] = useState(false);
  const [selection, setSelection] = useState<Selection>(NO_SELECTION);
  const previewAbort = useRef<AbortController | null>(null);
  useEffect(() => () => previewAbort.current?.abort(), []);
  const [width, startResize] = useSideWidth("dh-prelabel-side-width", 440);
  const presets = useQuery({ queryKey: ["mlops", "endpoints"], queryFn: getInferEndpoints, staleTime: Infinity });
  const defaults = useQuery({
    queryKey: ["dataset", user?.user_id, dataset.dataset_id, "prelabel-defaults"],
    queryFn: ({ signal }) => getPrelabelDefaults(dataset.dataset_id, signal),
    staleTime: Infinity,
  });
  const images = useQuery({
    queryKey: ["dataset", user?.user_id, dataset.dataset_id, "prelabel-samples", retryRunId],
    queryFn: async ({ signal }): Promise<{ items: { content_sha256: string; original_name: string }[] }> => (
      retryRunId ? getPrelabelFailures(retryRunId, 60, 0, signal) :
        searchAssets({ dataset_id: dataset.dataset_id, limit: 60 }, signal)),
    staleTime: Infinity,
  });
  const samples = [...new Map((images.data?.items ?? []).map((image) => [image.content_sha256, image])).values()];
  const image = hash ? samples.find((item) => item.content_sha256 === hash) : samples[0];
  const imageUrl = useQuery({
    queryKey: ["prelabel-image", user?.user_id, image?.content_sha256],
    queryFn: ({ signal }) => getImageUrl(image!.content_sha256, signal),
    enabled: !!image,
    staleTime: 60_000,
  });
  const prompt = config.prompt ?? defaults.data?.prompt ?? "";
  const ready = !!image && !!config.url.trim() && !!config.model.trim() && !!prompt.trim() && !defaults.isPending &&
    (config.additional_endpoints ?? []).every((endpoint) => /^https?:\/\//.test(endpoint.url.trim()));
  const fetchError = images.error?.message ?? presets.error?.message ?? defaults.error?.message ??
    imageUrl.error?.message;

  function change(next: Partial<PrelabelEndpointConfig>): void {
    setConfig((previous) => ({ ...previous, ...next })); setPreview(null); setError(null); setSelection(NO_SELECTION);
  }
  async function testImage(): Promise<void> {
    if (!image) return;
    setBusy("preview"); setError(null); setPreview(null); setSelection(NO_SELECTION);
    const controller = new AbortController();
    previewAbort.current = controller;
    try {
      setPreview(await previewPrelabel(dataset.dataset_id, {
        ...config, url: config.url.trim(), model: config.model.trim(), prompt,
        concurrency: config.concurrency ?? 6,
        additional_endpoints: (config.additional_endpoints ?? []).map((endpoint) => ({ ...endpoint, url: endpoint.url.trim() })),
      }, image.content_sha256, controller.signal));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally { setBusy(null); }
  }
  async function start(): Promise<void> {
    if (!preview) return;
    setBusy("start"); setError(null);
    try {
      await onStarted(await (retryRunId ? retryEndpointPrelabel(retryRunId, preview.preview_id) :
        startEndpointPrelabel(dataset.dataset_id, preview.preview_id)));
      onClose();
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally { setBusy(null); }
  }
  function select(from: Selection["from"], index: number | null): void {
    setSelection((previous) => ({ index, from, seq: previous.seq + 1 }));
  }
  return <Drawer rootClassName="dataset-hub-page" title={retryRunId ? "Thử lại ảnh Prelabel lỗi" : "Prelabel dataset"} open width="min(1560px, 100vw)" onClose={onClose}
    className="hub-prelabel-drawer" destroyOnClose maskClosable={busy === null} closable={busy !== "start"}
    footer={<div className="hub-prelabel-footer">
      <span>{preview ? retryRunId ? "Duyệt kết quả trước khi thử lại ảnh lỗi." : "Kiểm tra box và nội dung trước khi chạy toàn bộ." : "Chạy thử một ảnh để kiểm tra model và cấu hình."}
        <small>Hoàn tất Prelabel sẽ tự tạo một phiên bản dataset.</small></span>
      <Button onClick={onClose} disabled={busy === "start"}>Đóng</Button>
      <Button type="primary" icon={<PlayCircleOutlined />} data-testid="prelabel-endpoint-start" loading={busy === "start"}
        disabled={busy !== null || !preview || preview.result.truncated} onClick={() => { void start(); }}>
        {retryRunId ? "Thử lại ảnh lỗi" : "Prelabel toàn bộ"}
      </Button>
    </div>}>
    <div className="hub-prelabel-setup" data-testid="prelabel-endpoint-dialog">
      <div className="hub-prelabel-intro"><h3>{dataset.pretty_name}</h3>
        <p>{retryRunId ? "Chỉnh tham số và thử một ảnh lỗi. Các ảnh đã thành công được giữ lại." :
          "Cấu hình → Chạy thử → Prelabel dataset"}</p></div>
      {(error || fetchError) && <Alert type="error" showIcon data-testid="prelabel-endpoint-error" message={error ?? fetchError} />}
      <div className="hub-prelabel-config-grid">
      <fieldset className="hub-prelabel-fields" disabled={busy !== null}>
        <legend>Cấu hình</legend>
        <label htmlFor="prelabel-preset">Preset<Select id="prelabel-preset" data-testid="prelabel-preset"
          value={config.preset ?? ""} disabled={busy !== null} loading={presets.isPending}
          options={[{ value: "", label: "Custom endpoint" }, ...(presets.data ?? []).map((item) => ({ value: item.name, label: item.name }))]}
          onChange={(value: string) => {
            const preset = presets.data?.find((item) => item.name === value);
            change(preset ? {
              preset: preset.name,
              url: preset.url,
              model: preset.model,
              prompt: preset.prompt ?? prompt,
              max_tokens: preset.max_tokens ?? config.max_tokens,
            } : { preset: null });
          }} /></label>
        <label htmlFor="prelabel-task">Bài toán<Select id="prelabel-task" data-testid="prelabel-task"
          value={config.task} disabled={busy !== null || retryRunId !== null} options={[
            { value: "object-detection", label: "Detection · Box" }, { value: "text-detection", label: "Text detection · Box" },
            { value: "document-layout", label: "Document layout · Box" },
          ]} onChange={(value: PrelabelEndpointConfig["task"]) => change({ task: value })} /></label>
        <label htmlFor="prelabel-model">Model<Input id="prelabel-model" data-testid="prelabel-model" value={config.model}
          disabled={busy !== null || !!config.preset} maxLength={200} placeholder="Tên model, ví dụ chandra"
          onChange={(event) => change({ model: event.target.value })} /></label>
        <label htmlFor="prelabel-sample">{retryRunId ? "Ảnh lỗi để thử lại" : "Ảnh thử"} · {samples.length} ảnh đầu tiên<Select id="prelabel-sample"
          data-testid="prelabel-sample" showSearch optionFilterProp="label" value={image?.content_sha256}
          loading={images.isPending} disabled={busy !== null} placeholder="Chọn một ảnh"
          options={samples.map((item) => ({ value: item.content_sha256, label: item.original_name }))}
          onChange={(value: string) => { setHash(value); setPreview(null); setSelection(NO_SELECTION); }} /></label>
        <label htmlFor="prelabel-max-tokens">Token đầu ra tối đa<InputNumber<number> id="prelabel-max-tokens"
          data-testid="prelabel-max-tokens" value={config.max_tokens} min={1} max={32768} disabled={busy !== null}
          onChange={(value) => { if (value !== null) change({ max_tokens: value }); }} /></label>
      </fieldset>
      <fieldset className="hub-prelabel-endpoints" disabled={busy !== null}>
        <legend>Endpoint</legend>
        <div className="hub-prelabel-endpoint-summary">
          <span>{1 + (config.additional_endpoints?.length ?? 0)} URL · <strong>{(config.concurrency ?? 6) +
            (config.additional_endpoints ?? []).reduce((sum, endpoint) => sum + endpoint.concurrency, 0)} request song song</strong></span>
          <Button icon={<PlusOutlined />} data-testid="prelabel-add-endpoint"
            disabled={busy !== null || (config.additional_endpoints?.length ?? 0) >= 3}
            onClick={() => change({ additional_endpoints: [...(config.additional_endpoints ?? []), { url: "", concurrency: 8 }] })}>
            Thêm URL
          </Button>
        </div>
        <div className="hub-prelabel-endpoint-row">
          <span className="hub-prelabel-endpoint-number" aria-hidden="true">01</span>
        <label htmlFor="prelabel-url">URL<Input id="prelabel-url" data-testid="prelabel-url" value={config.url}
          disabled={busy !== null || !!config.preset} maxLength={2000} placeholder="https://host hoặc https://host/v1"
          onChange={(event) => change({ url: event.target.value })} /></label>
          <label htmlFor="prelabel-concurrency">Song song<InputNumber<number>
            id="prelabel-concurrency" data-testid="prelabel-concurrency" min={1} max={16}
            value={config.concurrency ?? 6} disabled={busy !== null}
            onChange={(value) => { if (value !== null) change({ concurrency: value }); }} /></label>
        </div>
        {(config.additional_endpoints ?? []).map((endpoint, index) => <div className="hub-prelabel-endpoint-row" key={index}>
          <span className="hub-prelabel-endpoint-number" aria-hidden="true">0{index + 2}</span>
          <label htmlFor={`prelabel-replica-${index}`}>URL {index + 2}<Input id={`prelabel-replica-${index}`}
            data-testid={`prelabel-replica-${index}`} value={endpoint.url} disabled={busy !== null}
            placeholder="https://host/v1" maxLength={2000}
            onChange={(event) => change({ additional_endpoints: config.additional_endpoints!.map((item, i) =>
              i === index ? { ...item, url: event.target.value } : item) })} /></label>
          <label htmlFor={`prelabel-replica-concurrency-${index}`}>Song song<InputNumber<number>
            id={`prelabel-replica-concurrency-${index}`} min={1} max={16} value={endpoint.concurrency}
            disabled={busy !== null} onChange={(value) => { if (value !== null) change({
              additional_endpoints: config.additional_endpoints!.map((item, i) =>
                i === index ? { ...item, concurrency: value } : item),
            }); }} /></label>
          <Button type="text" icon={<DeleteOutlined />} aria-label={`Xóa URL ${index + 2}`}
            data-testid={`prelabel-remove-endpoint-${index}`} disabled={busy !== null} onClick={() => change({
              additional_endpoints: config.additional_endpoints!.filter((_, i) => i !== index),
            })} />
        </div>)}
        <span className="hub-prelabel-endpoint-hint">Dùng chung model và prompt · Chạy thử từng URL</span>
        <details className="hub-prelabel-prompt"><summary>Prompt và xác thực</summary>
          <label htmlFor="prelabel-prompt">Prompt<Input.TextArea id="prelabel-prompt" data-testid="prelabel-prompt"
            value={prompt} rows={5} maxLength={16000} onChange={(event) => change({
              prompt: event.target.value,
            })} /></label>
          <p>Endpoint cần API key: chọn preset đã được cấu hình trên server.</p>
        </details>
      </fieldset>
      </div>
      <div className="hub-prelabel-test-heading"><div><h3>Kết quả thử</h3>
        <p>{preview ? `${preview.result.regions.length} box · Kết quả thử chưa được lưu vào nhãn dataset.` : "Chọn ảnh và chạy thử để kiểm tra nhãn."}</p></div>
      <Button icon={<ExperimentOutlined />} data-testid="prelabel-preview" type="primary" disabled={!ready || busy !== null}
        loading={busy === "preview"} onClick={() => { void testImage(); }}>{preview ? "Chạy thử lại" : "Chạy thử 1 ảnh"}</Button></div>
      {preview?.result.truncated && <Alert type="warning" showIcon data-testid="prelabel-preview-truncated"
        message="Kết quả bị cắt ở giới hạn token. Tăng giới hạn và chạy thử lại trước khi Prelabel toàn bộ." />}
      <div className="infer-playground hub-prelabel-preview" style={{ "--infer-side": `${width}px` } as CSSProperties}>
        {imageUrl.data && image ? <InferCanvas url={imageUrl.data.url} alt={image.original_name}
          regions={preview?.result.regions ?? []} selection={selection} onSelect={(index) => select("canvas", index)} /> :
          <div className="infer-canvas-loading">{images.isPending ? <Spin /> : "Dataset chưa có ảnh để chạy thử."}</div>}
        <div className="infer-resizer" role="separator" aria-orientation="vertical" aria-label="Đổi độ rộng kết quả" onPointerDown={startResize} />
        <aside className="infer-side" data-testid="prelabel-preview-result">
          <div className="infer-inspector-head"><div className="infer-inspector-title">
            <Segmented className="cvat-annotation-view-switch" size="small" value={raw ? "raw" : "rendered"}
              aria-label="Cách hiển thị kết quả" options={[{ value: "rendered", label: "Hiển thị" }, { value: "raw", label: "Raw" }]}
              onChange={(value) => setRaw(value === "raw")} />
            {preview && <InferTiming result={preview.result} />}
          </div></div>
          {busy === "preview" ? <div className="hub-prelabel-result-state" role="status"><Spin /><p>Đang chạy ảnh thử…</p></div> :
            preview ? <InferBlocks regions={preview.result.regions} selection={selection} onSelect={(index) => select("list", index)} raw={raw} /> :
              <div className="hub-prelabel-result-state"><ExperimentOutlined /><p>Box và nội dung sẽ hiện tại đây sau khi chạy thử.</p></div>}
        </aside>
      </div>
    </div>
  </Drawer>;
}
