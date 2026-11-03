import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { searchAssets } from "../../api/client";
import type { AliasItem } from "../../api/types";
import { pageSynthetic } from "./synthetic";

export function customLayout(item: AliasItem): { id: string; index: number; count: number } | null {
  const value = item.attrs.custom_source;
  if (typeof value !== "object" || value === null || Array.isArray(value) ||
      !("document_id" in value) || typeof value.document_id !== "string" ||
      !("page_index" in value) || typeof value.page_index !== "number" ||
      !("page_count" in value) || typeof value.page_count !== "number") return null;
  return { id: value.document_id, index: value.page_index, count: value.page_count };
}

/**
 * Các trang của cùng một tài liệu (synthetic: cùng form + sample), theo thứ tự trang.
 * Tài liệu một trang hoặc ảnh thường: chỉ chính ảnh đó. Khoá query theo tài liệu nên nhảy trang không tải lại.
 */
export function useDocumentPages(datasetId: string, item: AliasItem): AliasItem[] {
  const synthetic = pageSynthetic(item);
  const custom = customLayout(item);
  const multi = (custom !== null && custom.count > 1) || (synthetic !== null && synthetic.pages > 1);
  const query = useQuery({
    queryKey: ["dataset", datasetId, "document-pages", custom?.id, synthetic?.form, synthetic?.sample],
    queryFn: async ({ signal }) => {
      const response = await searchAssets({
        dataset_id: datasetId,
        attrs_contains: custom ? { custom_source: { document_id: custom.id } } : {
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
    const position = (entry: AliasItem): number => {
      const layout = customLayout(entry);
      if (custom && layout) return layout.index;
      return pageSynthetic(entry)!.page;
    };
    const pages = items.filter((entry) => custom !== null || pageSynthetic(entry) !== null)
      .sort((a, b) => position(a) - position(b));
    return pages.some((entry) => entry.content_sha256 === item.content_sha256) ? pages : [item];
  }, [multi, custom?.id, query.data, item]);
}
