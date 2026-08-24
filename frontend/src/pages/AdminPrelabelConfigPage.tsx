import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import "../components/hf/hf-list.css";
import { ApiError, getPrelabelConfig, updatePrelabelConfig } from "../api/client";
import type { PrelabelConfigResponse, PrelabelConfigUpdateRequest } from "../api/types";

type FormState = PrelabelConfigUpdateRequest;

function toFormState(config: PrelabelConfigResponse): FormState {
  const { updated_by: _updatedBy, updated_at: _updatedAt, ...form } = config;
  return form;
}

/**
 * Sửa provider prelabel (URL + hình dạng JSON response) qua UI, không cần
 * sửa .env/restart storage-api — xem storage_api/db/prelabel_config.py.
 * Có hiệu lực từ lần chạy prelabel TIẾP THEO; một run đang chạy dở giữ
 * nguyên config lúc nó bắt đầu.
 *
 * Trang này không tự kiểm quyền admin — App.tsx chỉ hiện link dẫn tới đây khi
 * useCurrentUser().is_admin, còn quyền THẬT nằm ở backend (403 nếu gọi PUT
 * bằng key không phải admin). Vào thẳng URL mà không phải admin vẫn tải được
 * form nhưng gặp 403 ngay từ GET đầu tiên.
 */
export default function AdminPrelabelConfigPage() {
  const [form, setForm] = useState<FormState | null>(null);
  const [savedBy, setSavedBy] = useState<{ updated_by: string; updated_at: string } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getPrelabelConfig()
      .then((config) => {
        if (!active) return;
        setForm(toFormState(config));
        setSavedBy({ updated_by: config.updated_by, updated_at: config.updated_at });
      })
      .catch((err: unknown) => {
        if (!active) return;
        setLoadError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
      });
    return () => {
      active = false;
    };
  }, []);

  function setField<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => (current ? { ...current, [key]: value } : current));
    setSaved(false);
  }

  async function handleSave() {
    if (!form) return;
    setBusy(true);
    setSaveError(null);
    try {
      const updated = await updatePrelabelConfig(form);
      setForm(toFormState(updated));
      setSavedBy({ updated_by: updated.updated_by, updated_at: updated.updated_at });
      setSaved(true);
    } catch (err) {
      setSaveError(err instanceof ApiError ? `${err.status}: ${err.message}` : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="hf-scope">
      <header className="topbar wizard-topbar">
        <Link className="brand" to="/datasets" style={{ textDecoration: "none" }}>
          <span className="brandmark" />
          Dataset Hub
        </Link>
        <span className="topbar-divider" />
        <span className="topbar-context">Cấu hình prelabel</span>
        <div className="spacer" />
        <Link className="toplink wizard-exit" to="/datasets">
          <span aria-hidden="true">←</span> Về danh sách
        </Link>
      </header>

      <div className="wizard">
        <header className="wizard-intro">
          <div>
            <span className="wizard-eyebrow">Admin</span>
            <h1>Provider prelabel</h1>
            <p>
              Đổi URL và cách đọc JSON trả về của service prelabel (OCR/layout). Áp dụng ngay
              từ lần chạy tiếp theo, không cần restart server.
            </p>
          </div>
        </header>

        {loadError && <div className="note error wizard-error">{loadError}</div>}

        {form && (
          <section className="wizard-panel">
            <h2>Kết nối</h2>
            <p className="empty-hint">
              Base URL gồm cả tiền tố API của service đó (vd http://idp-api:8000/api/v1).
            </p>
            <div className="form-grid">
              <label className="span-2">
                <span>Base URL *</span>
                <input
                  value={form.base_url}
                  onChange={(event) => setField("base_url", event.target.value)}
                  placeholder="http://idp-prelabel-api:8000/api/v1"
                />
              </label>
              <label>
                <span>Concurrency (1–16)</span>
                <input
                  type="number"
                  min={1}
                  max={16}
                  value={form.concurrency}
                  onChange={(event) => setField("concurrency", Number(event.target.value))}
                />
              </label>
              <label>
                <span>Poll interval (giây)</span>
                <input
                  type="number"
                  min={0}
                  step="0.1"
                  value={form.poll_interval_seconds}
                  onChange={(event) => setField("poll_interval_seconds", Number(event.target.value))}
                />
              </label>
              <label>
                <span>Submit timeout (giây)</span>
                <input
                  type="number"
                  min={0}
                  step="0.1"
                  value={form.submit_timeout_seconds}
                  onChange={(event) => setField("submit_timeout_seconds", Number(event.target.value))}
                />
              </label>
              <label>
                <span>Session timeout (giây)</span>
                <input
                  type="number"
                  min={0}
                  step="0.1"
                  value={form.session_timeout_seconds}
                  onChange={(event) => setField("session_timeout_seconds", Number(event.target.value))}
                />
              </label>
            </div>

            <h2>Hình dạng JSON response</h2>
            <p className="empty-hint">
              Đường dẫn/tên field trong JSON trả về của provider. Để trống nghĩa là provider
              không có phần đó (vd không có bảng riêng). Mặc định khớp IDP-Prelabel-Pipeline.
            </p>
            <div className="form-grid">
              <label>
                <span>Page path</span>
                <input
                  value={form.response_page_path}
                  onChange={(event) => setField("response_page_path", event.target.value)}
                  placeholder="pages.0"
                />
              </label>
              <label>
                <span>Chunks field *</span>
                <input
                  value={form.response_chunks_field}
                  onChange={(event) => setField("response_chunks_field", event.target.value)}
                  placeholder="chunks"
                />
              </label>
              <label>
                <span>Tables field</span>
                <input
                  value={form.response_tables_field}
                  onChange={(event) => setField("response_tables_field", event.target.value)}
                  placeholder="tables.tables"
                />
              </label>
              <label>
                <span>Objects field</span>
                <input
                  value={form.response_objects_field}
                  onChange={(event) => setField("response_objects_field", event.target.value)}
                  placeholder="objects"
                />
              </label>
              <label>
                <span>ID field *</span>
                <input
                  value={form.response_id_field}
                  onChange={(event) => setField("response_id_field", event.target.value)}
                  placeholder="id"
                />
              </label>
              <label>
                <span>Label field *</span>
                <input
                  value={form.response_label_field}
                  onChange={(event) => setField("response_label_field", event.target.value)}
                  placeholder="label"
                />
              </label>
              <label>
                <span>Bbox field *</span>
                <input
                  value={form.response_bbox_field}
                  onChange={(event) => setField("response_bbox_field", event.target.value)}
                  placeholder="bbox"
                />
              </label>
              <label>
                <span>Content field *</span>
                <input
                  value={form.response_content_field}
                  onChange={(event) => setField("response_content_field", event.target.value)}
                  placeholder="content"
                />
              </label>
              <label>
                <span>Content HTML field</span>
                <input
                  value={form.response_content_html_field}
                  onChange={(event) => setField("response_content_html_field", event.target.value)}
                  placeholder="content_html"
                />
              </label>
              <label>
                <span>Reading order field</span>
                <input
                  value={form.response_reading_order_field}
                  onChange={(event) => setField("response_reading_order_field", event.target.value)}
                  placeholder="reading_order"
                />
              </label>
              <label>
                <span>Score field</span>
                <input
                  value={form.response_score_field}
                  onChange={(event) => setField("response_score_field", event.target.value)}
                  placeholder="score"
                />
              </label>
            </div>

            {saveError && <div className="note error">{saveError}</div>}
            {saved && !saveError && (
              <div className="note">Đã lưu. Có hiệu lực từ lần chạy prelabel tiếp theo.</div>
            )}
            {savedBy && (
              <p className="empty-hint">
                Sửa lần cuối bởi {savedBy.updated_by} lúc {new Date(savedBy.updated_at).toLocaleString()}
              </p>
            )}

            <div className="wizard-actions">
              <button className="btn primary" onClick={handleSave} disabled={busy}>
                {busy ? "Đang lưu…" : "Lưu"}
              </button>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
