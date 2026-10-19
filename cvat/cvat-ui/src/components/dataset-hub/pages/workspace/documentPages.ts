import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { searchAssets } from "../../api/client";
import type { AliasItem } from "../../api/types";
import { pageSynthetic } from "./synthetic";

/**
 * Các trang của cùng một tài liệu (synthetic: cùng form + sample), theo thứ tự trang.
 * Tài liệu một trang hoặc ảnh thường: chỉ chính ảnh đó. Khoá query theo tài liệu nên nhảy trang không tải lại.
 */
export function useDocumentPages(datasetId: string, item: AliasItem): AliasItem[] {
  const synthetic = pageSynthetic(item);
  const multi = synthetic !== null && synthetic.pages > 1;
  const query = useQuery({
    queryKey: ["dataset", datasetId, "document-pages", synthetic?.form, synthetic?.sample],
    queryFn: async ({ signal }) => {
      const response = await searchAssets({
        dataset_id: datasetId,
        attrs_contains: {
          synthetic: {
            form:
         synthetic!.form,
            sample: synthetic!.sample,
          },
        },
        limit: 200,
      }, signal);
      return response.items;
    },
    enabled: multi,
    staleTime: 5 * 60_000,
  });
  return useMemo(() => {
    const items = multi ? query.data ?? [] : [];
    const pages = items.filter((entry) => pageSynthetic(entry) !== null)
      .sort((a, b) => pageSynthetic(a)!.page - pageSynthetic(b)!.page);
    return pages.some((entry) => entry.content_sha256 === item.content_sha256) ? pages : [item];
  }, [multi, query.data, item]);
}
