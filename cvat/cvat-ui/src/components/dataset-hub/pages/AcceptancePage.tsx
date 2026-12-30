// Acceptance desk for everyone in an acceptance pool, including dataset editors who cannot open the partner page.
import { translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Empty, Tabs, Tooltip,
} from "antd";
import { AuditOutlined, QuestionCircleOutlined, ReloadOutlined } from "@ant-design/icons";
import { getMyAcceptanceDesks } from "../api/client";
import AcceptanceDesk from "./AcceptanceDesk";
import QuestionDesk, { QuestionCount } from "./QuestionDesk";
import "./partner-portal.css";

export default function AcceptancePage(): JSX.Element {
  const desks = useQuery({ queryKey: ["my-acceptance-desks"], queryFn: ({ signal }) => getMyAcceptanceDesks(signal) });
  // The guide email links here with ?engagement=<id> so the reader lands on the right desk.
  const [chosen, setChosen] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("engagement")) || null,
  );
  const items = desks.data?.items ?? [];
  return <main className="partner-portal" data-testid="acceptance-page">
    <header className="partner-portal-heading"><div className="partner-heading-title">
      <span className="partner-heading-icon" aria-hidden="true"><AuditOutlined /></span>
      <div><h1>{translate("Nghiệm thu")}</h1>
        <p>{translate("Các đợt giao bạn được thêm vào nhóm nghiệm thu")}</p></div></div>
    <Tooltip title={translate("Làm mới")}><Button icon={<ReloadOutlined />} aria-label={translate("Làm mới")}
      loading={desks.isFetching} onClick={() => { void desks.refetch(); }} /></Tooltip>
    </header>
    {desks.error && <Alert type="error" showIcon message={desks.error instanceof Error ? desks.error.message : String(desks.error)} />}
    {desks.isSuccess && !items.length && <Empty description={translate(
      "Bạn chưa ở nhóm nghiệm thu nào. Admin thêm bạn vào nhóm nghiệm thu của dataset bạn có quyền sửa.",
    )} />}
    {items.length > 0 && <Tabs className="partner-main-tabs" items={[{
      key: "acceptance",
      label: <span className="partner-tab-label"><AuditOutlined aria-hidden="true" />{translate("Nghiệm thu")}</span>,
      children: <AcceptanceDesk engagements={items} chosen={chosen} onChoose={setChosen} />,
    }, {
      key: "questions",
      label: <span className="partner-tab-label" data-testid="acceptance-questions-tab"><QuestionCircleOutlined aria-hidden="true" />
        {translate("Câu hỏi")}<QuestionCount /></span>,
      children: <QuestionDesk />,
    }]} />}
  </main>;
}
