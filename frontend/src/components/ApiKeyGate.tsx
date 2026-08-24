import { useState, type ReactNode } from "react";
import { clearStoredApiKey, getStoredApiKey, setStoredApiKey } from "../api/client";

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

  if (key) {
    return (
      <>
        {children}
        <button
          className="api-key-logout"
          type="button"
          onClick={() => {
            clearStoredApiKey();
            setKey(null);
          }}
          style={{
            position: "fixed",
            bottom: 12,
            right: 12,
            zIndex: 1000,
            opacity: 0.6,
          }}
        >
          Đăng xuất
        </button>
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
