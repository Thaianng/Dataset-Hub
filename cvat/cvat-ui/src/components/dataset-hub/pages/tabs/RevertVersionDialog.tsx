import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Button, Input, Modal, Space,
} from "antd";
import { RollbackOutlined } from "@ant-design/icons";
import { getWorkingState, revertVersion } from "../../api/client";
import { useToast } from "../../components/ui/toast";
import type { WorkingState } from "../../api/types";

export default function RevertVersionDialog({
  datasetId, sourceVersion, onClose, onReverted,
}: {
  datasetId: string; sourceVersion: string; onClose: () => void; onReverted: () => void;
}): React.JSX.Element {
  const toast = useToast();
  const [state, setState] = useState<WorkingState | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    getWorkingState(datasetId).then((value) => { if (active) setState(value); })
      .catch((reason: Error) => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, [datasetId]);
  async function submit(): Promise<void> {
    if (!state) return;
    setBusy(true); setError(null);
    try {
      await revertVersion(datasetId, sourceVersion, {
        expected_generation: state.generation,
        confirm_version:
         confirmation,
      });
      toast.success(translate("Đã khôi phục bản đang làm"),
        formatMessage("Ảnh và nhãn đã trở về {0}. Lịch sử phiên bản được giữ nguyên.", [String(sourceVersion)]));
      onReverted();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }
  return <Modal open title={<Space><RollbackOutlined />{translate("Khôi phục bản đang làm")}</Space>} getContainer={false}
    onCancel={onClose} closable={!busy} maskClosable={!busy} keyboard={!busy} footer={[
      <Button key="cancel" disabled={busy} onClick={onClose}>{translate("Hủy")}</Button>,
      <Button key="revert" type="primary" danger icon={<RollbackOutlined />} loading={busy}
        data-testid="version-revert-confirm" disabled={!state || confirmation !== sourceVersion ||
           (state.reverting_to !== null && state.reverting_to !== sourceVersion)} onClick={submit}>{`${translate("Khôi phục về")} `}{
          sourceVersion}</Button>,
    ]}>
    <Space direction="vertical" size="middle" style={{ width: "100%" }}>
      <Alert type="warning" showIcon message={formatMessage("Thay bản đang làm bằng {0}", [String(sourceVersion)])}
        description=
          {translate("Ảnh, split và nhãn sẽ trở về phiên bản này, bao gồm nhãn trong CVAT. Các thay đổi đang làm sẽ bị bỏ. Toàn bộ phiên bản đã chốt vẫn được giữ để tra cứu và so sánh.")} />
      {state?.reverting_to && <Alert type="info" showIcon message={
        formatMessage("Lần khôi phục về {0} chưa hoàn tất. Xác nhận để chạy tiếp.", [String(state.reverting_to)])} />}
      <div><label htmlFor="version-revert-name">{`${translate("Nhập")} `}<strong>{sourceVersion}</strong>{` ${translate("để xác nhận")}`}</label>
        <Input id="version-revert-name" data-testid="version-revert-name" value={confirmation}
          disabled={busy} onChange={(event) => setConfirmation(event.target.value)} autoComplete="off" /></div>
      {busy && <p role="status">{translate("Đang khôi phục dữ liệu và nhãn CVAT…")}</p>}
      {error && <Alert type="error" showIcon message={error} />}
    </Space>
  </Modal>;
}
