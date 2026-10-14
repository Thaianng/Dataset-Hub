import DatasetTabHeader from "../../components/DatasetTabHeader";
import type { SyntheticSummary } from "../workspace/synthetic";
import "./synthetic-tab.css";

function score(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(3);
}

function Values({ values }: { values: string[] }) {
  if (values.length === 0) return <span className="metadata-empty-value">Không có</span>;
  return <div className="metadata-value-list">{values.map((value) => <span key={value}>{value}</span>)}</div>;
}

// Tóm tắt dataset synthetic (metadata.synthetic); bấm một form để mở tab Dữ liệu
// đã lọc theo form đó.
export default function SyntheticTab({ synthetic, onOpenForm }: {
  synthetic: SyntheticSummary;
  onOpenForm: (form: string) => void;
}) {
  const { totals, hardness, filters } = synthetic;
  const description = [synthetic.name, synthetic.gitSha?.slice(0, 7), synthetic.labelProfile && `label profile ${synthetic.labelProfile}`,
    synthetic.finishedAt && `sinh lúc ${new Date(synthetic.finishedAt).toLocaleString("vi-VN")}`].filter(Boolean).join(" · ");
  return (
    <div className="metadata-panel synthetic-panel" data-testid="synthetic-tab">
      <DatasetTabHeader title="Synthetic" description={`Dữ liệu tổng hợp từ ${synthetic.source}: ${description}`} actions={null} />
      <div className="metadata-content">
        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>Tổng quan</h3></div>
          <div className="metadata-derived-grid">
            <div><small>Tài liệu</small><strong>{(totals.documents ?? 0).toLocaleString()}</strong></div>
            <div><small>Trang</small><strong>{(totals.pages ?? 0).toLocaleString()}</strong></div>
            <div><small>Box</small><strong>{(totals.boxes ?? 0).toLocaleString()}</strong></div>
            <div><small>Form</small><strong>{synthetic.forms.length.toLocaleString()}</strong></div>
          </div>
          {hardness && <div className="metadata-derived-grid">
            <div><small>Model đánh giá</small><strong>{hardness.model ?? "—"}</strong></div>
            <div><small>Content score</small><strong>{score(hardness.content_score)}</strong></div>
            <div><small>TEDS-S</small><strong>{score(hardness.teds_s)}</strong></div>
            <div><small>BBox F1@0.75</small><strong>{score(hardness.bbox_f1_at_75)}</strong></div>
          </div>}
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>Thành phần</h3></div>
          <div className="metadata-taxonomy-grid">
            <div><small>Nhãn bố cục</small><div className="metadata-value-list">
              {Object.entries(synthetic.labels).map(([label, count]) => <span key={label}>{label} · {count.toLocaleString()}</span>)}
            </div></div>
            <div><small>Profile augmentation</small><Values values={filters.profiles} /></div>
            <div><small>Degradation</small><Values values={filters.degradations} /></div>
            <div><small>Characteristic</small><Values values={filters.characteristics} /></div>
          </div>
        </section>

        <section className="metadata-section">
          <div className="metadata-section-heading"><h3>Form ({synthetic.forms.length})</h3></div>
          <div className="dataset-viewer-scroll">
            <table className="dataset-viewer-table synthetic-forms-table">
              <thead>
                <tr>
                  <th>Form</th><th>Truth</th><th>Mẫu</th><th>Trang</th><th>Box</th><th>Profile</th><th>Content</th><th>TEDS-S</th>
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
                    <td>{form.samples.toLocaleString()}</td>
                    <td>{form.pages.toLocaleString()}</td>
                    <td>{form.boxes.toLocaleString()}</td>
                    <td>{form.profiles.join(", ") || "—"}</td>
                    <td>{score(form.content_score)}</td>
                    <td>{score(form.teds_s)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
