import { useState } from "react";
import { ApiError, freezeVersion } from "../../api/client";
import { useCurrentUser } from "../../api/useCurrentUser";
import { Icon } from "../../components/hf/icons";

export default function FreezeVersionDialog({
  datasetId,
  datasetName,
  onClose,
  onFrozen,
}: {
  datasetId: string;
  datasetName: string;
  onClose: () => void;
  onFrozen: () => void;
}) {
  const [datasetVersion, setDatasetVersion] = useState("");
  // Người tạo KHÔNG gõ tay: lấy từ chính API key đang dùng, cùng cách với
  // NewDatasetPage. Ô text tự do cũ cho phép hai người cùng bộ ghi hai cái tên
  // khác nhau vào cùng một chuỗi version, và không cái nào buộc phải khớp user
  // thật — server giờ ghi đè bằng danh tính đã xác thực
  // (deps.py::stamp_creator), ô này chỉ còn là hiển thị.
  // Rỗng = chưa tải xong /v1/me, chặn submit cho tới lúc đó.
  const createdBy = useCurrentUser()?.display_name ?? "";
  const [train, setTrain] = useState(80);
  const [val, setVal] = useState(10);
  const [test, setTest] = useState(10);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const splitTotal = train + val + test;
  const valid = datasetVersion.trim() !== "" && createdBy.trim() !== "" && splitTotal === 100;

  async function handleSubmit() {
    if (!valid) return;
    setBusy(true);
    setError(null);
    try {
      await freezeVersion({
        dataset_name: datasetName,
        dataset_version: datasetVersion.trim(),
        dataset_id: datasetId,
        created_by: createdBy.trim(),
        selector: { dataset_id: datasetId },
        split: { train, val, test },
      });
      onFrozen();
    } catch (err) {
      setError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      setBusy(false);
    }
  }

  return (
    <div className="modal-overlay" role="presentation" onClick={busy ? undefined : onClose}>
      <div
        className="modal-panel freeze-version-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="freeze-version-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="freeze-dialog-header">
          <span><Icon name="stack" /></span>
          <div>
            <small>Immutable snapshot</small>
            <h2 id="freeze-version-title">Đóng băng phiên bản mới</h2>
          </div>
          <button
            type="button"
            className="freeze-dialog-close"
            onClick={onClose}
            disabled={busy}
            aria-label="Đóng"
          >
            ×
          </button>
        </header>
        <div className="freeze-dialog-body">
          <p className="freeze-dialog-description">
            Hub sẽ đồng bộ một lần mọi project Label Studio có thay đổi chưa chốt, sau đó chụp
            ảnh + split + annotation revisions thành một snapshot bất biến dùng cho training.
            Prelabel đang chạy phải hoàn tất hoặc được dừng trước khi tạo.
          </p>

          {error && <div className="note error">{error}</div>}

          <label>
            <span>Tên phiên bản *</span>
            <input
              autoFocus
              value={datasetVersion}
              onChange={(event) => setDatasetVersion(event.target.value)}
              placeholder="v1.0.0"
              disabled={busy}
            />
          </label>

          <label>
            <span>Người tạo</span>
            <input value={createdBy || "đang tải…"} readOnly disabled />
          </label>

          <div className="freeze-split-heading">
            <span>Phân bổ dữ liệu</span>
            <strong className={splitTotal === 100 ? "valid" : "invalid"}>{splitTotal}%</strong>
          </div>
          <div className="freeze-split-preview" aria-label={`Tổng phân bổ ${splitTotal}%`}>
            <i style={{ width: `${train}%`, background: "#2f8cff" }} />
            <i style={{ width: `${val}%`, background: "#6f5cff" }} />
            <i style={{ width: `${test}%`, background: "#3fbf86" }} />
          </div>
          <div className="freeze-split-row">
            <label>
              <span>Train %</span>
              <input
                type="number"
                min={0}
                max={100}
                value={train}
                onChange={(event) => setTrain(Number(event.target.value))}
                disabled={busy}
              />
            </label>
            <label>
              <span>Val %</span>
              <input
                type="number"
                min={0}
                max={100}
                value={val}
                onChange={(event) => setVal(Number(event.target.value))}
                disabled={busy}
              />
            </label>
            <label>
              <span>Test %</span>
              <input
                type="number"
                min={0}
                max={100}
                value={test}
                onChange={(event) => setTest(Number(event.target.value))}
                disabled={busy}
              />
            </label>
          </div>
          {splitTotal !== 100 && (
            <p className="freeze-split-error">Tổng train + val + test phải bằng 100%.</p>
          )}
        </div>

        <footer className="freeze-dialog-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Huỷ
          </button>
          <button
            type="button"
            className="btn primary"
            onClick={handleSubmit}
            disabled={busy || !valid}
          >
            {busy ? "Đang đồng bộ và đóng băng…" : "Đồng bộ và đóng băng"}
          </button>
        </footer>
      </div>
    </div>
  );
}
