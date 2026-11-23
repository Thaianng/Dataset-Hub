import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import {
  Alert, Button, Modal, Select, message,
} from "antd";
import { DeleteOutlined, FileImageOutlined, FileTextOutlined } from "@ant-design/icons";
import {
  applyWorkspaceUpdate, commitAnnotation, commitIngest, getDataset, getWorkingState, listTasks,
  resumeWorkspaceUpdate, uploadDirect, validateAnnotation,
} from "../../api/client";
import type { TaskInfo, WorkingState } from "../../api/types";
import AnnotationGuide from "../../components/AnnotationGuide";
import { uuid4 } from "../../uuid";

export default function UpdateDatasetDialog({
  datasetId, removeHashes, onClose, onUpdated,
}: {
  datasetId: string; removeHashes: string[]; onClose: () => void; onUpdated: () => void;
}): React.JSX.Element {
  const removing = removeHashes.length > 0;
  const [images, setImages] = useState<File[]>([]);
  const [labels, setLabels] = useState<File | null>(null);
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [task, setTask] = useState("object-detection");
  const [format, setFormat] = useState("coco");
  const activeTask = tasks.find((entry) => entry.task === task);
  const activeFormat = activeTask?.formats.find((entry) => entry.annotation_format === format);
  const [state, setState] = useState<WorkingState | null>(null);
  const [hasVersion, setHasVersion] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState("");
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    Promise.all([getWorkingState(datasetId), listTasks(), getDataset(datasetId, controller.signal)]).then(([working,
      definitions, dataset]) => {
      if (active) {
        setState(working); setTasks(definitions); setHasVersion(dataset.n_frozen_versions > 0);
        const selected = definitions.find((entry) => entry.task === dataset.task_categories[0]);
        if (selected) { setTask(selected.task); setFormat(selected.default_format); }
      }
    }).catch((reason) => { if (active) setError(String(reason)); });
    return () => { active = false; controller.abort(); };
  }, [datasetId]);

  async function submit(): Promise<void> {
    if (!state) return;
    setBusy(true); setError(null);
    try {
      if (state.reverting_to?.startsWith("@update/")) {
        await resumeWorkspaceUpdate(datasetId, state.reverting_to.slice(8));
      } else {
        for (let offset = 0; offset < images.length; offset += 20) {
          setProgress(formatMessage("Đang cập nhật ảnh {0}–{1}/{2}", [String(offset + 1), String(Math.min(offset + 20, images.length)), String(images.length)]));
          const landed = await uploadDirect(datasetId, "workspace-upload", images.slice(offset, offset + 20), false);
          const report = await commitIngest({
            dataset_id: datasetId,
            batch_id: uuid4(),
            source_system: "workspace-upload",
            items: landed.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
          });
          const failed = report.items.filter((item) => item.status === "quarantined");
          if (failed.length) {
            throw new Error(formatMessage("Có {0} ảnh bị loại: {1}. Các ảnh hợp lệ đã vào bản đang làm.", [String(failed.length), String(failed.map((item) => item.error).join(
              "; "))]));
          }
        }
        const identifiers: string[] = [];
        if (labels) {
          if (!activeFormat) throw new Error(translate("Chọn tác vụ và định dạng nhãn trước khi upload."));
          setProgress(translate("Đang kiểm tra và cập nhật nhãn"));
          const landed = await uploadDirect(datasetId, "workspace-upload", [labels], false);
          const file = landed.items[0];
          if (!file) throw new Error(translate("Upload nhãn không trả về file đã lưu."));
          const validation = await validateAnnotation({
            dataset_id: datasetId,
            task,
            annotation_format: format,
            landing_key: file.landing_key,
            original_name:
               file.original_name,
          });
          if (!validation.supported ||
             !validation.fits) throw new Error(formatMessage("Nhãn không khớp ảnh: {0}", [String(JSON.stringify(validation))]));
          const annotation = await commitAnnotation({
            annotation_set_id: uuid4(),
            dataset_id: datasetId,
            task,
            annotation_format: format,
            media_type: activeFormat.media_type,
            source_system: "workspace-upload",
            landing_key: file.landing_key,
            original_name: file.original_name,
            created_by: "workspace",
            assets: validation.matched_hashes,
            metadata: {},
          });
          identifiers.push(annotation.annotation_set_id);
        }
        setProgress(translate("Đang áp dụng thay đổi và đồng bộ các task CVAT"));
        await applyWorkspaceUpdate(datasetId, {
          update_id: uuid4(),
          expected_generation: state.generation,
          remove_hashes: removeHashes,
          annotation_set_ids: identifiers,
        });
      }
      message.success(removing ? formatMessage("Đã xóa {0} ảnh khỏi bản đang làm.", [String(removeHashes.length)]) :
        translate("Đã cập nhật bản đang làm; các phiên bản đã chốt giữ nguyên."));
      onUpdated();
    } catch (reason) {
      setError(String(reason));
      try { setState(await getWorkingState(datasetId)); } catch (refreshError) {
        setError(formatMessage("{0}. Không đọc được trạng thái cập nhật: {1}", [String(String(reason)), String(String(refreshError))]));
      }
    } finally { setBusy(false); setProgress(""); }
  }

  const pending = state?.reverting_to?.startsWith("@update/");
  const unversioned = state !== null && !hasVersion;
  return <Modal open width={640} className="hub-workspace-update-dialog" data-testid="workspace-update-dialog"
    title={removing ? formatMessage("Xóa {0} ảnh khỏi bản đang làm", [String(removeHashes.length)]) : translate("Cập nhật ảnh và nhãn")} getContainer={false}
    onCancel={onClose} closable={!busy} maskClosable={!busy}
    footer={<><Button data-testid="workspace-update-cancel" onClick={onClose} disabled={busy}>{translate("Hủy")}</Button><Button
      type="primary" danger={removing} icon={removing ? <DeleteOutlined /> : undefined} loading={busy} data-testid=
        "workspace-update-submit"
      disabled={!state || (!!state.reverting_to && !pending) || (!pending && !removing && !images.length && !labels)}
      onClick={() => { void submit(); }}>{pending ? translate("Tiếp tục cập nhật") : removing ?
        formatMessage("Xóa {0} ảnh", [String(removeHashes.length)]) : translate("Áp dụng thay đổi")}</Button></>}>
    {removing ? <Alert type="warning" showIcon data-testid={unversioned ? "image-remove-no-version" :
      "image-remove-version-info"}
    message={unversioned ? translate("Dataset chưa có phiên bản để khôi phục") : translate("Xóa ảnh khỏi bản đang làm")}
    description={<><div>{unversioned ?
      translate("Ảnh và nhãn sẽ bị loại khỏi bản đang làm và các task CVAT. Hãy tạo phiên bản đầu tiên trong tab Phiên bản trước khi xóa để có mốc khôi phục bằng revert.") :
      translate("Ảnh sẽ bị loại khỏi bản đang làm và các task CVAT. Các phiên bản đã chốt giữ nguyên ảnh và nhãn tại thời điểm chốt.")}</div>
    {unversioned && <Button size="small" style={{ marginTop: 12 }} data-testid="image-remove-open-versions" href={
      `/datasets/${datasetId}?tab=versions`}>{translate("Tạo phiên bản trước")}</Button>}</>} /> :
      <div className="hub-workspace-upload">
        <section className="hub-workspace-upload-section"><h4><FileImageOutlined />{` ${translate("Ảnh")}`}</h4>
          <label>{translate("Thêm ảnh hoặc thay thế ảnh cùng tên")}<input type={"file"} multiple accept="image/*" data-testid="workspace-update-images" disabled={busy ||
               !!pending}
          onChange={(event) => setImages(Array.from(event.target.files ?? []))} /></label>
        </section>
        <section className=
          "hub-workspace-upload-section"><h4><FileTextOutlined />{` ${translate("Nhãn")} `}<small>{translate("Không bắt buộc")}</small></h4>
          <label>{`${translate("File nhãn")} `}{activeFormat?.label}
            <input type={"file"} accept={activeFormat?.file_extensions.join(",")} data-testid=
              "workspace-update-labels" disabled={busy || !!pending}
            onChange={(event) => setLabels(event.target.files?.[0] ?? null)} /></label>
          <label>{translate("Tác vụ nhãn")}<Select aria-label={translate("Tác vụ nhãn")} data-testid="workspace-update-task" value={task}
            disabled={busy || !!pending}
            onChange={(value) => {
              setTask(value); setLabels(null); const selected = tasks.find((entry) => entry.task === value);
              if (selected) setFormat(selected.default_format);
            }} options={
              tasks.filter((entry) => entry.selectable || entry.task === task)
                .map((entry) => ({ value: entry.task, label: entry.label }))} /></label>
          <label>{translate("Định dạng")}<Select data-testid="workspace-update-format" value={format} disabled={busy || !!pending}
            onChange={(value) => { setFormat(value); setLabels(null); }}
            options={activeTask?.formats.map((entry) => ({
              value: entry.annotation_format, label: entry.label,
            }))} /></label>
          {activeTask && <AnnotationGuide key={task} task={activeTask} />}
          <small>{translate("Chỉ cập nhật nhãn của các ảnh có trong file.")}</small></section>
      </div>}
    {pending && <Alert type="warning" message=
      {translate("Có cập nhật chưa hoàn tất. Tiếp tục để đồng bộ lại đúng dữ liệu đã nhận.")} />}
    {progress && <p role="status">{progress}</p>}
    {error && <Alert type="error" showIcon message={translate("Chưa hoàn tất cập nhật")} description={error} />}
  </Modal>;
}
