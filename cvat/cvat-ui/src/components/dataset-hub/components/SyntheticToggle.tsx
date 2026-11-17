import { translate } from "i18n";
import "./synthetic-toggle.css";

export default function SyntheticToggle({ checked, onChange, testId }: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  testId: string;
}): JSX.Element {
  return <label className="dataset-synthetic-control span-2">
    <span className="dataset-synthetic-copy">
      <strong>{`${translate("Dữ liệu tổng hợp")} `}<span>{translate("Synthetic")}</span></strong>
    </span>
    <input type="checkbox" role="switch" aria-label={translate("Dataset synthetic")} data-testid={testId}
      checked={checked} onChange={(event) => onChange(event.target.checked)} />
  </label>;
}
