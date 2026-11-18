import { formatMessage, translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Form, InputNumber, Modal, Tabs, Tag,
} from "antd";
import {
  ClockCircleOutlined, FileDoneOutlined, SettingOutlined, UnorderedListOutlined,
} from "@ant-design/icons";
import {
  closeEngagement, saveEngagementQuota, savePartnerPersonQuota, type DatasetEngagement,
} from "../api/client";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import RedistributeJobsDialog from "./RedistributeJobsDialog";
import EngagementActivity from "./EngagementActivity";
import EngagementJobs from "./EngagementJobs";

type EngagementProps = { item: DatasetEngagement; refresh: () => Promise<void>; admin: boolean; canManage: boolean };
type QuotaValues = { jobs: number; rejects: number };

export default function EngagementWork({
  item, refresh, admin, canManage,
}: EngagementProps): JSX.Element {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [redistribute, setRedistribute] = useState(false);
  async function perform(action: () => Promise<object>): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (failure) {
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  const quotaFields = <>
    <Form.Item name="jobs" label={translate("Job/người")} rules={[{ required: true }]}>
      <InputNumber min={1} max={1000} />
    </Form.Item>
    <Form.Item name="rejects" label={translate("Ngưỡng trả sửa")} rules={[{ required: true }]}>
      <InputNumber min={1} max={100} />
    </Form.Item>
  </>;
  const quotaDisabled = busy || item.closed;
  return <div className="partner-engagement-work" data-testid={`engagement-work-${item.id}`}>
    {(admin || canManage) && <PartnerImageOverview items={[item]} />}
    {item.provision?.state === "failed" && <Alert showIcon type="error"
      message={translate("Tạo job đã dừng")} description={item.provision.error} />}
    {item.release_error && <Alert type="error" showIcon message={translate("Chưa phát hành được phiên bản")} description={item.release_error} />}
    {(item.released_version || (admin && !item.closed)) && <div className="partner-release-strip">
      {item.released_version && <span className="partner-release-version"><FileDoneOutlined />
        {translate("Phiên bản:")} <strong>{item.released_version}</strong></span>}
      {admin && !item.closed && <Button className="partner-close-engagement"
        data-testid={`engagement-close-${item.id}`} disabled={busy || !item.released_version} onClick={() => Modal.confirm({
          title: translate("Kết thúc đợt giao dataset?"),
          content: translate("Các job phải được nghiệm thu trước khi đóng đợt giao. Lịch sử được giữ lại."),
          onOk: () => perform(() => closeEngagement(item.id)),
        })}>{translate("Kết thúc đợt giao")}</Button>}
    </div>}
    {error && <Alert type="error" message={error} showIcon />}
    {redistribute && <RedistributeJobsDialog item={item} onClose={() => setRedistribute(false)} refresh={refresh} />}
    <Tabs className="partner-work-tabs" data-testid={`engagement-tabs-${item.id}`} items={[{
      key: "jobs",
      label: <span className="partner-tab-label"><UnorderedListOutlined aria-hidden="true" />
        {translate("Công việc")}<span>{item.jobs.length}</span></span>,
      children: <EngagementJobs item={item} canManage={canManage} busy={busy} perform={perform}
        openRedistribution={() => setRedistribute(true)} />,
    }, ...((admin || canManage) ? [{
      key: "performance",
      label: <span className="partner-tab-label" data-testid={`engagement-performance-tab-${item.id}`}>
        <FileDoneOutlined aria-hidden="true" />{translate("Hiệu suất")}</span>,
      children: <PartnerAnnotatorStatistics partnerName={item.partner_name}
        items={[item]} members={item.members} renderActions={null} />,
    }, {
      key: "activity",
      label: <span className="partner-tab-label"><ClockCircleOutlined aria-hidden="true" />{translate("Thời gian")}</span>,
      children: <EngagementActivity item={item} />,
    }] : []), ...(!admin && canManage ? [{
      key: "quota",
      label: <span className="partner-tab-label" data-testid="engagement-quota-tab">
        <SettingOutlined aria-hidden="true" />{translate("Hạn mức")}</span>,
      children: <div className="partner-quota">
        {item.can_manage_quota && <section>
          <h3>{translate("Hạn mức chung")}</h3>
          <Form name={`partner-engagement-quota-${item.id}`} className="partner-quota-form"
            layout="vertical" disabled={quotaDisabled}
            initialValues={{ jobs: item.max_active_jobs, rejects: item.max_rejections }}
            onFinish={(values: QuotaValues) => {
              void perform(() => saveEngagementQuota(item.id, values.jobs, values.rejects));
            }}>
            {quotaFields}
            <Button htmlType="submit" data-testid={`engagement-quota-${item.id}`} loading={busy}>{translate("Lưu quota")}</Button>
          </Form>
        </section>}
        <section>
          <div className="partner-section-heading"><h3>{translate("Hạn mức theo người")}</h3>
            <span className="partner-total-tag">{formatMessage("{0} thành viên", [String(item.members.length)])}</span></div>
          {item.members.map((member) => {
            const quota = item.quotas.find((entry) => entry.user_id === member.id);
            return <Form key={member.id} name={`partner-person-quota-${member.id}`}
              className="partner-quota-form partner-person-quota" layout="vertical" disabled={quotaDisabled}
              initialValues={{
                jobs: quota?.max_active_jobs ?? item.max_active_jobs,
                rejects: quota?.max_rejections ?? item.max_rejections,
              }}
              onFinish={(values: QuotaValues) => {
                void perform(() => savePartnerPersonQuota(item.id, member.id, values.jobs, values.rejects));
              }}>
              <div className="partner-quota-person"><strong>{member.name}</strong>
                {member.reviewer && <Tag>{translate("Reviewer")}</Tag>}</div>
              {quotaFields}
              <Button htmlType="submit" data-testid={`person-quota-${member.id}`}>{translate("Lưu")}</Button>
            </Form>;
          })}
          {!item.members.length && <p>{translate("Chưa có thành viên")}</p>}
        </section>
      </div>,
    }] : [])]} />
  </div>;
}
