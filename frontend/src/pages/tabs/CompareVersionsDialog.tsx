import { useEffect, useState } from "react";
import { ApiError, compareVersions } from "../../api/client";
import type { VersionCompareResponse } from "../../api/types";

export default function CompareVersionsDialog({
  datasetId,
  versionA,
  versionB,
  onClose,
}: {
  datasetId: string;
  versionA: string;
  versionB: string;
  onClose: () => void;
}) {
  const [result, setResult] = useState<VersionCompareResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    compareVersions(datasetId, versionA, versionB)
      .then(setResult)
      .catch((err) => {
        setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      })
      .finally(() => setLoading(false));
  }, [datasetId, versionA, versionB]);

  return (
    <div className="modal-overlay" role="presentation" onClick={onClose}>
      <div
        className="modal-panel compare-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="compare-versions-title"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="compare-versions-title">
          So sánh {versionA} ↔ {versionB}
        </h2>

        {loading && <p className="empty-hint">Đang tính so sánh…</p>}
        {error && <div className="note error">{error}</div>}

        {result && (
          <>
            <div className="compare-summary">
              <div>
                <strong>{result.common_count.toLocaleString()}</strong>
                <span>ảnh chung</span>
              </div>
              <div>
                <strong>+{result.added_count.toLocaleString()}</strong>
                <span>thêm ở {versionB}</span>
              </div>
              <div>
                <strong>-{result.removed_count.toLocaleString()}</strong>
                <span>bớt so với {versionA}</span>
              </div>
            </div>

            <h3>Split counts</h3>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Split</th>
                  <th>{versionA}</th>
                  <th>{versionB}</th>
                </tr>
              </thead>
              <tbody>
                {Object.keys({ ...result.split_counts_a, ...result.split_counts_b }).map((split) => (
                  <tr key={split}>
                    <td>{split}</td>
                    <td>{result.split_counts_a[split] ?? 0}</td>
                    <td>{result.split_counts_b[split] ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>

            {(result.annotation_sets_added.length > 0 || result.annotation_sets_removed.length > 0) && (
              <>
                <h3>Annotation sets</h3>
                <p className="empty-hint">
                  +{result.annotation_sets_added.length} set mới, -{result.annotation_sets_removed.length}{" "}
                  set không còn xuất hiện.
                </p>
              </>
            )}

            {result.added_sample.length > 0 && (
              <>
                <h3>Mẫu ảnh mới (tối đa 100)</h3>
                <p className="empty-hint mono">{result.added_sample.slice(0, 20).map((h) => h.slice(0, 12)).join(", ")}</p>
              </>
            )}
          </>
        )}

        <div className="wizard-actions">
          <button type="button" className="btn" onClick={onClose}>
            Đóng
          </button>
        </div>
      </div>
    </div>
  );
}
