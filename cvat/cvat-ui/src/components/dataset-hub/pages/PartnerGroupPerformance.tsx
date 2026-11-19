import { intlLocale } from "i18n/language";
import { formatMessage, translate, type Message } from "i18n";
import { useState, type ReactNode } from "react";
import {
  Grid, Select, Table, Tooltip,
} from "antd";
import {
  acceptanceRate, sumValues, type GroupedPerson, type PerformanceBucket, type PerformanceValues,
} from "./performance-groups";

export type PerformanceMetric<K extends string> = {
  key: K; title: Message; hint?: Message; tone?: "accepted" | "rejected"; format?: (value: number) => string;
};
type Rate<K extends string> = { accepted: K; rejected: K };
type Row<K extends string> = {
  key: string; bucket: PerformanceBucket<K>; person: GroupedPerson<K> | null; children?: Row<K>[];
};

const bucketLabels = {
  ungrouped: "Chưa vào nhóm", staff: "Reviewer & quản trị", former: "Không còn trong đối tác",
} as const;

export function bucketName<K extends string>(bucket: PerformanceBucket<K>): string {
  return bucket.kind === "group" ? bucket.name ?? "" : translate(bucketLabels[bucket.kind]);
}

function display<K extends string>(metric: PerformanceMetric<K>, values: PerformanceValues<K> | null): string {
  if (values === null) return "—";
  return metric.format ? metric.format(values[metric.key]) : values[metric.key].toLocaleString(intlLocale);
}

function displayRate<K extends string>(rate: Rate<K>, values: PerformanceValues<K> | null): string {
  const share = values === null ? null : acceptanceRate(values[rate.accepted], values[rate.rejected]);
  return share === null ? "—" : `${(share * 100).toLocaleString(intlLocale, { maximumFractionDigits: 1 })}%`;
}

/**
 * One row per group with its subtotal, the group's people underneath and a grand total.
 * Cell test ids keep the per-person `${testId}-${person}-${metric}` form used by the flat table.
 */
export default function GroupedPerformance<K extends string>({
  buckets, metrics, rate, renderPerson, renderActions, testId, cardPrefix, empty, label,
}: {
  buckets: PerformanceBucket<K>[]; metrics: PerformanceMetric<K>[]; rate: Rate<K> | null;
  renderPerson: (person: GroupedPerson<K>) => ReactNode;
  renderActions: ((person: GroupedPerson<K>) => ReactNode) | null;
  /** Mobile cards: `${cardPrefix}s` wraps the list and each card is `${cardPrefix}-${person}`. */
  testId: string; cardPrefix: string; empty: ReactNode; label: string;
}): JSX.Element {
  const compact = Grid.useBreakpoint().sm === false;
  const [focus, setFocus] = useState<string>("all");
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const shown = buckets.filter((bucket) => focus === "all" || bucket.key === focus);
  const keys = metrics.map((metric) => metric.key);
  const total = sumValues(keys, shown.map((bucket) => bucket.totals));
  const filter = buckets.length > 1 && <Select className="partner-group-filter" data-testid={`${testId}-group-filter`}
    aria-label={translate("Lọc theo nhóm")} value={buckets.some((bucket) => bucket.key === focus) ? focus : "all"}
    onChange={setFocus} options={[{ value: "all", label: translate("Tất cả nhóm") },
      ...buckets.map((bucket) => ({ value: bucket.key, label: bucketName(bucket) }))]} />;
  const cell = (metric: PerformanceMetric<K>, values: PerformanceValues<K> | null, id: string): JSX.Element => (
    <span className="partner-count" data-kind={metric.tone ?? metric.key} data-testid={id}
      data-empty={values === null || values[metric.key] === 0}>{display(metric, values)}</span>
  );
  const heading = (bucket: PerformanceBucket<K>): JSX.Element => <div className="partner-group-name">
    <strong>{bucketName(bucket)}</strong>
    <span>{formatMessage("{0} người", [String(bucket.people.length)])}</span>
  </div>;

  if (!shown.length) return <>{filter}{empty}</>;
  if (compact) {
    return <div className="partner-group-performance" aria-label={label}>
      {filter}
      <div data-testid={`${cardPrefix}s`}>
        {shown.map((bucket) => <section key={bucket.key} className="partner-group-bucket"
          data-testid={`${testId}-bucket-${bucket.key}`}>
          <header>{heading(bucket)}<dl>{metrics.slice(0, 2).map((metric) => <div key={metric.key}>
            <dt>{translate(metric.title)}</dt><dd>{display(metric, bucket.totals)}</dd></div>)}</dl></header>
          <ul className="partner-performance-cards">
            {bucket.people.map((person) => <li key={person.id} data-testid={`${cardPrefix}-${person.id}`}>
              <header>{renderPerson(person)}{renderActions?.(person)}</header>
              <dl>{metrics.map((metric) => <div key={metric.key}>
                <dt>{translate(metric.title)}</dt>
                <dd>{cell(metric, person.values, `${testId}-card-${person.id}-${metric.key}`)}</dd>
              </div>)}
              {rate && <div><dt>{translate("Tỷ lệ đạt")}</dt><dd>{displayRate(rate, person.values)}</dd></div>}</dl>
            </li>)}
          </ul>
        </section>)}
      </div>
    </div>;
  }

  const rows: Row<K>[] = shown.map((bucket) => ({
    key: bucket.key,
    bucket,
    person: null,
    children: bucket.people.map((person) => ({ key: `${bucket.key}:${person.id}`, bucket, person })),
  }));
  return <div className="partner-group-performance" aria-label={label}>
    {filter}
    <div className="partner-performance-table">
      <Table<Row<K>> rowKey="key" size="small" tableLayout="fixed" dataSource={rows} scroll={{ x: 820 }} pagination={false}
        rowClassName={(row) => (row.person ? "" : "partner-group-row")}
        expandable={{
          expandedRowKeys: shown.filter((bucket) => !collapsed.has(bucket.key)).map((bucket) => bucket.key),
          onExpand: (open, row) => setCollapsed((previous) => {
            const next = new Set(previous);
            if (open) next.delete(row.key); else next.add(row.key);
            return next;
          }),
        }}
        onRow={(row) => (row.person ? { "data-testid": `${testId}-annotator-${row.person.id}`, "aria-label": row.person.name } :
          { "data-testid": `${testId}-group-${row.bucket.key}` })}
        columns={[
          {
            title: translate("Nhóm / thành viên"),
            key: "name",
            width: 260,
            render: (_, row) => (row.person ? renderPerson(row.person) : heading(row.bucket)),
          },
          ...metrics.map((metric) => ({
            title: metric.hint ?
              <Tooltip title={translate(metric.hint)}>{translate(metric.title)}</Tooltip> :
              translate(metric.title),
            key: metric.key,
            align: "right" as const,
            render: (_: object, row: Row<K>) => (row.person ?
              cell(metric, row.person.values, `${testId}-${row.person.id}-${metric.key}`) :
              cell(metric, row.bucket.totals, `${testId}-${row.bucket.key}-${metric.key}`)),
          })),
          ...(rate ? [{
            title: <Tooltip title={translate("Ảnh được duyệt trên tổng số ảnh đã review.")}>{translate("Tỷ lệ đạt")}</Tooltip>,
            key: "rate",
            align: "right" as const,
            width: 110,
            render: (_: object, row: Row<K>) => displayRate(rate, row.person ? row.person.values : row.bucket.totals),
          }] : []),
          ...(renderActions ? [{
            title: "",
            key: "actions",
            width: 80,
            render: (_: object, row: Row<K>) => (row.person ? renderActions(row.person) : null),
          }] : []),
        ]}
        summary={() => <Table.Summary.Row className="partner-group-total">
          <Table.Summary.Cell index={0}><strong>{translate("Tổng")}</strong></Table.Summary.Cell>
          {metrics.map((metric, index) => <Table.Summary.Cell key={metric.key} index={index + 1} align="right">
            {cell(metric, total, `${testId}-total-${metric.key}`)}</Table.Summary.Cell>)}
          {rate && <Table.Summary.Cell index={metrics.length + 1} align="right">{displayRate(rate, total)}</Table.Summary.Cell>}
          {renderActions && <Table.Summary.Cell index={metrics.length + (rate ? 2 : 1)} />}
        </Table.Summary.Row>} />
    </div>
  </div>;
}
