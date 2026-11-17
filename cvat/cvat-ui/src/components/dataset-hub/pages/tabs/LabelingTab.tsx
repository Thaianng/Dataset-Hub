import { formatMessage, translate } from "i18n";
import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useHistory } from "react-router-dom";
import {
  Alert, Button, Empty, Form, Modal, Select, Space, Table, Tag, Tooltip,
} from "antd";
import {
  DeleteOutlined, ExportOutlined, ReloadOutlined, PlusOutlined, QuestionCircleOutlined,
} from "@ant-design/icons";
import { useCurrentUser } from "../../api/useCurrentUser";
import {
  listTasks, deleteCVATAssignment, getCVATProvisionStatus, getWorkforcePlanning, listCVATTasks, provisionAllCVAT,
  getProvisionLabelOptions,
} from "../../api/client";
import ProvisionLabelField from "../../components/ProvisionLabelField";
import type { CVATTask, DatasetResponse } from "../../api/types";
import PrelabelPanel from "./PrelabelPanel";
import CVATSyncBadge from "../../components/CVATSyncBadge";
import OperationError from "../../components/OperationError";
import { ensureError } from "../../../../utils/error-handling";
import "./labeling-tab.css";

/** CVAT is the labeling subsystem; Dataset Hub owns datasets and versions. */
export default function LabelingTab({ dataset }: { dataset: DatasetResponse }): React.JSX.Element {
  const history = useHistory();
  const user = useCurrentUser();
  const client = useQueryClient();
  const tasksKey = ["dataset", user?.user_id, dataset.dataset_id, "cvat-tasks"];
  const provisionKey = ["dataset", user?.user_id, dataset.dataset_id, "cvat-provision"];
  const provisionQuery = useQuery({
    queryKey: provisionKey,
    queryFn: ({ signal }) => getCVATProvisionStatus(dataset.dataset_id, signal),
    refetchInterval: 2000,
  });
  const creating = provisionQuery.data?.state === "queued";
  const tasksQuery = useQuery({
    queryKey: tasksKey,
    queryFn: ({ signal }) => listCVATTasks(dataset.dataset_id, signal),
    refetchInterval: (query) => (creating || query.state.data?.some((task) => !task.ready) ? 2000 : 30_000),
  });
  const tasks = tasksQuery.data ?? [];
  const definitions = useQuery({ queryKey: ["hub", user?.user_id, "tasks"], queryFn: listTasks, staleTime: Infinity });
  const editableTasks = (definitions.data ?? []).filter((entry) => entry.annotation_contract.cvat_formats.length > 0);
  const preferredTask = dataset.task_categories.find((task) => editableTasks.some((entry) => entry.task === task)) ?? "object-detection";
  const [configure, setConfigure] = useState(false);
  const [form] = Form.useForm<{ task: string; labels: string[] }>();
  const provisionTask: string | undefined = Form.useWatch("task", form);
  const labelOptions = useQuery({
    queryKey: ["dataset", user?.user_id, dataset.dataset_id, "cvat-label-options"],
    queryFn: ({ signal }) => getProvisionLabelOptions(dataset.dataset_id, signal),
    enabled: configure,
  });
  const planningQuery = useQuery({
    queryKey: ["workforce-planning", user?.user_id, dataset.dataset_id],
    queryFn: () => getWorkforcePlanning(dataset.dataset_id),
    enabled: configure,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const hasUploadingTask = tasks.some((task) => !task.ready);
  const projectId = tasks[0]?.project_id;
  async function refresh(): Promise<void> {
    setError(null);
    await client.invalidateQueries({ queryKey: tasksKey });
    await client.invalidateQueries({ queryKey: provisionKey });
  }
  useEffect(() => {
    if (!hasUploadingTask) {
      setNotice(null);
    }
  }, [hasUploadingTask]);

  async function provision(values: { task: string; labels: string[] }): Promise<void> {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await provisionAllCVAT(dataset.dataset_id, values);
      client.setQueryData(provisionKey, result);
      await client.invalidateQueries({ queryKey: ["dataset", user?.user_id, dataset.dataset_id] });
      setConfigure(false);
    } catch (reason) {
      setError(ensureError(reason));
    } finally {
      setBusy(false);
    }
  }

  function confirmDeleteAssignment(): void {
    const confirmation = Modal.confirm({
      title: translate("Xóa phân công CVAT?"),
      icon: <DeleteOutlined style={{ color: "#d70029" }} />,
      content: translate("Hãy Save các job đang mở trước. Hub sẽ lưu nhãn đã Save trên CVAT rồi mới xóa Project, task và job. Thay đổi chưa Save trên trình duyệt không được lưu. Ảnh, nhãn và phiên bản trên Hub được giữ lại. Nếu xóa bị gián đoạn, bấm lại để tiếp tục."),
      okText: translate("Xóa phân công"),
      okType: "danger",
      cancelText: translate("Hủy"),
      okButtonProps: { "data-testid": "cvat-delete-confirm" } as React.ComponentProps<typeof Button>,
      centered: true,
      async onOk() {
        setBusy(true);
        setError(null);
        setNotice(null);
        try {
          const result = await deleteCVATAssignment(dataset.dataset_id);
          await client.cancelQueries({ queryKey: tasksKey });
          client.setQueryData(tasksKey, []);
          await client.invalidateQueries({ queryKey: ["dataset", user?.user_id, dataset.dataset_id] });
          setNotice(formatMessage("Đã xóa {0} task CVAT. Dữ liệu và phiên bản trên Hub được giữ nguyên.", [String(result.deleted_tasks)]));
        } catch (reason) {
          const failure = ensureError(reason);
          setError(failure);
          confirmation.update({
            content: <OperationError title={translate("Chưa xóa được phân công")} error={failure}
              context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-delete-error" />,
          });
          throw reason;
        } finally {
          setBusy(false);
        }
      },
    });
  }

  return <div className="hub-labeling" data-testid="labeling-workspace">
    <section className="hub-labeling-work">
      <div className="hub-labeling-header">
        <div>
          <div className="hub-labeling-title"><h3>{translate("Tạo & quản lý job")}</h3><span className="hub-labeling-count">{tasks.length} task</span>
            <Tooltip trigger={["hover", "focus"]} title={translate("Tạo job cho toàn bộ ảnh chưa giao và tự phân công theo đội ngũ, quota. Job vượt quota sẽ chờ người rảnh.")}>
              <Button type="text" icon={<QuestionCircleOutlined />} aria-label={translate("Hướng dẫn gán nhãn")} data-testid="cvat-labeling-help" />
            </Tooltip>
          </div>
        </div>
        <Space wrap>
          <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới task")} onClick={() => { void refresh(); }} data-testid="cvat-refresh" /></Tooltip>
          <Button danger icon={<DeleteOutlined />} onClick={confirmDeleteAssignment} disabled={busy} data-testid="cvat-delete-assignment">{translate("Xóa phân công")}</Button>
          <Button icon={<PlusOutlined />} onClick={() => setConfigure(true)} disabled={busy || creating} data-testid="cvat-provision-open">{provisionQuery.data?.state === "failed" ? translate("Thử lại tạo job") : translate("Tạo job")}</Button>
          {projectId && <Button type="primary" href={`/projects/${projectId}`} onClick={(event) => { event.preventDefault(); history.push(`/projects/${projectId}`); }} icon={<ExportOutlined />} data-testid="cvat-open-project">{translate("Mở CVAT")}</Button>}
        </Space>
      </div>
      {notice && <Alert type="info" message={notice} showIcon data-testid="cvat-operation-notice" />}
      {creating && <Alert type="info" showIcon data-testid="cvat-provision-progress" message={formatMessage("Đang chia toàn bộ ảnh chưa giao · {0} task sẵn sàng", [String(tasks.filter((task) => task.ready).length)])} description={translate("Bạn có thể rời trang. Job được tự giao theo quota; phần còn lại vào hàng chờ.")} />}
      {provisionQuery.data?.state === "failed" && provisionQuery.data.error && <OperationError title={translate("Tạo job đã dừng")}
        error={provisionQuery.data.error} context={formatMessage("Dataset: {0} Task đã sẵn sàng: {1}", [String(dataset.dataset_id), String(tasks.filter((task) => task.ready).map((task) => task.task_id).join(", ") || "Chưa có")])}
        testId="cvat-provision-error" />}
      {provisionQuery.data?.state === "completed" && <Alert type="success" showIcon data-testid="cvat-provision-completed" message={translate("Đã tạo job cho toàn bộ ảnh chưa giao")} description={translate("Theo dõi người nhận và các job chờ quota trong tab Công việc.")} />}
      {provisionQuery.error && <OperationError title={translate("Chưa đọc được tiến trình tạo job")} error={provisionQuery.error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-status-error" />}
      {tasksQuery.error && <OperationError title={translate("Chưa tải được danh sách task")} error={tasksQuery.error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-tasks-error" />}
      {definitions.error && <OperationError title={translate("Chưa tải được các tác vụ gán nhãn")} error={definitions.error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-definitions-error" />}
      {error && !configure && <OperationError title={translate("Thao tác CVAT chưa hoàn tất")} error={error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-action-error" />}
      <Table<CVATTask> loading={tasksQuery.isPending} size="middle" rowKey="task_id" dataSource={tasks} pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 520 }} locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={translate("Chưa có task. Tạo job để bắt đầu gán nhãn.")} /> }} columns={[
        {
          title: translate("Task"), dataIndex: "title", key: "title", render: (title: string, row) => <div className="hub-labeling-task"><strong>{translate("Task #")}{row.task_id}</strong><span title={title}>{title}</span></div>,
        },
        { title: translate("Trạng thái"), key: "ready", render: (_, row) => <div className="hub-labeling-status"><Tag color={row.ready ? "green" : "orange"}>{row.ready ? translate("Sẵn sàng") : "Đang tải ảnh"}</Tag>{row.ready && <CVATSyncBadge taskId={row.task_id} saving={false} />}</div> },
        {
          title: "", key: "open", width: 90, render: (_, row) => <Button href={`/tasks/${row.task_id}`} onClick={(event) => { event.preventDefault(); history.push(`/tasks/${row.task_id}`); }} icon={<ExportOutlined />} disabled={!row.ready} data-testid={`cvat-open-${row.task_id}`}>{translate("Mở")}</Button>,
        },
      ]} />
    </section>
    <PrelabelPanel dataset={dataset} />
    <Modal title={translate("Tạo job gán nhãn")} visible={configure} onCancel={() => setConfigure(false)} footer={null} closable={!busy} maskClosable={!busy} keyboard={!busy}>
      <p>{planningQuery.data?.team ? formatMessage("Hệ thống chia ảnh hoặc tài liệu chưa giao thành tối đa {0} job, cân bằng theo {1} annotator.", [String(planningQuery.data.team.annotator_ids.length), String(planningQuery.data.team.annotator_ids.length)]) : translate("Lưu đội ngũ annotator trong tab Nhân sự trước khi tạo job.")}{` ${translate("Các trang của cùng tài liệu luôn ở chung một job.")}`}</p>
      {planningQuery.error && <OperationError title={translate("Chưa đọc được cấu hình đội ngũ")} error={planningQuery.error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-planning-error" />}
      {error && <OperationError title={translate("Chưa thể bắt đầu tạo job")} error={error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-create-error" />}
      {planningQuery.data && (!planningQuery.data.team || !planningQuery.data.quota || planningQuery.data.active_max_jobs === null) && <Alert type="warning" showIcon message={translate("Cần lưu đội ngũ và áp dụng quota chung trước")}
        description={<Button type="link" data-testid="cvat-open-planning" onClick={() => history.push(`${history.location.pathname}?tab=members&personnel=planning`)}>{translate("Mở thiết lập nhân sự")}</Button>} />}
      <p data-testid="cvat-label-scope">{translate("Tự lấy toàn bộ nhãn hiện tại của dataset: vùng ảnh, nội dung bảng, OCR toàn ảnh, KIE và QA.")}</p>
      {labelOptions.error && <OperationError title={translate("Chưa đọc được bộ lớp nhãn")} error={labelOptions.error} context={formatMessage("Dataset: {0}", [String(dataset.dataset_id)])} testId="cvat-label-options-error" />}
      <Form form={form} layout="vertical" onFinish={provision} initialValues={{ task: preferredTask, labels: [] }}>
        <Form.Item name="task" label={translate("Tác vụ gán nhãn")}><Select data-testid="cvat-task-type" options={editableTasks.map((entry) => ({ value: entry.task, label: entry.label }))} /></Form.Item>
        {labelOptions.data && <ProvisionLabelField task={provisionTask} options={labelOptions.data} testId="cvat-labels" />}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <Button data-testid="cvat-provision-cancel" onClick={() => setConfigure(false)} disabled={busy}>{translate("Hủy")}</Button>
          <Button type="primary" htmlType="submit" loading={busy} disabled={creating || !labelOptions.data || labelOptions.isFetching || labelOptions.isError || definitions.isPending || definitions.isError || planningQuery.isError || !planningQuery.data?.team || !planningQuery.data.quota || planningQuery.data.active_max_jobs === null} data-testid="cvat-provision">{translate("Tạo job")}</Button>
        </div>
      </Form>
    </Modal>
  </div>;
}
