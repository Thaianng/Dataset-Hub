import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  CheckOutlined, CloseOutlined, DownloadOutlined, StopOutlined,
} from "@ant-design/icons";
import {
  Button, Input, Modal, Alert,
} from "antd";
import { getDatasetVersionRelease, reviewDatasetVersion } from "../../api/client";
import type { VersionResponse } from "../../api/types";

export default function VersionReleaseActions({ item, isAdmin, onReviewed }: {
  item: VersionResponse; isAdmin: boolean; onReviewed: () => void;
}): React.JSX.Element {
  const [decision, setDecision] = useState<"approved" | "rejected" | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [training, setTraining] = useState(false);
  const reviewNoteId = `version-review-note-${encodeURIComponent(item.dataset_version)}`;

  async function submit(): Promise<void> {
    if (decision === null) return;
    setBusy(true); setError(null);
    try {
      await reviewDatasetVersion(item.dataset_id, item.dataset_version, {
        status: decision, expected_status: item.release_status, note,
      });
      setDecision(null); setNote(""); onReviewed();
      window.dispatchEvent(new Event("hub-version-reviewed"));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }

  async function useForTraining(): Promise<void> {
    setBusy(true); setError(null);
    try {
      await getDatasetVersionRelease(item.dataset_id, item.dataset_version);
      setTraining(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally {
      setBusy(false);
    }
  }

  const releasePath =
    `/v1/datasets/${encodeURIComponent(item.dataset_id)}/versions/${encodeURIComponent(item.dataset_version)}/release`;
  const script = `import os
import requests
from storage_client.dataset_downloader import load_dataset

api_url = ${JSON.stringify(window.location.origin)}
api_key = os.environ["DATASET_HUB_API_KEY"]
release = requests.get(api_url + ${JSON.stringify(releasePath)},
    headers={"X-API-Key": api_key}, timeout=30)
release.raise_for_status()  # Stop if approval has been withdrawn.

summary = load_dataset(
    ${JSON.stringify(item.dataset_id)},
    dataset_version=${JSON.stringify(item.dataset_version)},
    api_url=api_url, api_key=api_key,
    output_dir=${JSON.stringify(`./dataset-${item.dataset_id}-${encodeURIComponent(item.dataset_version)}`)},
)
print(summary.images_dir, summary.annotations_dir)
`;

  return <>
    <button type="button" className="btn" data-testid={`version-train-${item.dataset_version}`}
      title={item.release_status !== "approved" ? translate("Phiên bản cần được duyệt để dùng cho train") : undefined}
      disabled={busy || item.release_status !== "approved"} onClick={() => { void useForTraining(); }}
    ><DownloadOutlined />{` ${translate("Dùng cho train")}`}</button>
    <div className="version-release-controls">
      {isAdmin && item.release_status !== "approved" && <button type="button" className="btn primary"
        data-testid={`version-approve-${item.dataset_version}`} disabled={busy}
        onClick={() => { setError(null); setNote(""); setDecision("approved"); }}
      ><CheckOutlined />{` ${translate("Duyệt phiên bản")}`}</button>}
      {isAdmin && item.release_status !== "rejected" && <button type="button" className="btn version-review-secondary"
        title={item.release_status === "approved" ? translate("Thu hồi phê duyệt") : translate("Từ chối phiên bản")}
        aria-label={item.release_status === "approved" ? translate("Thu hồi phê duyệt") : translate("Từ chối phiên bản")}
        data-testid={`version-reject-${item.dataset_version}`} disabled={busy}
        onClick={() => { setError(null); setNote(""); setDecision("rejected"); }}>
        {item.release_status === "approved" ? <StopOutlined /> : <CloseOutlined />}
        {item.release_status === "approved" ? translate("Thu hồi") : translate("Từ chối")}</button>}
    </div>
    {error && decision === null && <p role="alert">{error}</p>}
    <Modal open={decision !== null} getContainer={false} destroyOnClose title={`${decision === "approved" ?
      translate("Duyệt") : translate("Từ chối / thu hồi")} ${item.dataset_version}`}
    onCancel={() => { if (!busy) setDecision(null); }} closable={!busy} maskClosable={!busy}
    footer={<Button type="primary" data-testid="version-review-confirm" loading={busy}
      disabled={decision === "rejected" && !note.trim()} onClick={() => { void submit(); }}>{translate("Xác nhận")}</Button>}>
      <p>{`${translate("Áp dụng riêng cho")} `}{item.member_count.toLocaleString(intlLocale)}{` ${translate("ảnh và nhãn đã chốt trong phiên bản này.")}`}</p>
      {item.pending_annotation_sets !== null && item.pending_annotation_sets > 0 && <Alert type="warning" showIcon
        message={translate("Bản này chứa nhãn chưa duyệt lúc chốt. Duyệt phiên bản sẽ cho phép dùng cả những nhãn đó để train.")} />}
      <label htmlFor={reviewNoteId}>{decision === "rejected" ? translate("Lý do (bắt buộc)") : translate("Ghi chú")}</label>
      <Input.TextArea id={reviewNoteId} data-testid={reviewNoteId} value={note} maxLength={4096} rows={3}
        disabled={busy} onChange={(event) => setNote(event.target.value)} />
      {error && <Alert type="error" message={error} showIcon />}
    </Modal>
    <Modal open={training} getContainer={false} title={formatMessage("Dùng {0} cho train", [String(item.dataset_version)])}
      onCancel={() => setTraining(false)} footer={null} width={760}>
      <p>{translate("Chạy trong môi trường đã cài Dataset Hub client. Mã kiểm tra phê duyệt trước khi tải đúng phiên bản.")}</p>
      <pre style={{ overflowX: "auto", padding: 16, background: "var(--color-surface-sunken)" }} data-testid=
        "version-training-code">{script}</pre>
    </Modal>
  </>;
}
