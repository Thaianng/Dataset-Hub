import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useCurrentUser } from "../api/useCurrentUser";
import DatasetTabHeader from "../components/DatasetTabHeader";
import "../components/management-pages.css";
import "../components/hf/hf-list.css";
import { ApiError, restoreDataset, searchDatasets } from "../api/client";
import type { DatasetResponse } from "../api/types";
import PurgeDatasetDialog from "./tabs/PurgeDatasetDialog";
import { ListSkeleton } from "../components/ui/skeleton";

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? `${error.status}: ${error.message}` : String(error);
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat(intlLocale, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );
}

export default function TrashPage(): React.JSX.Element {
  const user = useCurrentUser();
  const client = useQueryClient();
  const trashQuery = useQuery({
    queryKey: ["hub", user?.user_id, "trash"],
    queryFn: ({ signal }) => searchDatasets({ include_trashed: true, limit: 200, offset: 0 }, signal),
    staleTime: 0,
  });
  const datasets = trashQuery.isError ? [] : trashQuery.data?.items ?? [];
  const loading = trashQuery.isPending;
  const [actionError, setError] = useState<string | null>(null);
  const error = actionError ?? trashQuery.error?.message;
  const [restoringId, setRestoringId] = useState<string | null>(null);
  const [purging, setPurging] = useState<DatasetResponse | null>(null);

  function reload(): void {
    setError(null);
    void client.invalidateQueries({ queryKey: ["hub", user?.user_id] });
    void client.invalidateQueries({ queryKey: ["dataset", user?.user_id] });
  }

  async function handleRestore(datasetId: string): Promise<void> {
    setRestoringId(datasetId);
    setError(null);
    try {
      await restoreDataset(datasetId);
      reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRestoringId(null);
    }
  }

  return (
    <div className="admin-users-page hub-management-page" data-testid="TrashPage">

      <main className="admin-users-shell">
        <DatasetTabHeader title={translate("Thùng rác")} description={translate("Khôi phục dataset trong 7 ngày hoặc xóa vĩnh viễn sau khi hết hạn.")}
          actions={<button type="button" className="btn" onClick={reload} disabled={loading} data-testid="trash-refresh">{translate("Làm mới")}</button>} />

        {error && <div className="user-form-error user-directory-error" role="alert">{error}</div>}

        {loading ? (
          <ListSkeleton rows={4} height={56} label={translate("Đang tải danh sách Trash")} />
        ) : datasets.length === 0 ? (
          <div className="user-directory-empty">{translate("Thùng rác đang trống.")}</div>
        ) : (
          <div className="user-directory-list">
            {datasets.map((dataset) => {
              const overdue = dataset.delete_at !== null && new Date(dataset.delete_at) <= new Date();
              return (
                <article className="user-directory-row" key={dataset.dataset_id}>
                  <div className="trash-row-main">
                    <div className="user-directory-identity">
                      <div>
                        <strong>{dataset.pretty_name}</strong>
                        {overdue ? (
                          <span className="user-admin-badge">{translate("Quá hạn — có thể xoá vĩnh viễn")}</span>
                        ) : (
                          <span className="user-disabled-badge">{translate("Trong thùng rác")}</span>
                        )}
                      </div>
                      <code>{dataset.slug}</code>
                      <small>
                        {overdue ?
                          translate("Đủ điều kiện xoá vĩnh viễn") :
                          formatMessage("Xoá vĩnh viễn sau {0}", [String(formatDate(dataset.delete_at ?? dataset.updated_at))])}
                      </small>
                    </div>

                    <div className="user-row-actions">
                      <button
                        type="button"
                        className="btn primary" data-testid={`trash-restore-${dataset.dataset_id}`}
                        onClick={() => { void handleRestore(dataset.dataset_id); }}
                        disabled={restoringId === dataset.dataset_id}
                      >
                        {restoringId === dataset.dataset_id ? translate("Đang khôi phục…") : "Khôi phục"}
                      </button>
                      <button
                        type="button"
                        className="btn danger" data-testid={`trash-purge-${dataset.dataset_id}`}
                        onClick={() => setPurging(dataset)}
                      >{translate("Xoá vĩnh viễn")}</button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </main>

      {purging && (
        <PurgeDatasetDialog
          dataset={purging}
          onCancel={() => setPurging(null)}
          onPurged={() => {
            setPurging(null);
            reload();
          }}
        />
      )}
    </div>
  );
}
