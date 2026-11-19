import AuditLogView from "./AuditLogView";
import "./partner-portal.css";

/** Hub administrators: the whole audit trail. The API scopes everyone else to what they may see. */
export default function AuditLogPage(): JSX.Element {
  return <main className="partner-portal audit-page"><AuditLogView /></main>;
}
