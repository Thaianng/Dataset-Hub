import { translate } from "i18n";
import { attributeChanges, type LabelObject } from "./labelObjects";

/** "name: before → after" for each custom attribute that changed on a modified label. */
export default function AttributeChanges({ before, after, testId }: {
  before: LabelObject | null; after: LabelObject | null; testId: string;
}): React.JSX.Element | null {
  const changes = before && after ? attributeChanges(before, after) : [];
  if (!changes.length) return null;
  return <ul className="hub-attribute-changes" aria-label={translate("Attributes")} data-testid={testId}>
    {changes.map((change) => <li key={change.name}><code>{change.name}</code>{": "}
      <del>{change.before ?? "—"}</del>{" → "}<ins>{change.after ?? "—"}</ins></li>)}
  </ul>;
}
