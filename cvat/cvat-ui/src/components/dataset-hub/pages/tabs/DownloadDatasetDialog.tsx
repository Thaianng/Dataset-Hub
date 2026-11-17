import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Modal, Progress, Segmented, Select,
} from "antd";
import {
  CodeOutlined, CopyOutlined, DownloadOutlined, FileZipOutlined,
} from "@ant-design/icons";
import { cancelDatasetExport, createDatasetExport, getDatasetExport } from "../../api/client";
import { useDatasetVersions } from "../../api/useDatasetQueries";
import { useCurrentUser } from "../../api/useCurrentUser";
import type { DatasetExportStatus, DatasetResponse } from "../../api/types";
import type { VersionContext } from "../versionContext";
import "./dataset-download.css";

function shellQuote(value: string): string {
  return `'${value.replace(/'/g, "'\\''")}'`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const unit = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), 4);
  return `${(bytes / (1024 ** unit)).toLocaleString(intlLocale, { maximumFractionDigits: 1 })} ${["B", "KB", "MB", "GB",
    "TB"][unit]}`;
}

export default function DownloadDatasetDialog({ dataset, initialVersionContext, onClose }: {
  dataset: DatasetResponse; initialVersionContext: VersionContext; onClose: () => void;
}): JSX.Element {
  const user = useCurrentUser();
  const [mode, setMode] = useState<"zip" | "cli">("zip");
  const [version, setVersion] = useState(initialVersionContext.kind === "frozen" ?
    initialVersionContext.dataset_version : "");
  const [job, setJob] = useState<DatasetExportStatus | null>(null);
  const downloaded = useRef<string | null>(null);
  const fileLink = useRef<HTMLAnchorElement>(null);
  const [copyError, setCopyError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const versions = useDatasetVersions(dataset.dataset_id);
  const prepare = useMutation({
    mutationFn: () => createDatasetExport(dataset.dataset_id, version || null),
    onSuccess: setJob,
  });
  const status = useQuery({
    queryKey: ["dataset-export", user?.user_id, dataset.dataset_id, job?.export_id],
    queryFn: () => getDatasetExport(dataset.dataset_id, job!.export_id),
    enabled: job !== null,
    initialData: job ?? undefined,
    refetchOnWindowFocus: false,
    retry: false,
    refetchInterval: (query) => (["queued", "building"].includes(query.state.data?.state ?? "") ? 1000 : false),
  });
  const result = status.data ?? job;
  const busy = prepare.isPending || result?.state === "queued" || result?.state === "building";
  const cancel = useMutation({
    mutationFn: () => cancelDatasetExport(dataset.dataset_id, job!.export_id),
    onSuccess:
     () => { setJob(null); onClose(); },
  });
  const selected = versions.data?.find((item) => item.dataset_version === version);
  const nImages = result?.state === "ready" ? result.n_images : selected?.member_count ?? (version ? null :
    dataset.n_assets);
  const apiUrl = window.location.origin;
  const output = `./${dataset.slug.replace(/\//g, "-")}${version ? `-${version}` : ""}`;
  const command = ["dataset-hub", `--api-url ${shellQuote(apiUrl)}`, `--dataset-id ${dataset.dataset_id}`,
    '--api-key "$DATASET_HUB_API_KEY"', `download --output ${shellQuote(output)}`, ...(version ?
      [`--version ${shellQuote(version)}`] : [])].join(" \\\n  ");
  const error = prepare.error ?? status.error ?? cancel.error;
  const progress = result?.total_bytes ? Math.min(99, Math.floor((result.processed_bytes / result.total_bytes) *
     100)) : 0;
  const downloadUrl = result?.state === "ready" ?
    `/api/dataset-hub/v1/datasets/${encodeURIComponent(dataset.dataset_id)}/exports/${encodeURIComponent(
      result.export_id)}/download` : undefined;

  useEffect(() => {
    if (downloadUrl && result && downloaded.current !== result.export_id && fileLink.current) {
      downloaded.current = result.export_id;
      fileLink.current.click();
    }
  }, [downloadUrl, result]);

  async function copyCommand(): Promise<void> {
    setCopyError(null);
    try {
      if (!navigator.clipboard) {
        throw new Error(
          translate("Trình duyệt chưa cấp quyền clipboard; chọn và sao chép lệnh bên dưới."));
      }
      await navigator.clipboard.writeText(command);
      setCopied(true);
    } catch (reason) {
      setCopyError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  return <Modal open getContainer={false} width={640} style={{ top: 24 }} className="dataset-download-dialog"
    title={<><DownloadOutlined />{` ${translate("Tải dataset")}`}</>} onCancel={onClose} closable={!busy && !cancel.isPending}
    maskClosable={!busy} keyboard={!busy} styles={{ body: { maxHeight: "calc(100dvh - 190px)", overflowY: "auto" } }}
    footer={<><Button data-testid="dataset-download-close" disabled={prepare.isPending || cancel.isPending} loading=
      {cancel.isPending}
    onClick={() => { if (busy && job) cancel.mutate(); else onClose(); }}>{busy ? translate("Huỷ đóng gói") : translate("Đóng")}</Button>
    {mode === "zip" && (downloadUrl ? <Button type="primary" icon={<DownloadOutlined />} href={downloadUrl}
      data-testid="dataset-download-file">{`${translate("Tải lại ZIP ·")} `}{formatBytes(result!.size_bytes!)}</Button> :
      <Button type="primary" icon={<FileZipOutlined />} data-testid="dataset-download-prepare" disabled={busy ||
         cancel.isPending || versions.isLoading || !!versions.error || (result !== null && ["queued",
        "building"].includes(result.state))}
      loading={busy} onClick={() => { setJob(null); prepare.reset(); prepare.mutate(); }}>{
          result?.state === "failed" ? translate("Thử lại") : translate("Tải ZIP")}</Button>)}
    {mode === "cli" && <Button type="primary" icon={<CopyOutlined />} data-testid="dataset-download-copy" onClick={
      () => { void copyCommand(); }}>{copied ? translate("Đã sao chép") : translate("Sao chép lệnh")}</Button>}</>}>
    <div className="dataset-download-body" data-testid="dataset-download-dialog">
      <a ref={fileLink} href={downloadUrl} download hidden aria-hidden="true" tabIndex={-1}>{translate("Tải dataset")}</a>
      <div className="dataset-download-name"><strong>{dataset.pretty_name}</strong><span>{dataset.owner} / {
        dataset.slug}</span></div>
      <label htmlFor="dataset-download-version">{translate("Dữ liệu cần tải")}</label>
      <Select id="dataset-download-version" data-testid="dataset-download-version" value={version} disabled={busy}
        loading={versions.isFetching}
        options={[{ value: "", label: formatMessage("Live · Dữ liệu hiện tại · {0} ảnh", [String(dataset.n_assets.toLocaleString(intlLocale))]) },
          ...(versions.data ?? []).filter((item) => item.frozen).map((item) => ({
            value: item.dataset_version,
            label: formatMessage("{0} · {1} ảnh", [String(item.dataset_version), String(item.member_count.toLocaleString(intlLocale))]),
          }))]}
        onChange={(value: string) => { setVersion(value); setJob(null); prepare.reset(); setCopied(false); }} />
      {versions.error && <Alert type="error" message={versions.error.message} showIcon />}
      <Segmented value={mode} disabled={busy} block aria-label={translate("Cách tải dataset")} data-testid="dataset-download-mode"
        options={[{ value: "zip", label: translate("ZIP trực tiếp"), icon: <FileZipOutlined /> }, {
          value: "cli",
          label:
           "CLI / Python",
          icon: <CodeOutlined />,
        }]}
        onChange={(value) => setMode(value as "zip" | "cli")} />
      {mode === "zip" ? <>
        <div className=
          "dataset-download-contents"><FileZipOutlined /><div><strong>{translate("Ảnh và nhãn trong một file ZIP")}</strong>
            <p>{nImages === null ? translate("Đang đọc số ảnh của version…") :
              formatMessage("{0} ảnh", [String(nImages.toLocaleString(intlLocale))])}{` ${translate("· Nhãn và đường dẫn theo bản đang chọn.")}`}</p></div></div>
        <ul className=
          "dataset-download-files"><li><code>images/</code><span>{translate("Ảnh gốc và cấu trúc thư mục")}</span></li><li>
            <code>annotations/</code><span>{translate("Các bộ nhãn của dữ liệu đã chọn")}</span></li><li><code>manifest.json</code>
            <span>{translate("Thông tin dataset, ánh xạ ảnh / nhãn và checksum")}</span></li></ul>
        <p className=
          "dataset-download-help">{translate("Live lấy nhãn CVAT đã lưu khi bắt đầu đóng gói. Chọn version để tải đúng bộ dữ liệu đã đóng.")}</p>
        {result && <div className="dataset-download-progress" data-testid="dataset-download-progress" aria-live=
          "polite">
          <strong>{result.state === "queued" ? translate("Đang chờ đóng gói…") : result.state === "building" ?
            translate("Đang đóng gói ZIP…") : result.state === "ready" ? translate("ZIP đã sẵn sàng") : result.state === "failed" ?
              translate("Đóng gói thất bại") : translate("Đã huỷ")}</strong>
          <Progress percent={result.state === "ready" ? 100 : progress} status={result.state === "failed" ?
            "exception" : result.state === "ready" ? "success" : "active"} />
          {result.total_files > 0 && <span>{result.processed_files.toLocaleString(intlLocale)}/{
            result.total_files.toLocaleString(intlLocale)}{` ${translate("file ·")} `}{formatBytes(result.processed_bytes)}/{
            formatBytes(result.total_bytes)}</span>}
          {result.state === "ready" && <small>{translate("Đã bắt đầu tải. Gói ZIP được giữ trong 24 giờ để tải lại.")}</small>}
        </div>}
      </> : <>
        <p className=
          "dataset-download-help">{`${translate("Dùng CLI cho bộ dữ liệu lớn hoặc tải từ server training. Cài package CLI của Hub, đặt")} `}<code>DATASET_HUB_API_KEY</code>{translate(", rồi chạy lệnh:")}</p>
        <a className="dataset-download-client" href="/api/dataset-hub/v1/client/python" data-testid=
          "dataset-download-client">{translate("Tải package CLI (.whl)")}</a>
        <pre className="dataset-download-command"><code>{command}</code></pre>
        <details className="dataset-download-python"><summary>{translate("Dùng trong Python / notebook")}</summary><pre><code>{
          `import os\nfrom storage_client.dataset_downloader import load_dataset\n\nsummary = load_dataset(\n    ${JSON.stringify(dataset.dataset_id)},\n    api_key=os.environ["DATASET_HUB_API_KEY"],\n    api_url=${JSON.stringify(apiUrl)},\n    output_dir=${JSON.stringify(output)},\n    dataset_version=${version ? JSON.stringify(version) : translate("None")},\n)\nprint(summary)\n`}</code></pre></details>
      </>}
      {(error || result?.error || copyError) && <Alert type="error" showIcon data-testid="dataset-download-error"
        message={error?.message ?? result?.error ?? copyError} />}
    </div>
  </Modal>;
}
