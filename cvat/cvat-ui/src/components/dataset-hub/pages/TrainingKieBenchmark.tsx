import { formatMessage, translate } from "i18n";
import { Fragment, useState } from "react";
import { formatModelMetric as number, IDP_PLAYGROUND_URL } from "../api/training-model-versions";
import type { KieBenchmark, KieDelta, KieScores } from "../api/training-model-versions";

const COLUMNS: Array<{ key: keyof KieScores; label: string }> = [
  { key: "em", label: "EM ↑" }, { key: "em_norm", label: translate("EM chuẩn hoá ↑") },
  { key: "anls", label: "ANLS ↑" }, { key: "em_filled", label: translate("EM trường có giá trị ↑") },
  { key: "halluc", label: translate("Điền bịa ↓") }, { key: "doc_all", label: translate("Tài liệu đúng hết ↑") },
  { key: "em_macro", label: translate("EM macro theo bộ ↑") }, { key: "json_ok", label: translate("JSON hợp lệ ↑") },
];
const DETAIL_COLUMNS: Array<{ key: keyof KieScores; label: string }> = [
  { key: "em", label: "EM" }, { key: "anls", label: "ANLS" }, { key: "doc_all", label: translate("Đúng hết") },
];

function score(key: keyof KieScores, value: number | null | undefined,
  rival: number | null | undefined): React.JSX.Element | string {
  const better = value != null && rival != null && (key === "halluc" ? value < rival : value > rival);
  return better ? <b>{number(value, 2)}</b> : number(value, 2);
}

function deltaFor(bench: KieBenchmark, mine: string, other: string, suite: string): KieDelta | null {
  const direct = bench.deltas[`${mine}|${other}`]?.[suite];
  if (direct) return direct;
  const reverse = bench.deltas[`${other}|${mine}`]?.[suite];
  return reverse ? { delta: -reverse.delta, ci95: [-reverse.ci95[1], -reverse.ci95[0]] } : null;
}

function SampleLink({ group, children }: { group: string; children: React.ReactNode }): React.JSX.Element {
  return <a className="kie-sample-link" href={`${IDP_PLAYGROUND_URL}/kie_bench_samples.html?group=${encodeURIComponent(group)}`}
    target="_blank" rel="noopener noreferrer" title={translate("Xem mẫu ảnh")}>{children}</a>;
}

export default function TrainingKieBenchmark({ version, bench }: {
  version: string; bench: KieBenchmark;
}): React.JSX.Element {
  const [comparison, setComparison] = useState<string | null>(null);
  const mine = bench.runs.find((run) => run.version_id === version);
  if (!mine) return <p className="model-empty">{translate("Chưa có kết quả trên bench KIE (eval_kie).")}</p>;
  const others = bench.runs.filter((run) => run.run !== mine.run);
  const other = comparison === null ? others.find((run) => run.baseline) ?? others[0] :
    others.find((run) => run.run === comparison);
  const datasets = Object.entries(mine.datasets);
  return <div data-testid={`kie-benchmark-${version}`}>
    <div className="kie-eval-bar"><span className="kie-eval-meta">{`${translate("Bench eval_kie ·")} `}{number(bench.bench.documents, 0)}{` ${translate("tài liệu · đánh giá")} `}{mine.evaluated_at} · eval_kie/REPORT.md</span>
      {others.length > 0 && <label className="kie-compare">{`${translate("So với")} `}<select
        aria-label={formatMessage("Model so sánh với {0}", [String(version)])} data-testid={`kie-compare-${version}`}
        value={comparison ?? other?.run ?? ""} onChange={(event) => setComparison(event.target.value)}>
        {comparison !== null && !other && <option value={comparison} disabled>{translate("Model không còn trong registry")}</option>}
        {others.map((run) => <option key={run.run} value={run.run}>{run.label}</option>)}
      </select></label>}
    </div>
    {datasets.length > 0 && <details className="dataset-detail kie-dataset-detail">
      <summary data-testid={`kie-datasets-${version}`}>{translate("Chi tiết từng bộ: Data/kie và TT32 theo slice (")}{datasets.length}{` ${translate("bộ) · bấm tên bộ để xem mẫu ảnh")}`}</summary>
      <div className="kie-eval-wrap"><table className="kie-eval-table" data-testid={`kie-dataset-table-${version}`}>
        <thead><tr><th scope="col">{translate("Bộ")}</th><th scope="col">{translate("Tài liệu")}</th><th scope="col">{translate("Trường")}</th>
          {DETAIL_COLUMNS.map(({ key, label }) => <Fragment key={key}>
            <th scope="col">{label}<br /><small>{mine.label}</small></th>
            {other && <th scope="col">{label}<br /><small>{other.label}</small></th>}
          </Fragment>)}</tr></thead>
        <tbody>{datasets.map(([name, dataset]) => {
          const rival = other?.datasets[name];
          return <tr key={name}><td><SampleLink group={name}>{name}</SampleLink></td>
            <td>{number(dataset.documents, 0)}</td><td>{number(dataset.fields, 0)}</td>
            {DETAIL_COLUMNS.map(({ key }) => <Fragment key={key}>
              <td>{score(key, dataset.metrics[key], rival?.metrics[key])}</td>
              {other && <td className="muted">{score(key, rival?.metrics[key], dataset.metrics[key])}</td>}
            </Fragment>)}</tr>;
        })}</tbody>
      </table></div>
    </details>}
    <div className="kie-eval-wrap"><table className="kie-eval-table" data-testid={`kie-suite-table-${version}`}>
      <thead><tr><th scope="col">{`${translate("Suite")} `}<small>{translate("(bấm để xem mẫu)")}</small></th><th scope="col">{translate("Model")}</th>
        {COLUMNS.map(({ key, label }) => <th scope="col" key={key}>{label}</th>)}<th scope="col">{translate("Δ EM (CI 95%)")}</th>
      </tr></thead>
      <tbody>{Object.entries(mine.suites).map(([key, suite]) => {
        const rival = other?.suites[key];
        const delta = other ? deltaFor(bench, mine.run, other.run, key) : null;
        return <Fragment key={key}>
          <tr className={rival ? "" : "group-end"} data-testid={`kie-suite-${version}-${key}`}>
            <td><SampleLink group={key}><b>{suite.name}</b></SampleLink><br />
              <small>{number(suite.documents, 0)}{` ${translate("tài liệu ·")} `}{number(suite.fields, 0)}{` ${translate("trường")}`}</small></td>
            <td className="who">{mine.label}</td>
            {COLUMNS.map(({ key: metric }) => <td key={metric}>{
              score(metric, suite.metrics[metric], rival?.metrics[metric])}</td>)}
            <td data-testid={`kie-delta-${version}-${key}`}>{delta && <>{delta.delta > 0 ? "+" : ""}{number(delta.delta, 2)} <small>[{number(delta.ci95[0], 2)}; {number(delta.ci95[1], 2)}]</small></>}</td>
          </tr>
          {other && rival && <tr className="base group-end"><td /><td className="who">{other.label}</td>
            {COLUMNS.map(({ key: metric }) => <td key={metric}>{
              score(metric, rival.metrics[metric], suite.metrics[metric])}</td>)}<td />
          </tr>}
        </Fragment>;
      })}</tbody>
    </table></div>
    <p className="eval-legend">{translate("Đơn vị %, ↑ cao là tốt · ↓ thấp là tốt · số in đậm là giá trị tốt hơn giữa hai model")}</p>
  </div>;
}
