import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  LinkOutlined, DisconnectOutlined, PlusOutlined, CloseOutlined, ArrowRightOutlined, DatabaseOutlined,
} from "@ant-design/icons";
import {
  addDatasetLink, getDatasetLinks, removeDatasetLink, searchDatasets,
} from "../../api/client";
import type { DatasetLinks, DatasetResponse } from "../../api/types";
import { useCurrentUser } from "../../api/useCurrentUser";
import "./dataset-links.css";

export default function DatasetLinksPanel({ dataset }: { dataset: DatasetResponse }): JSX.Element {
  const user = useCurrentUser();
  const client = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const key = ["dataset-links", user?.user_id, dataset.dataset_id];
  const links = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => getDatasetLinks(dataset.dataset_id, signal),
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  function saved(next: DatasetLinks): void {
    client.setQueryData(key, next);
    void client.invalidateQueries({ queryKey: ["dataset-links"] });
  }
  const add = useMutation({ mutationFn: (id: string) => addDatasetLink(dataset.dataset_id, id), onSuccess: saved });
  const remove = useMutation({
    mutationFn: (id: string) => removeDatasetLink(dataset.dataset_id, id),
    onSuccess:
     saved,
  });
  const candidates = useQuery({
    queryKey: ["dataset-link-candidates", user?.user_id, search, offset],
    enabled: adding,
    queryFn: ({ signal }) => searchDatasets({ query: search || null, limit: 20, offset }, signal),
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const available = candidates.data?.items.filter((item) => item.dataset_id !== dataset.dataset_id &&
    !links.data?.sources.some((source) => source.dataset_id === item.dataset_id)) ?? [];
  const busy = add.isPending || remove.isPending;
  const error = links.error ?? add.error ?? remove.error;

  return <section className="metadata-section dataset-links" data-testid="dataset-links-panel" aria-labelledby=
    "dataset-links-heading">
    <div className="dataset-links-heading">
      <div><h3 id="dataset-links-heading"><LinkOutlined />{` ${translate("Nguồn và liên kết dataset")}`}</h3>
      </div>
      <span className={`dataset-origin-badge${dataset.is_synthetic ? " synthetic" : ""}`} data-testid=
        "dataset-synthetic-status">
        {dataset.is_synthetic ? translate("Synthetic · Dữ liệu tổng hợp") : translate("Chưa đánh dấu synthetic")}
      </span>
    </div>
    {error && <div className="note error" role="alert" data-testid="dataset-links-error">{error.message}
      {links.error && <button className="btn" type="button" onClick={() => { void links.refetch(); }}
      >{translate("Thử lại")}</button>}</div>}
    {links.isPending && <p role="status">{translate("Đang tải liên kết…")}</p>}
    {links.data && <>
      <div className="dataset-links-columns"><div className="dataset-links-group">
        <div className="dataset-links-subheading"><h4>{`${translate("Dataset gốc")} `}<span>{links.data.sources.length}</span></h4>
          {links.data.can_edit && <button className="btn" type="button" data-testid="dataset-link-open" disabled={busy}
            aria-expanded={adding} aria-controls="dataset-link-picker"
            onClick={() => { setAdding(!adding); add.reset(); remove.reset(); }}>{adding ? <CloseOutlined /> :
              <PlusOutlined />} {adding ? translate("Đóng") : translate("Thêm nguồn")}</button>}
        </div>
        {links.data.sources.length === 0 && <p className="dataset-links-empty">{translate("Chưa có nguồn hiển thị.")}{
          links.data.can_edit && ` ${translate("Thêm dataset đã dùng để tạo bộ dữ liệu này.")}`}</p>}
        <ul>{links.data.sources.map((source) => <li key={source.dataset_id} data-testid={
          `dataset-source-${source.dataset_id}`}>
          <DatabaseOutlined className="dataset-link-row-icon" /><Link to={`/datasets/${source.dataset_id}?tab=info`}
            title={`${source.owner} / ${source.slug}`}><strong>{source.pretty_name}</strong><small>{source.owner}
            </small></Link>
          {source.is_synthetic && <span className="dataset-origin-badge synthetic">{translate("Synthetic")}</span>}
          {links.data.can_edit && <button className="btn dataset-unlink" type="button" disabled={busy} data-testid={
            `dataset-unlink-${source.dataset_id}`}
          aria-label={formatMessage("Gỡ liên kết {0}", [String(source.pretty_name)])} title={translate("Chỉ gỡ liên kết, không xóa dataset hoặc ảnh")}
          onClick={() => { add.reset(); remove.mutate(source.dataset_id); }}><DisconnectOutlined /></button>}
        </li>)}</ul>
      </div>
      <div className="dataset-links-group"><h4>{`${translate("Dataset tạo từ nguồn này")} `}<span>{links.data.derived.length}</span></h4>
        {links.data.derived.length === 0 && <p className="dataset-links-empty">{translate("Chưa có dataset liên kết hiển thị.")}</p>}
        <ul>{links.data.derived.map((item) => <li key={item.dataset_id} data-testid={
          `dataset-derived-${item.dataset_id}`}>
          <DatabaseOutlined className="dataset-link-row-icon" /><Link to={`/datasets/${item.dataset_id}?tab=info`}
            title={`${item.owner} / ${item.slug}`}><strong>{item.pretty_name}</strong><small>{item.owner}
            </small></Link><ArrowRightOutlined className="dataset-link-row-icon" />
          {item.is_synthetic && <span className="dataset-origin-badge synthetic">{translate("Synthetic")}</span>}
        </li>)}</ul>
      </div>
      </div>
      {adding && <form id="dataset-link-picker" className="dataset-link-picker" data-testid="dataset-link-picker"
        onSubmit={(event) => {
          event.preventDefault(); setSearch(input.trim()); setOffset(0);
        }}>
        <label htmlFor="dataset-link-search">{translate("Tìm dataset gốc")}</label>
        <div className="dataset-link-search"><input id="dataset-link-search" data-testid="dataset-link-search"
          value={input}
          onChange={(event) => setInput(event.target.value)} placeholder={translate("Tên, slug hoặc chủ sở hữu")} />
        <button className="btn" type="submit" data-testid="dataset-link-search-submit">{translate("Tìm")}</button></div>
        <p>{translate("Chọn một hoặc nhiều nguồn. Mỗi liên kết được lưu ngay; dữ liệu không bị sao chép.")}</p>
        {candidates.error && <div className="note error" role="alert">{candidates.error.message}</div>}
        {candidates.isFetching ? <p role="status">{translate("Đang tìm dataset…")}</p> : <ul>{available.map((item) => <li key={
          item.dataset_id}>
          <DatabaseOutlined className="dataset-link-row-icon" /><div title={`${item.owner} / ${item.slug}`}
          ><strong>{item.pretty_name}</strong><small>{item.owner}{item.is_synthetic ? " · Synthetic" : ""}
            </small></div>
          <button className="btn" type="button" data-testid={`dataset-link-add-${item.dataset_id}`} disabled={busy}
            onClick={() => { remove.reset(); add.mutate(item.dataset_id); }}><LinkOutlined />{` ${translate("Liên kết")}`}</button>
        </li>)}</ul>}
        {!candidates.isFetching && !candidates.error && available.length === 0 &&
           <p>{translate("Không có dataset phù hợp trên trang này. Thử tên khác hoặc chuyển trang.")}</p>}
        {candidates.data && candidates.data.total > 20 && <div className="dataset-link-pagination">
          <button className="btn" type="button" disabled={offset === 0 || candidates.isFetching} onClick={() => setOffset(offset - 20)}>{translate("Trước")}</button>
          <span>{`${translate("Trang")} `}{Math.floor(offset / 20) + 1} / {Math.ceil(candidates.data.total / 20)}</span>
          <button className="btn" type="button" disabled={offset + 20 >= candidates.data.total ||
             candidates.isFetching} onClick={() => setOffset(offset + 20)}>{translate("Sau")}</button>
        </div>}
      </form>}

      <p className=
        "dataset-links-permission">{translate("Chỉ hiển thị các dataset bạn có quyền xem. Gỡ liên kết không xóa dữ liệu.")}</p>
    </>}
  </section>;
}
