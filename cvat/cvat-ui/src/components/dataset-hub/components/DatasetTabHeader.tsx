import type { ReactNode } from "react";
import "./dataset-tabs.css";

export default function DatasetTabHeader({ title, description, actions }: {
  title: string;
  description: string | null;
  actions: ReactNode;
}): React.JSX.Element {
  return <header className="hub-tab-header">
    <div><h2>{title}</h2>{description && <p>{description}</p>}</div>
    {actions && <div className="hub-tab-actions">{actions}</div>}
  </header>;
}
