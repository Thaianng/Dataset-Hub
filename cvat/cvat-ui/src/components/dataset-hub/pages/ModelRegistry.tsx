import { formatMessage, translate } from "i18n";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert, Button, Popconfirm, Select, Table, Tag,
} from "antd";
import { DeleteOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  deleteIvpRepository, deleteIvpRevision, getIvpConnection, getIvpDeployments, getIvpModels, getModelPublications,
} from "../api/client";
import type { IvpDeployment, IvpRevision } from "../api/client";

export default function ModelRegistry(): JSX.Element {
  const cache = useQueryClient();
  const models = useQuery({ queryKey: ["mlops", "models"], queryFn: getIvpModels, retry: false });
  const identity = useQuery({
    queryKey: ["mlops", "connection"], queryFn: getIvpConnection, retry: false, staleTime: 60000,
  });
  const deployments = useQuery({ queryKey: ["mlops", "deployments"], queryFn: getIvpDeployments, retry: false });
  const publications = useQuery({ queryKey: ["mlops", "publications"], queryFn: getModelPublications, retry: false });
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const model = models.data?.find((item) => item.repository === selected);
  const canDelete = identity.data?.permissions.includes("delete:model") &&
     model?.repository.split("/")[0] === identity.data.username;
  const uploading = publications.data?.some((item) => item.repository === selected && ["waiting_training",
    "exporting", "uploading"].includes(item.state));
  const references = (revision: IvpRevision): IvpDeployment[] => deployments.data?.filter((item) => item
    .model_version_id === revision.id ||
    (item.model_repository === revision.repository && item.model_revision === revision.revision_id)) ?? [];
  const blocked = !!busy || !canDelete || !!uploading || !deployments.data || !!deployments.error ||
     !publications.data || !!publications.error;
  async function removeRevision(repository: string, revision: string): Promise<void> {
    setBusy(revision); setError(""); setSuccess("");
    try {
      await deleteIvpRevision(repository, revision);
      await cache.invalidateQueries({ queryKey: ["mlops"] });
      setSuccess(formatMessage("Đã gỡ version {0}.", [String(revision)]));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally { setBusy(""); }
  }
  async function removeRepository(repository: string): Promise<void> {
    setBusy(repository); setError(""); setSuccess("");
    try {
      await deleteIvpRepository(repository);
      setSelected("");
      await cache.invalidateQueries({ queryKey: ["mlops"] });
      setSuccess(formatMessage("Đã gỡ model {0}.", [String(repository)]));
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); } finally { setBusy(""); }
  }
  return <section className="training-card model-registry" data-testid="model-registry">
    <div className=
      "training-list-heading"><div><h3>{translate("Version trên IVP")}</h3><p>{translate("Chọn model để xem, triển khai hoặc gỡ phiên bản.")}</p>
      </div>
      <Button icon={<ReloadOutlined />} data-testid="registry-refresh" disabled={!!busy} onClick={() => {
        void cache.invalidateQueries({ queryKey: ["mlops"] });
      }}>{translate("Làm mới")}</Button></div>
    {(models.error || identity.error || deployments.error || publications.error) && <Alert type="error" showIcon
      message={models.error?.message ?? identity.error?.message ?? deployments.error?.message ??
         publications.error?.message} />}
    {error && <Alert type="error" showIcon data-testid="registry-error" message={error} />}
    {success && <Alert type="success" showIcon data-testid="registry-success" message={success} />}
    <label htmlFor="registry-model">{translate("Model")}<Select id="registry-model" data-testid="registry-model" showSearch
      optionFilterProp="label"
      placeholder={translate("Chọn repository trên IVP")} value={selected || undefined} loading={models.isFetching} disabled={!!busy}
      options={models.data?.map((item) => ({
        value: item.repository,
        label: item.repository,
        "data-testid": `registry-model-option-${item.repository}`,
      }))} onChange={(value: string) => { setSelected(value); setError(""); setSuccess(""); }} /></label>
    {model && <>
      <div className="training-list-actions"><Tag>{model.revisions.length}{` ${translate("version")}`}</Tag>
        <Popconfirm title={formatMessage("Gỡ {0}?", [String(model.repository)])} description=
          {translate("Xoá toàn bộ version trên IVP. Checkpoint local được giữ nếu chưa giải phóng.")}
        okText={translate("Gỡ model")} cancelText={translate("Huỷ")} okButtonProps={{
          danger: true,
          "data-testid":
             "registry-confirm-model",
        }} onConfirm={() => removeRepository(model.repository)}>
          <Button danger icon={<DeleteOutlined />} data-testid="registry-delete-model" disabled={blocked ||
             model.revisions.some((revision) => references(revision).length > 0)} loading={
            busy === model.repository}>{translate("Gỡ model")}</Button>
        </Popconfirm>
        {uploading && <span className="training-hint">{translate("Đang upload.")}</span>}
      </div>
      <Table<IvpRevision> rowKey="id" dataSource={model.revisions} scroll={{ x: 640 }} pagination={{
        pageSize: 8,
        hideOnSinglePage: true,
      }}
      locale={{ emptyText: translate("Model chưa có version.") }} columns={[
        { title: translate("Version"), key: "revision", render: (_, revision) => <code>{revision.revision_id}</code> },
        {
          title: translate("Trạng thái"),
          key: "status",
          render: (_, revision) => <Tag color={
            revision.status === "COMPLETED" ? "success" : "default"}>{revision.status}</Tag>,
        },
        {
          title: translate("Dung lượng"),
          key: "size",
          render: (_, revision) => `${(revision.manifest.total_size / 1024 ** 2).toFixed(1)} MB`,
        },
        {
          title: translate("Thao tác"),
          key: "actions",
          render: (_, revision) => <div className="training-list-actions">
            {revision.status === "COMPLETED" && <Link data-testid={`registry-infer-${revision.revision_id}`}
              to={
                `/infer?repository=${encodeURIComponent(revision.repository)}&revision=${encodeURIComponent(
                  revision.revision_id)}`}>{translate("Deploy & infer")}</Link>}
            <Popconfirm title={formatMessage("Gỡ version {0}?", [String(revision.revision_id)])} description={
              formatMessage("Xoá version này khỏi {0}.", [String(revision.repository)])}
            okText={translate("Gỡ version")} cancelText={translate("Huỷ")} okButtonProps={{
              danger: true,
              "data-testid":
                   "registry-confirm-revision",
            }}
            onConfirm={() => removeRevision(revision.repository, revision.revision_id)}>
              <Button danger data-testid={`registry-delete-revision-${revision.revision_id}`} disabled={blocked ||
                   references(revision).length > 0}
              loading={busy === revision.revision_id}>{translate("Gỡ version")}</Button>
            </Popconfirm>
            {references(revision).length > 0 && <Link to={
              `/infer?deployment=${encodeURIComponent(references(revision)[0].id)}`}>{translate("Gỡ deployment trước")}</Link>}
          </div>,
        },
      ]} />
    </>}
  </section>;
}
