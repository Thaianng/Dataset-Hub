import "./synthetic-toggle.css";

export default function SyntheticToggle({ checked, onChange, testId }: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  testId: string;
}): JSX.Element {
  return <label className="dataset-synthetic-control span-2">
    <span className="dataset-synthetic-copy">
      <strong>Dữ liệu tổng hợp <span>Synthetic</span></strong>
    </span>
    <input type="checkbox" role="switch" aria-label="Dataset synthetic" data-testid={testId}
      checked={checked} onChange={(event) => onChange(event.target.checked)} />
  </label>;
}
