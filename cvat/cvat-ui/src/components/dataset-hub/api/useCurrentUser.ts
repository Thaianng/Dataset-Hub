import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { getCurrentUser } from "./client";
import type { CurrentUserResponse } from "./types";

/**
 * `is_admin` chỉ dùng để ẩn/hiện link tới trang cấu hình prelabel — KHÔNG
 * phải cơ chế phân quyền (quyền thật luôn kiểm ở backend). undefined = đang
 * tải hoặc lỗi (vd key sai) — ẩn link trong lúc chưa chắc thay vì hiện rồi
 * người dùng bấm vào bị 403.
 */
export function useCurrentUserQuery(): UseQueryResult<CurrentUserResponse, Error> {
  return useQuery({
    queryKey: ["current-user"],
    queryFn: ({ signal }) => getCurrentUser(signal),
  });
}

export function useCurrentUser(): CurrentUserResponse | undefined {
  const query = useCurrentUserQuery();
  return query.isError ? undefined : query.data;
}
