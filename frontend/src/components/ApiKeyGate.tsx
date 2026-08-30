import { useEffect, useState, type ReactNode } from "react";
import {
  ApiError,
  clearStoredApiKey,
  getCurrentUser,
  getStoredApiKey,
  setStoredApiKey,
} from "../api/client";
import type { CurrentUserResponse } from "../api/types";

async function loadCurrentUserWithRetry(): Promise<CurrentUserResponse> {
  let lastError: unknown = new Error("Current user request did not run");
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      return await getCurrentUser();
    } catch (error) {
      lastError = error;
      // 401/403 là câu trả lời DỨT KHOÁT của server (key sai, key đã bị thu
      // hồi, hoặc đang dùng service key) — thử lại chỉ làm chậm thông báo lỗi
      // đi một nhịp mà kết quả không đổi. Chỉ lỗi mạng/5xx mới đáng thử lại.
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        throw error;
      }
      if (attempt < 2) {
        console.warn("Retrying active API session identity request", { attempt, error });
      }
    }
  }
  throw lastError;
}

/**
 * "Không xác định" nói đúng một điều: có gì đó hỏng. Người dùng không biết là
 * key sai hay API không với tới được — hai nguyên nhân sửa theo hai cách hoàn
 * toàn khác nhau, nên phải nói ra.
 */
function describeSessionError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "API key bị từ chối (401)";
    if (error.status === 403) return "Key không đại diện user (403)";
    return `API trả lỗi ${error.status}`;
  }
  // fetch ném TypeError khi request không tới được server: API chưa chạy, sai
  // cổng/proxy, hoặc bị CORS chặn (CORS_ALLOW_ORIGINS trong compose.yaml).
  return "Không gọi được API";
}

/**
 * Không phải login thật (không có session/token hết hạn ở backend) — chỉ là
 * nơi dán API key một lần, lưu localStorage, mọi request sau đó tự gắn header
 * qua api/client.ts::request(). Sai key vẫn qua được gate này (chỉ kiểm tra
 * "có chuỗi hay không"), lỗi 401 thật sự xảy ra ở lần gọi API đầu tiên —
 * chấp nhận được vì đây là công cụ nội bộ, không phải màn hình bảo mật.
 */
export default function ApiKeyGate({ children }: { children: ReactNode }) {
  const [key, setKey] = useState(getStoredApiKey());
  const [input, setInput] = useState("");
  const [sessionUser, setSessionUser] = useState<CurrentUserResponse | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);

  useEffect(() => {
    if (!key) {
      setSessionUser(null);
      setSessionError(null);
      return;
    }
    let active = true;
    setSessionError(null);
    loadCurrentUserWithRetry()
      .then((user) => {
        if (active) setSessionUser(user);
      })
      .catch((error: unknown) => {
        if (active) setSessionError(describeSessionError(error));
        console.error("Could not load the active API session identity", { error });
      });
    return () => {
      active = false;
    };
  }, [key]);

  if (key) {
    return (
      <>
        {children}
        <aside className="api-session-control" aria-label="Phiên API đang đăng nhập">
          <span className="api-session-avatar" aria-hidden="true">
            {sessionUser?.display_name.slice(0, 1).toUpperCase() ?? "A"}
          </span>
          <span className="api-session-copy">
            <small>{sessionError === null ? "Phiên API đang dùng" : "Phiên API lỗi"}</small>
            <strong
              title={
                sessionError === null
                  ? undefined
                  : `${sessionError} — GET /v1/me không trả về danh tính. Mở DevTools › Network để xem chi tiết.`
              }
            >
              {sessionUser?.display_name ?? sessionError ?? "Đang xác thực…"}
            </strong>
          </span>
          {sessionUser?.is_admin && <span className="api-session-role">Admin</span>}
          <button
            className="api-key-logout"
            type="button"
            onClick={() => {
              clearStoredApiKey();
              setSessionUser(null);
              setSessionError(null);
              setKey(null);
            }}
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M10 5H5v14h5" />
              <path d="M14 8l4 4-4 4M8 12h10" />
            </svg>
            Đăng xuất
          </button>
        </aside>
      </>
    );
  }

  return (
    <div
      className="api-key-page"
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        minHeight: "100vh",
      }}
    >
      <form
        className="api-key-form"
        onSubmit={(event) => {
          event.preventDefault();
          const trimmed = input.trim();
          if (!trimmed) return;
          setStoredApiKey(trimmed);
          setKey(trimmed);
        }}
        style={{ display: "flex", flexDirection: "column", gap: 12, width: 320 }}
      >
        <h2>Dataset Hub</h2>
        <label>
          <span>API Key</span>
          <input
            type="password"
            autoFocus
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder="dh_..."
            style={{ width: "100%" }}
          />
        </label>
        <button type="submit" className="btn primary" disabled={input.trim() === ""}>
          Tiếp tục
        </button>
      </form>
    </div>
  );
}
