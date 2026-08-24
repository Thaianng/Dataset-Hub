import { useEffect, useState } from "react";
import { getCurrentUser } from "./client";
import type { CurrentUserResponse } from "./types";

/**
 * `is_admin` chỉ dùng để ẩn/hiện link tới trang cấu hình prelabel — KHÔNG
 * phải cơ chế phân quyền (quyền thật luôn kiểm ở backend). undefined = đang
 * tải hoặc lỗi (vd key sai) — ẩn link trong lúc chưa chắc thay vì hiện rồi
 * người dùng bấm vào bị 403.
 */
export function useCurrentUser(): CurrentUserResponse | undefined {
  const [user, setUser] = useState<CurrentUserResponse | undefined>(undefined);

  useEffect(() => {
    let active = true;
    getCurrentUser()
      .then((response) => {
        if (active) setUser(response);
      })
      .catch(() => {
        if (active) setUser(undefined);
      });
    return () => {
      active = false;
    };
  }, []);

  return user;
}
