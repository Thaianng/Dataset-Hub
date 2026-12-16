// Acceptance desk for everyone in an acceptance pool, including dataset editors who cannot open the partner page.
import { translate } from "i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Alert, Button, Empty, Tooltip,
} from "antd";
import { AuditOutlined, ReloadOutlined } from "@ant-design/icons";
import { getMyAcceptanceDesks } from "../api/client";
import AcceptanceDesk from "./AcceptanceDesk";
import "./partner-portal.css";

export default function AcceptancePage(): JSX.Element {
  const desks = useQuery({ queryKey: ["my-acceptance-desks"], queryFn: ({ signal }) => getMyAcceptanceDesks(signal) });
  const [chosen, setChosen] = useState<number | null>(null);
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
    {items.length > 0 && <AcceptanceDesk engagements={items} chosen={chosen} onChoose={setChosen} />}
  </main>;
}
