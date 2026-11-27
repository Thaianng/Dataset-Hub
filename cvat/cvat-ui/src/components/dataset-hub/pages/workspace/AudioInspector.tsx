import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Empty, Modal, Spin, Tabs, Tag,
} from "antd";
import {
  DeleteOutlined, LeftOutlined, ReloadOutlined, RightOutlined,
} from "@ant-design/icons";
import { useCurrentUser } from "../../api/useCurrentUser";
import { getImageWorkspace } from "../../api/client";
import type { AliasItem, ImageLabels, VersionResponse } from "../../api/types";
import ImageLabelHistory from "./ImageLabelHistory";
import UpdateDatasetDialog from "./UpdateDatasetDialog";
import { formatDuration, formatSampleRate } from "./audioFormat";

/** The whole-file transcript of an ASR record; other record shapes are shown raw. */
function transcriptText(entry: ImageLabels): string | null {
  const { label } = entry;
  if (label !== null && typeof label === "object" && !Array.isArray(label) && typeof label.text === "string") {
    return label.text;
  }
  return null;
}

/**
 * A recording opened from the Dataset viewer: play it, read its transcript, browse label history.
 * Audio uses the same per-asset workspace API as images, so live and frozen versions behave alike.
 */
export default function AudioInspector({
  datasetId, item, version: initialVersion, versions, onClose, onPrevious, onNext, onUpdated,
}: {
  datasetId: string; item: AliasItem; version: string | null; versions: VersionResponse[];
  onClose: () => void; onPrevious: (() => void) | null; onNext: (() => void) | null; onUpdated: () => void;
}): React.JSX.Element {
  const [version, setVersion] = useState<string | null>(initialVersion);
  const [tab, setTab] = useState("labels");
  const [removing, setRemoving] = useState(false);
  const [playbackError, setPlaybackError] = useState(false);
  const user = useCurrentUser();
  const workspace = useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "image-workspace", item.content_sha256, version],
    queryFn: ({ signal }) => getImageWorkspace(datasetId, item.content_sha256, version, null, null, signal),
    enabled: tab === "labels",
    staleTime: version === null ? 0 : 30_000,
    refetchOnWindowFocus: false,
  });
  const { data } = workspace;
  const labels = data?.labels ?? [];
  const details = [
    item.duration_ms ? formatDuration(item.duration_ms) : null,
    item.sample_rate ? formatSampleRate(item.sample_rate) : null,
    item.channels ? formatMessage("{0} kênh", [String(item.channels)]) : null,
    item.mime,
  ].filter((value): value is string => value !== null);

  return <Modal open getContainer={false} footer={null} onCancel={onClose} width="min(960px, 94vw)"
    style={{ top: 24 }} className="hub-image-inspector hub-audio-inspector"
    title={<div className="hub-inspector-title"><strong>{item.original_name}</strong>
      <Tag>{translate("Âm thanh")}</Tag></div>}>
    <div className="hub-inspector-toolbar">
      <div>
        <Button icon={<LeftOutlined />} aria-label={translate("File trước")} data-testid="image-previous"
          disabled={onPrevious === null} onClick={() => onPrevious?.()} />
        <Button icon={<RightOutlined />} aria-label={translate("File sau")} data-testid="image-next"
          disabled={onNext === null} onClick={() => onNext?.()} />
        <span data-testid="audio-details">{details.join(" · ")}</span>
        {tab === "labels" && <label className="hub-image-version">{translate("Phiên bản")}
          <select aria-label={translate("Phiên bản nhãn")} data-testid="image-view-version" value={version ?? ""}
            onChange={(event) => setVersion(event.target.value || null)}>
            <option value="">{translate("Bản đang làm")}</option>
            {versions.map((entry) => <option key={entry.dataset_version} value={entry.dataset_version}>{
              entry.dataset_version}</option>)}
          </select>
        </label>}
      </div>
      <div>
        {tab === "labels" && data?.can_edit && <Button danger icon={<DeleteOutlined />} data-testid="image-remove"
          onClick={() => setRemoving(true)}>{translate("Xóa file")}</Button>}
        <Button icon={<ReloadOutlined />} data-testid="image-refresh" loading={workspace.isFetching}
          onClick={() => { void workspace.refetch(); }}>{translate("Làm mới")}</Button>
      </div>
    </div>
    <div className="hub-audio-player">
      {/* preload=metadata: the browser reads only the header until play; seeking uses HTTP range requests.
          The transcript below is the text alternative; there is no timed caption track to attach. */}
      {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
      <audio key={item.url} controls preload="metadata" src={item.url} data-testid="audio-player"
        onError={() => setPlaybackError(true)} onLoadedMetadata={() => setPlaybackError(false)} />
      {playbackError && <Alert type="warning" showIcon data-testid="audio-playback-error" message={
        translate("Trình duyệt không phát được định dạng này")} description={
        formatMessage("Tải file về để nghe bằng ứng dụng khác ({0}).", [item.mime])} />}
    </div>
    {version && <div className="hub-inspector-readonly">{
      translate("Phiên bản đã chốt · Chỉ xem · Nhãn giữ nguyên tại thời điểm tạo phiên bản")}</div>}
    <Tabs className="hub-inspector-tabs" activeKey={tab} onChange={setTab} items={[
      { key: "labels", label: <span data-testid="image-tab-labels">{translate("Transcript")}</span> },
      { key: "history", label: <span data-testid="image-tab-history">{translate("Lịch sử nhãn")}</span> },
    ]} />
    {removing && <UpdateDatasetDialog datasetId={datasetId} removeHashes={[item.content_sha256]}
      onClose={() => setRemoving(false)} onUpdated={() => { onClose(); onUpdated(); }} />}
    {tab === "history" ? <ImageLabelHistory datasetId={datasetId} item={item} /> :
      <div className="hub-audio-transcripts" data-testid="audio-transcripts">
        {workspace.error && <Alert type="error" showIcon message={translate("Không tải được chi tiết nhãn")}
          description={workspace.error.message} />}
        {workspace.isPending && <Spin />}
        {data && labels.length === 0 && <Empty description={translate("File này chưa có transcript.")} />}
        {labels.map((entry) => {
          const text = transcriptText(entry);
          return <article key={entry.annotation_set_id} className="hub-audio-transcript">
            <header>
              <Tag>{entry.task}</Tag>
              <span>{entry.created_by}</span>
              <span>{entry.review_status}</span>
            </header>
            {text === null ? <pre>{JSON.stringify(entry.label, null, 2)}</pre> :
              text === "" ? <p className="hub-audio-silence">{translate("(không có lời)")}</p> :
                <p data-testid="audio-transcript-text">{text}</p>}
          </article>;
        })}
      </div>}
  </Modal>;
}
