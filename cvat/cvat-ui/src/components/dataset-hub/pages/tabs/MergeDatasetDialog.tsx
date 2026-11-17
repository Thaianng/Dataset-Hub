import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Input, Modal, Select,
} from "antd";
import { MergeCellsOutlined } from "@ant-design/icons";
import { mergeDatasets, previewDatasetMerge, searchDatasets } from "../../api/client";
import type { DatasetMergePreview, DatasetResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import { uuid4 } from "../../uuid";
import "./dataset-merge.css";

export default function MergeDatasetDialog({ dataset, onClose, onMerged }: {
  dataset: DatasetResponse;
  onClose: () => void;
  onMerged: (dataset: DatasetResponse) => void;
}): JSX.Element {
  const user = useCurrentUser();
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [source, setSource] = useState<string | null>(null);
  const [preview, setPreview] = useState<DatasetMergePreview | null>(null);
  const [name, setName] = useState(formatMessage("{0} · Gộp", [String(dataset.pretty_name)]));
  const [slug, setSlug] = useState(`${dataset.slug}-merged`);
  const [preferred, setPreferred] = useState(dataset.dataset_id);
  const [destinationId] = useState(uuid4);
  const candidates = useQuery({
    queryKey: ["merge-candidates", user?.user_id, search],
    queryFn: ({ signal }) => searchDatasets({ query: search || null, limit: 20, offset: 0 }, signal),
    refetchOnWindowFocus: false,
  });
  const inspect = useMutation({
    mutationFn: () => previewDatasetMerge([dataset.dataset_id, source!]),
    onSuccess:
     setPreview,
  });
  const merge = useMutation({
    mutationFn: () => mergeDatasets({
      dataset_id: destinationId,
      source_ids: [dataset.dataset_id, source!],
      preferred_source_id: preferred,
      expected_revisions: Object.fromEntries(preview!.sources.map((item) => [item.dataset_id,
        item.working_content_revision])),
      slug: slug.trim(),
      pretty_name: name.trim(),
    }),
    onSuccess: (next) => {
      void client.invalidateQueries({ queryKey: ["hub", user?.user_id, "catalog"] });
      void client.invalidateQueries({ queryKey: ["dataset-links"] });
      onMerged(next);
    },
  });
  const busy = inspect.isPending || merge.isPending;
  const error = inspect.error ?? merge.error ?? candidates.error;
  return <Modal open getContainer={false} width={680} style={{ top: 24 }}
    styles={{ body: { maxHeight: "calc(100dvh - 190px)", overflowY: "auto", paddingRight: 4 } }} title={
      <><MergeCellsOutlined />{` ${translate("Gộp hai dataset")}`}</>} onCancel={onClose}
    closable={!busy} maskClosable={!busy} keyboard={!busy} className="dataset-merge-dialog"
    footer={<><Button disabled={busy} onClick={onClose}>{translate("Hủy")}</Button>
      <Button data-testid="dataset-merge-preview" disabled={!source || busy} loading={inspect.isPending}
        onClick={() => { merge.reset(); setPreview(null); inspect.mutate(); }}>{translate("Kiểm tra dữ liệu")}</Button>
      <Button type="primary" data-testid="dataset-merge-submit" disabled={!preview || !name.trim() ||
         !slug.trim() || busy}
      loading={merge.isPending} onClick={() => merge.mutate()}>{translate("Tạo dataset gộp")}</Button></>}>
    <div className="dataset-merge-body" data-testid="dataset-merge-dialog">
      <p>{translate("Hợp nhất ảnh và nhãn thành một dataset mới. Hai bộ nguồn, phiên bản và task CVAT hiện có được giữ lại.")}</p>
      <div className="dataset-merge-source"><span>{translate("Dataset nguồn 1")}</span><strong>{dataset.pretty_name}
      </strong><small>{dataset.owner} / {dataset.slug}</small></div>
      <label htmlFor="dataset-merge-search">{translate("Tìm dataset nguồn 2")}</label>
      <Input.Search id="dataset-merge-search" data-testid="dataset-merge-search" placeholder={translate("Tên, slug hoặc chủ sở hữu")}
        disabled={busy} enterButton="Tìm" onSearch={setSearch} />
      <Select aria-label={translate("Dataset nguồn 2")} data-testid="dataset-merge-source" placeholder={translate("Chọn dataset để gộp")}
        value={source} disabled={busy} loading={candidates.isFetching}
        options={candidates.data?.items.filter((item) => item.dataset_id !== dataset.dataset_id)
          .map((item) => ({ value: item.dataset_id, label: `${item.pretty_name} · ${item.owner}` }))}
        onChange={(value: string) => { setSource(value); setPreview(null); inspect.reset(); merge.reset(); }} />
      <small>{translate("Hiển thị tối đa 20 kết quả. Cần quyền chỉnh sửa cả hai dataset.")}</small>
      {error && <Alert type="error" showIcon message={error.message} data-testid="dataset-merge-error" />}
      {preview && <>
        <div className="dataset-merge-summary" data-testid="dataset-merge-summary">
          <strong>{preview.n_assets.toLocaleString(intlLocale)}{` ${translate("ảnh sau gộp")}`}</strong>
          <span>{preview.duplicate_images.toLocaleString(intlLocale)}{` ${translate("ảnh trùng nội dung được gộp thành một bản.")}`}</span>
          <span>{preview.sources.reduce((total, item) => total + item.cvat_tasks,
            0)}{` ${translate("task CVAT nguồn đã được kiểm tra và đồng bộ nhãn đã lưu.")}`}</span>
        </div>
        <label htmlFor="dataset-merge-name">{translate("Tên dataset mới")}</label>
        <Input id="dataset-merge-name" data-testid="dataset-merge-name" value={name} maxLength={256}
          disabled={busy} onChange={(event) => setName(event.target.value)} />
        <label htmlFor="dataset-merge-slug">{translate("Slug")}</label>
        <Input id="dataset-merge-slug" data-testid="dataset-merge-slug" value={slug}
          disabled={busy} onChange={(event) => setSlug(event.target.value)} />
        <label htmlFor="dataset-merge-preferred">{translate("Nguồn ưu tiên khi trùng ảnh / task")}</label>
        <select id="dataset-merge-preferred" data-testid="dataset-merge-preferred" value={preferred} disabled={busy}
          onChange={(event) => setPreferred(event.target.value)}>
          {preview.sources.map((item) => <option value={item.dataset_id} key={item.dataset_id}>{item.pretty_name}
          </option>)}
        </select>
        <small>{
          preview.overlapping_label_tasks}{` ${translate("cặp ảnh/task có nhãn ở cả hai nguồn. Giữ nhãn của nguồn ưu tiên cho các cặp này; task chỉ có ở một nguồn vẫn được giữ. Thông tin ảnh trùng cũng lấy từ nguồn ưu tiên.")}`}</small>
        <Alert type="info" showIcon message={translate("CVAT của dataset mới")} description=
          {translate("Nhãn đã lưu được đưa vào bộ mới. Thay đổi chưa lưu trong CVAT không được gộp. Để tiếp tục gán nhãn, mở Nhân sự trong dataset mới và tạo job CVAT riêng. Bản gộp là bản nháp, không tự chia sẻ quyền truy cập của các bộ nguồn.")} />
      </>}
    </div>
  </Modal>;
}
