import { intlLocale } from "i18n/language";
import { translate } from "i18n";
import { useEffect, useRef, useState } from "react";
import { Skeleton, Tag } from "antd";
import { Link } from "react-router-dom";
import type { DatasetCatalogItem } from "../../api/types";
import { useAuthenticatedThumbnail } from "../../api/useAuthenticatedThumbnail";
import { READINESS_BY_KEY } from "../../vocab";
import DatasetCoverage, { taskLabel } from "./DatasetCoverage";
import { Icon } from "./icons";
import "./dataset-cards.css";

function DatasetCover({ dataset }: { dataset: DatasetCatalogItem }): JSX.Element {
  const container = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  const thumbnail = useAuthenticatedThumbnail(visible && dataset.cover ? dataset.cover.content_sha256 : null);

  useEffect(() => {
    const element = container.current;
    if (!element || !dataset.cover) return () => undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      setVisible(true);
      observer.disconnect();
    }, { rootMargin: "48px 0px", threshold: 0.01 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [dataset.cover?.content_sha256]);

  return <div ref={container} className="dataset-card-cover" data-testid={`dataset-cover-${dataset.dataset_id}`}>
    {!dataset.cover ? <span className="dataset-card-placeholder"><Icon name="folderimg" />{translate("Chưa có ảnh")}</span> :
      thumbnail.error ? <span className="dataset-card-placeholder" title={thumbnail.error} data-testid={
        `dataset-cover-error-${dataset.dataset_id}`}><Icon name="image" />{translate("Không tải được ảnh")}</span> :
        thumbnail.src ? <div className="dataset-card-document"><img src={thumbnail.src}
          alt={dataset.cover.original_name} decoding="async" loading="lazy" /></div> :
          <Skeleton.Input active block className="dataset-card-cover-loading" />}
  </div>;
}

export default function DatasetCards({ datasets }: { datasets: DatasetCatalogItem[] }): JSX.Element {
  return <div className="dataset-card-grid" data-testid="catalog-card-view">
    {datasets.map((dataset) => <article key={dataset.dataset_id} className="dataset-card" data-testid={
      `dataset-card-${dataset.dataset_id}`}>
      <Link className="dataset-card-open" to={`/datasets/${encodeURIComponent(dataset.dataset_id)}`} data-testid={
        `dataset-open-${dataset.dataset_id}`}>
        <DatasetCover dataset={dataset} />
        <div className="dataset-card-heading"><h2>{dataset.pretty_name}</h2><span className="catalog-owner">{
          dataset.owner}</span><span className="dataset-card-open-icon" aria-hidden="true"><Icon name="arrow" /></span></div>
      </Link>
      <div className="dataset-card-body">
        <div className="catalog-task-badges">{dataset.task_coverage.map((task) => <Tag key={task.task} title={
          task.label} data-testid={`dataset-task-${dataset.dataset_id}-${task.task}`}>{taskLabel(task)}</Tag>)}
        {dataset.is_synthetic && <Tag color="purple">{translate("Synthetic")}</Tag>}</div>
        <div className="dataset-card-stats"><span><Icon name="image" /><strong>{
          dataset.n_assets.toLocaleString(intlLocale)}</strong>{` ${translate("ảnh")}`}</span>
        <Tag color={READINESS_BY_KEY.get(dataset.readiness)?.color}>{
          READINESS_BY_KEY.get(dataset.readiness)?.label ?? dataset.readiness}</Tag></div>
        <DatasetCoverage dataset={dataset} />
      </div>
      <footer className="dataset-card-footer"><span><Icon name="layers" />{
        dataset.n_frozen_versions.toLocaleString(intlLocale)}{` ${translate("version")}`}</span>
      <time dateTime={dataset.updated_at} title={new Date(dataset.updated_at).toLocaleString(intlLocale)}>{
        new Date(dataset.updated_at).toLocaleDateString(intlLocale)}</time></footer>
    </article>)}
  </div>;
}

export function DatasetCardsSkeleton(): JSX.Element {
  return <div className="dataset-card-grid" aria-label={translate("Đang tải dataset")}>{[0, 1, 2, 3, 4, 5].map((key) => <div key=
    {key} className="dataset-card">
    <Skeleton.Input active block className="dataset-card-cover-loading" /><div className=
      "dataset-card-body"><Skeleton active title paragraph={{ rows: 3 }} /></div>
  </div>)}</div>;
}
