import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Modal, Select, Spin,
} from "antd";
import { SwapOutlined } from "@ant-design/icons";
import { previewUntouchedTransfer, transferUntouchedImages } from "../../api/client";
import type { WorkforceJob } from "../../api/client";

export default function UntouchedTransferModal({
  dataset, job, people, onClose, onTransferred,
}: {
  dataset: string; job: WorkforceJob; people: {id: number; name: string}[];
  onClose: () => void; onTransferred: (images: number, job: number) => void;
}): JSX.Element {
  const [target, setTarget] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: ["untouched-transfer", dataset, job.id],
    queryFn: () => previewUntouchedTransfer(dataset, job.id),
    staleTime: 0,
  });
  async function transfer(): Promise<void> {
    if (!target || !preview.data) return;
    setBusy(true); setError(null);
    try {
      const result = await transferUntouchedImages(dataset, job.id, preview.data.revision, target);
      onTransferred(result.images, result.job_id);
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
  }
  const failure = error ?? preview.error?.message;
  return <Modal visible title={formatMessage("Chuyển phần chưa làm · Job #{0}", [String(job.id)])} getContainer={false}
    width={600} onCancel={onClose} closable={!busy} maskClosable={!busy}
    footer={<><Button disabled={busy} onClick={onClose}>{translate("Hủy")}</Button>
      <Button type="primary" icon={<SwapOutlined />} data-testid="untouched-transfer-confirm" loading={busy}
        disabled={!target || !preview.data?.movable_images || preview.isFetching} onClick={() => {
          void transfer();
        }}>{translate("Chuyển giao")}</Button></>}>
    <div className="untouched-transfer" data-testid="untouched-transfer-panel">
      {failure && <Alert type="error" showIcon message={failure} />}
      <Spin spinning={preview.isFetching}>
        <div className="workforce-metrics">
          <div className="workforce-metric"><span>{translate("Có thể chuyển")}</span><strong data-testid=
            "untouched-transfer-count">{preview.data?.movable_images ?? "—"}</strong></div>
          <div className="workforce-metric"><span>{translate("Giữ ở job hiện tại")}</span><strong>{
            preview.data?.protected_images ?? "—"}</strong></div>
        </div>
      </Spin>
      {preview.data?.reason ? <Alert type="warning" showIcon message={preview.data.reason} /> :
        <p className=
          "workforce-secondary">{translate("Chỉ chuyển ảnh chưa sửa và chưa xác nhận đã kiểm tra. Tài liệu nhiều trang được giữ nguyên; số ảnh chuyển phụ thuộc quota còn lại của người nhận.")}</p>}
      <label htmlFor="untouched-transfer-person">{translate("Annotator nhận việc")}</label>
      <Select id="untouched-transfer-person" data-testid="untouched-transfer-person" style={{ width: "100%" }}
        value={target ?? undefined} placeholder={translate("Chọn người nhận")} showSearch optionFilterProp="label"
        disabled={busy || !preview.data?.movable_images} onChange={setTarget}
        options={people.filter((person) => person.id !== job.assignee_id).map((person) => ({
          value: person.id,
          label: person.name,
        }))} />
      <p className=
        "workforce-secondary">{translate("Người đang mở job cần tải lại sau khi chuyển giao. Nhãn đã lưu và lịch sử phiên bản được giữ lại.")}</p>
    </div>
  </Modal>;
}
