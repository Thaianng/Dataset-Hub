import { translate } from "i18n";
import { useState } from "react";
import {
  Alert, Button, Modal, Tabs,
} from "antd";
import {
  ClockCircleOutlined, FileDoneOutlined, FileSearchOutlined, MailOutlined, SettingOutlined, UnorderedListOutlined,
} from "@ant-design/icons";
import {
  closeEngagement, type DatasetEngagement,
} from "../api/client";
import { PartnerAnnotatorStatistics, PartnerImageOverview } from "./PartnerImageStatistics";
import RedistributeJobsDialog from "./RedistributeJobsDialog";
import EngagementActivity from "./EngagementActivity";
import EngagementDailyReport from "./EngagementDailyReport";
import EngagementJobs from "./EngagementJobs";
import EngagementQuota from "./EngagementQuota";
import WorkforcePerformanceTab from "./tabs/WorkforcePerformanceTab";

type EngagementProps = { item: DatasetEngagement; refresh: () => Promise<void>; admin: boolean; canManage: boolean };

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
    }, ...(admin ? [{
      key: "images",
      label: <span className="partner-tab-label" data-testid={`engagement-image-performance-tab-${item.id}`}>
        <FileSearchOutlined aria-hidden="true" />{translate("Theo dõi từng ảnh")}</span>,
      children: <WorkforcePerformanceTab datasetId={item.dataset_id} />,
    }, ...(!item.closed ? [{
      key: "daily-report",
      label: <span className="partner-tab-label" data-testid={`engagement-daily-report-tab-${item.id}`}>
        <MailOutlined aria-hidden="true" />{translate("Báo cáo ngày")}</span>,
      children: <EngagementDailyReport item={item} />,
    }] : [])] : []), ...((admin || canManage) ? [{
      key: "performance",
      label: <span className="partner-tab-label" data-testid={`engagement-performance-tab-${item.id}`}>
        <FileDoneOutlined aria-hidden="true" />{translate("Hiệu suất")}</span>,
      children: <PartnerAnnotatorStatistics partnerName={item.partner_name}
        items={[item]} members={item.members} renderActions={null} />,
    }] : []), ...(!admin && canManage ? [{
      // Hub admins see this time in the per-image tab; partner managers cannot open that tab.
      key: "activity",
      label: <span className="partner-tab-label"><ClockCircleOutlined aria-hidden="true" />{translate("Thời gian")}</span>,
      children: <EngagementActivity item={item} />,
    }, {
      key: "quota",
      label: <span className="partner-tab-label" data-testid="engagement-quota-tab">
        <SettingOutlined aria-hidden="true" />{translate("Hạn mức")}</span>,
      children: <EngagementQuota item={item} busy={busy} perform={perform} />,
    }] : [])]} />
  </div>;
}
