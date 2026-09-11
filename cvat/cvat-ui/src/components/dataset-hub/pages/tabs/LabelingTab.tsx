import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCurrentUser } from "../../api/useCurrentUser";
import { useHistory } from "react-router-dom";
import { Alert, Button, Empty, Form, InputNumber, Modal, Select, Space, Table, Tag, Tooltip } from "antd";
import { ExportOutlined, ReloadOutlined, PlusOutlined, QuestionCircleOutlined } from "@ant-design/icons";
import { ApiError, listCVATTasks, provisionCVAT } from "../../api/client";
import type { CVATTask, DatasetResponse } from "../../api/types";
import PrelabelPanel from "./PrelabelPanel";
import CVATSyncBadge from "../../components/CVATSyncBadge";
import "./labeling-tab.css";

/** CVAT is the labeling subsystem; Dataset Hub owns datasets and versions. */
export default function LabelingTab({ dataset }: { dataset: DatasetResponse }) {
  const history = useHistory();
  const user = useCurrentUser();
  const client = useQueryClient();
  const tasksKey = ["dataset", user?.user_id, dataset.dataset_id, "cvat-tasks"];
  const tasksQuery = useQuery({
    queryKey: tasksKey,
    queryFn: ({ signal }) => listCVATTasks(dataset.dataset_id, signal),
    refetchInterval: (query) => query.state.data?.some((task) => !task.ready) ? 2000 : 30_000,
  });
  const tasks = tasksQuery.data ?? [];
  const [configure, setConfigure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const hasUploadingTask = tasks.some((task) => !task.ready);
  const projectId = tasks[0]?.project_id;
  async function refresh(): Promise<void> {
    setError(null);
    await client.invalidateQueries({ queryKey: tasksKey });
  }
  useEffect(() => {
    if (!hasUploadingTask) {
      setNotice(null);
    }
  }, [hasUploadingTask]);

  async function provision(values: { task: string; labels: string[]; capacity: number }): Promise<void> {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const provisionedTasks = await provisionCVAT(dataset.dataset_id, values);
      await client.cancelQueries({ queryKey: tasksKey });
      client.setQueryData(tasksKey, provisionedTasks);
      await client.invalidateQueries({ queryKey: ["dataset", user?.user_id, dataset.dataset_id] });
      setConfigure(false);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409 && reason.message.includes("active annotation or version operation")) {
        setConfigure(false);
        await refresh();
        setNotice("Một yêu cầu giao ảnh đang chạy. Danh sách task sẽ tự cập nhật khi CVAT tải xong ảnh.");
      } else {
        setError(reason instanceof Error ? reason.message : String(reason));
      }
    } finally {
      setBusy(false);
    }
  }

  return <div className="hub-labeling" data-testid="labeling-workspace">
    <section className="hub-labeling-work">
      <div className="hub-labeling-header">
        <div>
          <div className="hub-labeling-title"><h3>Phân công</h3><span className="hub-labeling-count">{tasks.length} task</span>
            <Tooltip trigger={["hover", "focus"]} title="Save tự đồng bộ nhãn về Hub. Duyệt job bằng Acceptance → Completed. Phiên bản lưu cả nhãn đang làm; sửa nhãn sẽ yêu cầu duyệt lại.">
              <Button type="text" icon={<QuestionCircleOutlined />} aria-label="Hướng dẫn gán nhãn" data-testid="cvat-labeling-help" />
            </Tooltip>
          </div>
        </div>
        <Space wrap>
          <Tooltip title="Làm mới"><Button icon={<ReloadOutlined />} aria-label="Làm mới task" onClick={() => void refresh()} data-testid="cvat-refresh" /></Tooltip>
          <Button icon={<PlusOutlined />} onClick={() => setConfigure(true)} disabled={hasUploadingTask} data-testid="cvat-provision-open">Giao ảnh</Button>
          {projectId && <Button type="primary" href={`/projects/${projectId}`} onClick={(event) => { event.preventDefault(); history.push(`/projects/${projectId}`); }} icon={<ExportOutlined />} data-testid="cvat-open-project">Mở CVAT</Button>}
        </Space>
      </div>
      {notice && <Alert type="info" message={notice} showIcon data-testid="cvat-operation-notice" />}
      {tasksQuery.error && <Alert type="error" message={tasksQuery.error.message} showIcon />}
      {error && !configure && <Alert type="error" message={error} showIcon />}
      <Table<CVATTask> loading={tasksQuery.isPending} size="middle" rowKey="task_id" dataSource={tasks} pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 520 }} locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Chưa có task. Giao ảnh để bắt đầu gán nhãn." /> }} columns={[
        { title: "Task", dataIndex: "title", key: "title", render: (title: string, row) => <div className="hub-labeling-task"><strong>Task #{row.task_id}</strong><span title={title}>{title}</span></div> },
        { title: "Trạng thái", key: "ready", render: (_, row) => <div className="hub-labeling-status"><Tag color={row.ready ? "green" : "orange"}>{row.ready ? "Sẵn sàng" : "Đang tải ảnh"}</Tag>{row.ready && <CVATSyncBadge taskId={row.task_id} saving={false} />}</div> },
        { title: "", key: "open", width: 90, render: (_, row) => <Button href={`/tasks/${row.task_id}`} onClick={(event) => { event.preventDefault(); history.push(`/tasks/${row.task_id}`); }} icon={<ExportOutlined />} disabled={!row.ready} data-testid={`cvat-open-${row.task_id}`}>Mở</Button> },
      ]} />
    </section>
    <PrelabelPanel datasetId={dataset.dataset_id} />
    <Modal title="Giao ảnh vào CVAT" visible={configure} onCancel={() => setConfigure(false)} footer={null} closable={!busy} maskClosable={!busy} keyboard={!busy}>
      <p>Ảnh chưa phân công sẽ được chia thành các task trong project của dataset.</p>
      {error && <Alert type="error" message={error} showIcon style={{ marginBottom: 16 }} />}
      <Form layout="vertical" onFinish={provision} initialValues={{ task: "object-detection", labels: ["object"], capacity: 500 }}>
        <Form.Item name="task" label="Loại gán nhãn" rules={[{ required: true }]}>
          <Select data-testid="cvat-task-type" options={[
            { value: "object-detection", label: "Object detection" },
            { value: "zero-shot-object-detection", label: "Zero-shot detection" },
            { value: "image-segmentation", label: "Image segmentation" },
          ]} />
        </Form.Item>
        <Form.Item name="labels" label="Lớp nhãn" tooltip="Tự bổ sung lớp nhãn từ COCO." rules={[{ required: true }]}>
          <Select mode="tags" data-testid="cvat-labels" />
        </Form.Item>
        <Form.Item name="capacity" label="Ảnh mỗi task" rules={[{ required: true }]}>
          <InputNumber min={1} max={1000} data-testid="cvat-capacity" style={{ width: "100%" }} />
        </Form.Item>
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <Button onClick={() => setConfigure(false)} disabled={busy}>Hủy</Button>
          <Button type="primary" htmlType="submit" loading={busy} disabled={hasUploadingTask} data-testid="cvat-provision">Giao ảnh</Button>
        </div>
      </Form>
    </Modal>
  </div>;
}
