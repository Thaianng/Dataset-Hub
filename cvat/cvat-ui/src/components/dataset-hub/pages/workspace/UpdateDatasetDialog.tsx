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
        const selected = definitions.find((entry) => dataset.task_categories.includes(entry.task));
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
          setProgress(`Đang cập nhật ảnh ${offset + 1}–${Math.min(offset + 20, images.length)}/${images.length}`);
          const landed = await uploadDirect(datasetId, "workspace-upload", images.slice(offset, offset + 20), false);
          const report = await commitIngest({
            dataset_id: datasetId,
            batch_id: uuid4(),
            source_system: "workspace-upload",
            items: landed.items.map(({ landing_key, original_name }) => ({ landing_key, original_name })),
          });
          const failed = report.items.filter((item) => item.status === "quarantined");
          if (failed.length) {
            throw new Error(`Có ${failed.length} ảnh bị loại: ${failed.map((item) => item.error).join(
              "; ")}. Các ảnh hợp lệ đã vào bản đang làm.`);
          }
        }
        const identifiers: string[] = [];
        if (labels) {
          if (!activeFormat) throw new Error("Chọn tác vụ và định dạng nhãn trước khi upload.");
          setProgress("Đang kiểm tra và cập nhật nhãn");
          const landed = await uploadDirect(datasetId, "workspace-upload", [labels], false);
          const file = landed.items[0];
          if (!file) throw new Error("Upload nhãn không trả về file đã lưu.");
          const validation = await validateAnnotation({
            dataset_id: datasetId,
            task,
            annotation_format: format,
            landing_key: file.landing_key,
            original_name:
               file.original_name,
          });
          if (!validation.supported ||
             !validation.fits) throw new Error(`Nhãn không khớp ảnh: ${JSON.stringify(validation)}`);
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
        setProgress("Đang áp dụng thay đổi và đồng bộ các task CVAT");
        await applyWorkspaceUpdate(datasetId, {
          update_id: uuid4(),
          expected_generation: state.generation,
          remove_hashes: removeHashes,
          annotation_set_ids: identifiers,
        });
      }
      message.success(removing ? `Đã xóa ${removeHashes.length} ảnh khỏi bản đang làm.` :
        "Đã cập nhật bản đang làm; các phiên bản đã chốt giữ nguyên.");
      onUpdated();
    } catch (reason) {
      setError(String(reason));
      try { setState(await getWorkingState(datasetId)); } catch (refreshError) {
        setError(`${String(reason)}. Không đọc được trạng thái cập nhật: ${String(refreshError)}`);
      }
    } finally { setBusy(false); setProgress(""); }
  }

  const pending = state?.reverting_to?.startsWith("@update/");
  const unversioned = state !== null && !hasVersion;
  return <Modal open width={640} className="hub-workspace-update-dialog" data-testid="workspace-update-dialog"
    title={removing ? `Xóa ${removeHashes.length} ảnh khỏi bản đang làm` : "Cập nhật ảnh và nhãn"} getContainer={false}
    onCancel={onClose} closable={!busy} maskClosable={!busy}
    footer={<><Button data-testid="workspace-update-cancel" onClick={onClose} disabled={busy}>Hủy</Button><Button
      type="primary" danger={removing} icon={removing ? <DeleteOutlined /> : undefined} loading={busy} data-testid=
        "workspace-update-submit"
      disabled={!state || (!!state.reverting_to && !pending) || (!pending && !removing && !images.length && !labels)}
      onClick={() => { void submit(); }}>{pending ? "Tiếp tục cập nhật" : removing ?
        `Xóa ${removeHashes.length} ảnh` : "Áp dụng thay đổi"}</Button></>}>
    <p className="hub-workspace-update-intro">Cập nhật bản đang làm. Các phiên bản đã chốt được giữ nguyên.</p>
    {removing ? <Alert type="warning" showIcon data-testid={unversioned ? "image-remove-no-version" :
      "image-remove-version-info"}
    message={unversioned ? "Dataset chưa có phiên bản để khôi phục" : "Xóa ảnh khỏi bản đang làm"}
    description={<><div>{unversioned ?
      "Ảnh và nhãn sẽ bị loại khỏi bản đang làm và các task CVAT. Hãy tạo phiên bản đầu tiên trong tab Phiên bản trước khi xóa để có mốc khôi phục bằng revert." :
      "Ảnh sẽ bị loại khỏi bản đang làm và các task CVAT. Các phiên bản đã chốt giữ nguyên ảnh và nhãn tại thời điểm chốt."}</div>
    {unversioned && <Button size="small" style={{ marginTop: 12 }} data-testid="image-remove-open-versions" href={
      `/datasets/${datasetId}?tab=versions`}>Tạo phiên bản trước</Button>}</>} /> :
      <div className="hub-workspace-upload">
        <section className="hub-workspace-upload-section"><h4><FileImageOutlined /> Ảnh</h4>
          <label>Thêm ảnh hoặc thay thế ảnh cùng tên
            <input type="file" multiple accept="image/*" data-testid="workspace-update-images" disabled={busy ||
               !!pending}
            onChange={(event) => setImages(Array.from(event.target.files ?? []))} /></label>
          <small>Có thể chọn nhiều ảnh cùng lúc.</small></section>
        <section className=
          "hub-workspace-upload-section"><h4><FileTextOutlined /> Nhãn <small>Không bắt buộc</small></h4>
          <label>File nhãn {activeFormat?.label}
            <input type="file" accept={activeFormat?.file_extensions.join(",")} data-testid=
              "workspace-update-labels" disabled={busy || !!pending}
            onChange={(event) => setLabels(event.target.files?.[0] ?? null)} /></label>
          <label>Tác vụ nhãn<Select aria-label="Tác vụ nhãn" data-testid="workspace-update-task" value={task}
            disabled={busy || !!pending}
            onChange={(value) => {
              setTask(value); setLabels(null); const selected = tasks.find((entry) => entry.task === value);
              if (selected) setFormat(selected.default_format);
            }} options={
              tasks.map((entry) => ({ value: entry.task, label: entry.label }))} /></label>
          <label>Định dạng<Select data-testid="workspace-update-format" value={format} disabled={busy || !!pending}
            onChange={(value) => { setFormat(value); setLabels(null); }}
            options={activeTask?.formats.map((entry) => ({
              value: entry.annotation_format, label: entry.label,
            }))} /></label>
          {activeTask && <AnnotationGuide key={task} task={activeTask} />}
          <small>Chỉ cập nhật nhãn của các ảnh có trong file.</small></section>
      </div>}
    {pending && <Alert type="warning" message=
      "Có cập nhật chưa hoàn tất. Tiếp tục để đồng bộ lại đúng dữ liệu đã nhận." />}
    {progress && <p role="status">{progress}</p>}
    {error && <Alert type="error" showIcon message="Chưa hoàn tất cập nhật" description={error} />}
  </Modal>;
}
