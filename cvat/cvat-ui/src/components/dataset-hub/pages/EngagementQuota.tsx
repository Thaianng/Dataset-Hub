import { useState } from "react";
import {
  Button, Empty, Form, Input, InputNumber, Pagination, Tag,
} from "antd";
import { SearchOutlined } from "@ant-design/icons";
import { formatMessage, translate } from "i18n";
import { intlLocale } from "i18n/language";
import { saveEngagementQuota, savePartnerPersonQuota, type DatasetEngagement } from "../api/client";

type QuotaValues = { jobs: number; rejects: number };
const pageSize = 8;

function QuotaFields(): JSX.Element {
  return <>
    <Form.Item name="jobs" label={translate("Job/người")} rules={[{ required: true }]}>
      <InputNumber min={1} max={1000} />
    </Form.Item>
    <Form.Item name="rejects" label={translate("Ngưỡng trả sửa")} rules={[{ required: true }]}>
      <InputNumber min={1} max={100} />
    </Form.Item>
  </>;
}

export default function EngagementQuota({
  item, busy, perform,
}: {
  item: DatasetEngagement; busy: boolean; perform: (action: () => Promise<object>) => Promise<void>;
}): JSX.Element {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const term = search.trim().toLocaleLowerCase(intlLocale);
  const members = [...item.members].sort((left, right) => Number(right.reviewer) - Number(left.reviewer) ||
    left.name.localeCompare(right.name, intlLocale, { numeric: true }));
  const matching = members.filter((member) => member.name.toLocaleLowerCase(intlLocale).includes(term));
  const currentPage = Math.min(page, Math.max(1, Math.ceil(matching.length / pageSize)));
  const first = (currentPage - 1) * pageSize;
  const visible = new Set(matching.slice(first, first + pageSize).map((member) => member.id));
  const quotas = new Map(item.quotas.map((quota) => [quota.user_id, quota]));
  const disabled = busy || item.closed;

  return <div className="partner-quota" data-testid="engagement-quota-panel">
    {item.can_manage_quota && <section>
      <h3>{translate("Hạn mức chung")}</h3>
      <Form name={`partner-engagement-quota-${item.id}`} className="partner-quota-form"
        layout="vertical" disabled={disabled} requiredMark={false}
        initialValues={{ jobs: item.max_active_jobs, rejects: item.max_rejections }}
        onFinish={(values: QuotaValues) => {
          void perform(() => saveEngagementQuota(item.id, values.jobs, values.rejects));
        }}>
        <QuotaFields />
        <Button htmlType="submit" data-testid={`engagement-quota-${item.id}`} loading={busy}>{translate("Lưu quota")}</Button>
      </Form>
    </section>}
    <section>
      <header className="partner-quota-heading">
        <div className="partner-section-heading">
          <h3>{translate("Hạn mức theo người")}</h3>
          <span className="partner-total-tag">{formatMessage("{0} thành viên", [String(matching.length)])}</span>
        </div>
        {members.length > 0 && <Input prefix={<SearchOutlined aria-hidden="true" />} allowClear value={search}
          aria-label={translate("Tìm thành viên")} placeholder={translate("Tìm thành viên")} data-testid="partner-quota-search"
          onChange={(event) => { setSearch(event.target.value); setPage(1); }} />}
      </header>
      <div className="partner-quota-list">
        {matching.length > 0 && <div className="partner-quota-columns" aria-hidden="true">
          <span>{translate("Thành viên")}</span><span>{translate("Job/người")}</span>
          <span>{translate("Ngưỡng trả sửa")}</span>
        </div>}
        {members.map((member) => {
          const quota = quotas.get(member.id);
          return <Form key={member.id} name={`partner-person-quota-${member.id}`} className="partner-person-quota"
            hidden={!visible.has(member.id)} layout="vertical" disabled={disabled} requiredMark={false}
            initialValues={{
              jobs: quota?.max_active_jobs ?? item.max_active_jobs,
              rejects: quota?.max_rejections ?? item.max_rejections,
            }}
            onFinish={(values: QuotaValues) => {
              void perform(() => savePartnerPersonQuota(item.id, member.id, values.jobs, values.rejects));
            }}>
            <div className="partner-quota-person">
              <span className="partner-avatar" aria-hidden="true">{member.name.slice(0, 1).toLocaleUpperCase(intlLocale)}</span>
              <div><strong>{member.name}</strong>{member.reviewer && <Tag>{translate("Reviewer")}</Tag>}</div>
            </div>
            <QuotaFields />
            <Button htmlType="submit" data-testid={`person-quota-${member.id}`}>{translate("Lưu")}</Button>
          </Form>;
        })}
        {!matching.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={translate(members.length ? "Không có kết quả" : "Chưa có thành viên")} />}
      </div>
      <Pagination className="partner-person-pagination" current={currentPage} pageSize={pageSize}
        total={matching.length} hideOnSinglePage showSizeChanger={false} onChange={setPage} />
    </section>
  </div>;
}
