import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Avatar, Button, Form, Input, InputNumber, Modal, Progress, Skeleton, Table, Tag, Tooltip,
} from "antd";
import { useState } from "react";
import { EditOutlined, InfoCircleOutlined, SettingOutlined } from "@ant-design/icons";
import {
  activateGlobalWorkforceCapacity, getWorkforceCapacity, saveAnnotatorCapacity, saveGlobalWorkforceQuota,
  type AnnotatorCapacity, type WorkforceQuotaDraft,
} from "../api/client";
import { useCurrentUser } from "../api/useCurrentUser";
import "./annotator-capacity.css";

export default function AnnotatorCapacityPanel(): JSX.Element {
  const user = useCurrentUser();
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["workforce-capacity", user?.user_id],
    queryFn: getWorkforceCapacity,
    refetchInterval: 15000,
  });
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<AnnotatorCapacity | null>(null);
  const [imageLimit, setImageLimit] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editError, setEditError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [quotaForm] = Form.useForm<Omit<WorkforceQuotaDraft, "revision">>();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsRevision, setSettingsRevision] = useState({ quota: 0, capacity: 0 });

  async function refresh(): Promise<void> {
    await client.invalidateQueries({ queryKey: ["workforce-capacity"] });
    await client.invalidateQueries({ queryKey: ["workforce-planning"] });
  }
  async function saveImages(): Promise<void> {
    if (!editing) return;
    setBusy(true); setEditError(null); setNotice(null);
    try {
      await saveAnnotatorCapacity(editing.user_id, editing.revision, imageLimit);
      setEditing(null); setNotice(translate("Đã áp dụng quota ảnh. Job trong hàng chờ sẽ được xét giao theo quota mới."));
      await refresh();
    } catch (reason) { setEditError(String(reason)); } finally { setBusy(false); }
  }
  async function saveSettings(values: Omit<WorkforceQuotaDraft, "revision">): Promise<void> {
    setBusy(true); setError(null); setNotice(null);
    try {
      const saved = await saveGlobalWorkforceQuota({ ...values, revision: settingsRevision.quota });
      setSettingsRevision({ ...settingsRevision, quota: saved.revision });
      await activateGlobalWorkforceCapacity(saved.revision, settingsRevision.capacity);
      setSettingsOpen(false); setNotice(translate("Đã áp dụng quota job và ngưỡng reject toàn hệ thống."));
    } catch (reason) { setError(String(reason)); } finally { setBusy(false); await refresh(); }
  }
  if (query.isError) return <Alert type="error" showIcon message={query.error.message} />;
  if (!query.data) return <Skeleton active />;
  const { data } = query;
  const items = data.items.filter((person) => person.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const unactivated = data.active_max_jobs === null;
  return <section className="annotator-capacity user-directory-card" data-testid="annotator-capacity-panel"
    aria-labelledby="annotator-capacity-title">
    <header className="user-directory-header">
      <div><h2 id="annotator-capacity-title">{translate("Quota & tải công việc")}</
        h2><p>{translate("Giới hạn ảnh / trang theo người, dùng chung trên mọi dataset.")}</p></div>
      <Button icon={<SettingOutlined />} data-testid="capacity-settings-open" onClick={() => {
        setSettingsRevision({ quota: data.quota?.revision ?? 0, capacity: data.capacity_revision });
        quotaForm.setFieldsValue({
          max_active_jobs: data.quota?.max_active_jobs,
          max_rejections_per_unit:
           data.quota?.max_rejections_per_unit,
        });
        setError(null); setSettingsOpen(true);
      }}>{translate("Cấu hình chung")}</Button>
    </header>
    <div className="annotator-capacity-content">
      {notice && <Alert type="success" showIcon message={notice} />}
      <div className="capacity-toolbar">
        <Input.Search aria-label={translate("Tìm người để quản lý quota")} data-testid="capacity-search" placeholder=
          {translate("Tìm nhân sự…")} value={search} onChange={(event) => setSearch(event.target.value)} allowClear />
        {unactivated ? <Tag color="orange">{translate("Chưa thiết lập quota chung")}</Tag> : <div className="capacity-policy">
          <span><strong>{data.active_max_jobs}</strong>{` ${translate("job / người")}`}</span>
          <Tooltip title=
            {translate("Số lần bị trả lại của cùng một annotator trên một job. Chạm ngưỡng sẽ đổi người hoặc đưa job vào hàng chờ.")}>
            <span><strong>{data.active_rejection_limit}</strong>{` ${translate("lần reject / job")} `}<InfoCircleOutlined /></span>
          </Tooltip>
        </div>}
      </div>
      <Table<AnnotatorCapacity> data-testid="annotator-capacity-table" rowKey="user_id" dataSource={items}
        pagination={{ pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} tableLayout="fixed" scroll={{ x: 1080 }} columns={[
          {
            title: translate("Nhân sự"),
            key: "person",
            width: 215,
            render: (_, person) => <div className="capacity-identity">
              <Avatar aria-hidden="true">{person.name.trim().charAt(0).toLocaleUpperCase()}</Avatar>
              <div className="annotator-capacity-person"><strong>{person.name}</strong><span>{
                person.annotator_only ? "Annotator" : translate("Tài khoản Hub")}</span></div>
            </div>,
          },
          {
            title: translate("Ảnh đang giữ"),
            key: "load",
            width: 180,
            sorter: (a, b) => a.active_images - b.active_images,
            render: (_, person) => <div className="capacity-load">
              <strong>{person.active_images.toLocaleString(intlLocale)}</strong>
              <span>{person.max_active_images === null ? translate("Không giới hạn ảnh") :
                formatMessage("Quota {0} ảnh", [String(person.max_active_images.toLocaleString(intlLocale))])}</span>
              {person.max_active_images !== null && person.max_active_images > 0 && <Progress percent={Math.min(100,
                Math.round((person.active_images / person.max_active_images) * 100))} showInfo={false} size="small" />}
              {person.max_active_images === 0 && <Tag>{translate("Không nhận thêm")}</Tag>}
            </div>,
          },
          {
            title: translate("Job đang làm"),
            key: "jobs",
            width: 125,
            render: (_, person) => <div className="capacity-jobs">
              <strong className={data.active_max_jobs !== null && person.active_jobs > data.active_max_jobs ?
                "capacity-over-limit" : ""}>
                {person.active_jobs.toLocaleString(intlLocale)}<span> / {data.active_max_jobs ?? "—"}</span>
              </strong>
              {data.active_max_jobs !== null && person.active_jobs > data.active_max_jobs && <Tooltip title=
                {translate("Tải hiện tại vượt giới hạn. Hệ thống giữ nguyên công việc đã giao và chặn giao thêm.")}><span
                  className="capacity-over-limit">{`${translate("Vượt quota")} `}<InfoCircleOutlined /></span></Tooltip>}
            </div>,
          },
          {
            title: translate("Theo dõi ảnh"),
            key: "progress",
            width: 300,
            render: (_, person) => <div className="capacity-progress-grid" data-testid={
              `capacity-progress-${person.cvat_id}`}>
              {[
                {
                  key: "edited",
                  label: translate("Đã sửa"),
                  value: person.edited_images,
                  help:
                     translate("Ảnh có thay đổi nhãn đã Save; chưa đồng nghĩa hoàn tất hay được duyệt."),
                },
                {
                  key: "confirmed",
                  label: translate("Đã kiểm tra"),
                  value: person.confirmed_images,
                  help:
                     translate("Ảnh được xác nhận giữ nguyên nhãn trong CVAT."),
                },
                {
                  key: "untouched",
                  label: translate("Chưa thao tác"),
                  value: person.untouched_images,
                  help:
                     translate("Chưa ghi nhận thay đổi đã Save hoặc xác nhận kiểm tra."),
                },
                {
                  key: "unknown",
                  label: translate("Thiếu lịch sử"),
                  value: person.unknown_images,
                  help:
                     translate("Job cũ chưa đủ tracking. Hệ thống không tự tách phần này để tránh chuyển nhầm ảnh đã làm."),
                },
              ].map((metric) => <Tooltip key={metric.key} title={metric.help}><div className={
                `capacity-progress-item capacity-progress-${metric.key}`}>
                <i aria-hidden="true" /><span>{metric.label}</span><strong>{metric.value.toLocaleString(intlLocale)}</
                  strong>
              </div></Tooltip>)}
            </div>,
          },
          {
            title: translate("Ảnh chờ duyệt hoặc nghiệm thu"),
            key: "review",
            width: 125,
            align: "right",
            render: (_, person) => <span
              className="capacity-review-count">{person.review_images.toLocaleString(intlLocale)}</span>,
          },
          {
            title: "",
            key: "edit",
            width: 135,
            render: (_, person) => <Button icon={<EditOutlined />} disabled={unactivated} data-testid={
              `capacity-edit-${person.cvat_id}`} onClick={() => {
              setEditing(person); setImageLimit(person.max_active_images); setEditError(null);
            }}>{translate("Sửa quota")}</Button>,
          },
        ]} />
      <details className="capacity-help"><summary><InfoCircleOutlined />{` ${translate("Cách tính quota và theo dõi ảnh")}`}</summary>
        <p>{translate("Tải gồm ảnh trong job đang gán nhãn hoặc cần sửa; job chờ duyệt không chiếm quota. Quota trống là không giới hạn, 0 là không nhận thêm. Tài liệu được giữ nguyên khi phân công.")}</p>
        <p>{translate("Theo dõi ảnh chỉ ghi nhận thao tác đã lưu hoặc xác nhận, không phải tỷ lệ hoàn thành. Phần thiếu lịch sử không được tự tách để chuyển người.")}</p>
      </details>
    </div>
    <Modal open={editing !== null} title={formatMessage("Quota ảnh · {0}", [String(editing?.name ?? "")])} onCancel={() => {
      if (!busy) setEditing(null);
    }}
    footer={null} getContainer={false} className="annotator-capacity-modal" maskClosable={!busy} closable={!busy}
    data-testid="capacity-edit-modal">
      {editError && <Alert type="error" showIcon message={editError} />}
      <Form layout="vertical" onFinish={() => { void saveImages(); }}>
        <Form.Item label={translate("Ảnh / trang active tối đa")} extra={formatMessage("Đang giữ {0} ảnh/trang. Chuyển giao job trước khi giảm quota xuống dưới tải hiện tại.", [String(editing?.active_images ??
           0)])}>
          <InputNumber<number> aria-label={translate("Ảnh active tối đa")} data-testid="capacity-image-limit" min={0} max={
            10000000} precision={0} value={imageLimit} onChange={setImageLimit} disabled={busy} placeholder=
            {translate("Không giới hạn")} />
        </Form.Item>
        <div className="annotator-capacity-actions"><Button disabled={busy} onClick={() => setEditing(null)}>{translate("Hủy")}</
          Button><Button htmlType="submit" type="primary" loading={busy} data-testid="capacity-image-save">{translate("Áp dụng")}</
          Button></div>
      </Form>
    </Modal>
    <Modal open={settingsOpen} title={translate("Quota chung toàn hệ thống")} onCancel={() => {
      if (!busy) setSettingsOpen(false);
    }} footer={null} getContainer={false} className=
      "annotator-capacity-modal" maskClosable={!busy} closable={!busy} data-testid="capacity-settings-modal">
      {error && <Alert type="error" showIcon message={error} />}
      <Form form={quotaForm} layout="vertical" onFinish={saveSettings} disabled={busy}>
        <Form.Item name="max_active_jobs" label={translate("Job active tối đa / người")} rules={[{
          required: true,
          message:
           translate("Nhập giới hạn job."),
        }]}><InputNumber min={1} max={1000} precision={0} data-testid=
            "capacity-global-jobs" /></Form.Item>
        <Form.Item name="max_rejections_per_unit" label={translate("Số lần reject tối đa / annotator / job")} extra=
          {translate("Chạm ngưỡng: chuyển job sang người đủ điều kiện hoặc đưa vào hàng chờ.")} rules={[{
          required: true,
          message: translate("Nhập ngưỡng reject."),
        }]}><InputNumber min={1} max={100} precision={0} data-testid=
            "capacity-global-rejections" /></Form.Item>
        <div className="annotator-capacity-actions"><Button disabled={busy} onClick={() => setSettingsOpen(false)}
        >{translate("Hủy")}</Button><Button htmlType="submit" type="primary" loading={busy} data-testid=
          "capacity-global-save">{translate("Lưu và áp dụng")}</Button></div>
      </Form>
    </Modal>
  </section>;
}
