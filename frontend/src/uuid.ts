/**
 * UUIDv4 chạy được ở mọi ngữ cảnh.
 *
 * Không gọi thẳng `crypto.randomUUID()`: nó chỉ được expose trong **secure
 * context** (HTTPS, hoặc http trên localhost/127.0.0.1/[::1]). Mở dev server
 * qua IP LAN hay hostname bằng HTTP thường thì `crypto` vẫn tồn tại nhưng
 * `randomUUID` là `undefined` → "crypto.randomUUID is not a function".
 *
 * `crypto.getRandomValues()` KHÔNG bị giới hạn đó nên dùng làm đường lùi. Chỉ
 * khi cả hai đều thiếu mới rơi về Math.random — kém về mặt mật mã, nhưng ở đây
 * UUID chỉ cần duy nhất chứ không cần khó đoán (nó là khoá của bản ghi, không
 * phải token bảo mật), và server vẫn từ chối trùng bằng ràng buộc PK.
 */
export function uuid4(): string {
  const api = globalThis.crypto;
  if (typeof api?.randomUUID === "function") {
    return api.randomUUID();
  }

  const bytes = new Uint8Array(16);
  if (typeof api?.getRandomValues === "function") {
    api.getRandomValues(bytes);
  } else {
    for (let index = 0; index < bytes.length; index += 1) {
      bytes[index] = Math.floor(Math.random() * 256);
    }
  }

  // RFC 4122: version 4 ở nibble cao của byte 6, variant 10xx ở byte 8.
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;

  const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0"));
  return [
    hex.slice(0, 4).join(""),
    hex.slice(4, 6).join(""),
    hex.slice(6, 8).join(""),
    hex.slice(8, 10).join(""),
    hex.slice(10, 16).join(""),
  ].join("-");
}
