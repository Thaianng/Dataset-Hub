import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { Alert } from "antd";
import DatasetTabHeader from "../../components/DatasetTabHeader";
import type { SyntheticSummary } from "../workspace/synthetic";
import "./synthetic-tab.css";

function score(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(3);
}

function count(value: number | undefined): string {
  return value === undefined ? "—" : value.toLocaleString(intlLocale);
}

function Values({ values }: { values: string[] }): React.JSX.Element {
  if (values.length === 0) return <span className="metadata-empty-value">{translate("Chưa có thông tin")}</span>;
  return <div className="metadata-value-list">{values.map((value) => <span key={value}>{value}</span>)}</div>;
}

// Open the viewer with the selected form's filter.
export default function SyntheticTab({ synthetic, assetCount, onOpenForm }: {
  synthetic: SyntheticSummary;
  assetCount: number;
  onOpenForm: (form: string) => void;
}): React.JSX.Element {
  const { totals, hardness, filters } = synthetic;
  const manuallyMarked = synthetic.source === "dataset-hub";
  const description = [synthetic.name, synthetic.gitSha?.slice(0, 7), synthetic.labelProfile &&
     `label profile ${synthetic.labelProfile}`,
  synthetic.finishedAt &&
       formatMessage("sinh lúc {0}", [String(new Date(synthetic.finishedAt).toLocaleString(intlLocale))])].filter(Boolean).join(" · ");
  return (
    <div className="metadata-panel synthetic-panel" data-testid="synthetic-tab">
      <DatasetTabHeader title={translate("Synthetic")} description={manuallyMarked ? synthetic.name :
        formatMessage("Dữ liệu tổng hợp từ {0}: {1}", [String(synthetic.source), String(description)])} actions={null} />
      <div className="metadata-content">
        {manuallyMarked && <Alert type="info" showIcon data-testid="synthetic-manual-notice"
          message={translate("Đã đánh dấu dataset là dữ liệu tổng hợp")}
          description=
            {translate("Thông tin form, cấu trúc nhãn và biến đổi ảnh sẽ xuất hiện khi nhập dữ liệu kèm thông tin sinh.")} />}
        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>{translate("Tổng quan")}</h3></div>
          <div className="metadata-derived-grid">
            <div><small>{translate("Tài liệu")}</small><strong>{count(totals.documents)}</strong></div>
            <div><small>{manuallyMarked ? translate("Ảnh") : translate("Trang")}</small><strong data-testid="synthetic-page-count">{
              count(manuallyMarked ? assetCount : totals.pages)}</strong></div>
            <div><small>{translate("Box")}</small><strong>{count(totals.boxes)}</strong></div>
            <div><small>{translate("Form")}</small><strong>{synthetic.forms.length.toLocaleString(intlLocale)}</strong></div>
          </div>
          {hardness && <div className="metadata-derived-grid">
            <div><small>{translate("Model đánh giá")}</small><strong>{hardness.model ?? "—"}</strong></div>
            <div><small>{translate("Content score")}</small><strong>{score(hardness.content_score)}</strong></div>
            <div><small>TEDS-S</small><strong>{score(hardness.teds_s)}</strong></div>
            <div><small>{translate("BBox F1@0.75")}</small><strong>{score(hardness.bbox_f1_at_75)}</strong></div>
          </div>}
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>{translate("Thành phần")}</h3></div>
          <div className="metadata-taxonomy-grid">
            <div><small>{translate("Nhãn bố cục")}</small>
              {Object.keys(synthetic.labels).length === 0 ?
                <span className="metadata-empty-value">{translate("Chưa có thông tin")}</span> :
                <div className="metadata-value-list">{Object.entries(synthetic.labels).map(([label, total]) => <span key={label}>{label} · {total.toLocaleString(intlLocale)}</span>)}</div>}
            </div>
            <div><small>{translate("Profile augmentation")}</small><Values values={filters.profiles} /></div>
            <div><small>{translate("Degradation")}</small><Values values={filters.degradations} /></div>
            <div><small>{translate("Characteristic")}</small><Values values={filters.characteristics} /></div>
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>{translate("Form (")}{synthetic.forms.length})</h3></div>
          {synthetic.forms.length === 0 ? <div className="synthetic-empty" data-testid="synthetic-forms-empty">
            <strong>{translate("Chưa có thông tin form")}</strong>
            <p>{translate("Nhập dữ liệu kèm tên form để xem số mẫu, số trang và chất lượng của từng form.")}</p>
          </div> : <div className="dataset-viewer-scroll">
            <table className="dataset-viewer-table synthetic-forms-table">
              <thead>
                <tr>
                  <th>{translate("Form")}</th><th>{translate("Truth")}</th><th>{translate("Mẫu")}</th><th>{translate("Trang")}</th><th>{translate("Box")}</th><th>{translate("Profile")}</th><th>{translate("Content")}</th>
                  <th>TEDS-S</th>
                </tr>
              </thead>
              <tbody>
                {synthetic.forms.map((form) => (
                  <tr key={form.form}>
                    <td className="dataset-file-name" title={form.form}>
                      <button type="button" className="hub-image-file-link" data-testid={`synthetic-form-${form.form}`}
                        onClick={() => onOpenForm(form.form)}>{form.form}</button>
                    </td>
                    <td><span className="dataset-value-pill">{form.truth}</span></td>
                    <td>{form.samples.toLocaleString(intlLocale)}</td>
                    <td>{form.pages.toLocaleString(intlLocale)}</td>
                    <td>{form.boxes.toLocaleString(intlLocale)}</td>
                    <td>{form.profiles.join(", ") || "—"}</td>
                    <td>{score(form.content_score)}</td>
                    <td>{score(form.teds_s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>}
        </section>
      </div>
    </div>
  );
}
