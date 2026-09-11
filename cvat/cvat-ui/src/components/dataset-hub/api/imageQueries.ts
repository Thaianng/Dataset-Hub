import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";
import { getImageWorkspace } from "./client";
import type { ImageLabels, ImageRevision } from "./types";

type ImageQueryScope = readonly (string | number | undefined)[];

/** Retain history metadata only, not a second copy of the current labels. */
export function imageHistoryOptions(scope: ImageQueryScope, datasetId: string, hash: string) {
  return infiniteQueryOptions({
    queryKey: [...scope, "image-history", hash],
    queryFn: async ({ pageParam, signal }): Promise<{ history: ImageRevision[]; cursor: string | null }> => {
      const response = await getImageWorkspace(datasetId, hash, null, null, pageParam, signal);
      return { history: response.history, cursor: response.history_cursor };
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.cursor ?? undefined,
    maxPages: 3,
    staleTime: 5000,
  });
}

/** A revision key identifies saved labels; mutable permissions are never retained here. */
export function imageRevisionOptions(scope: ImageQueryScope, datasetId: string, hash: string, revision: string) {
  return queryOptions({
    queryKey: [...scope, "image-revision", hash, revision],
    queryFn: async ({ signal }): Promise<ImageLabels[]> => {
      const response = await getImageWorkspace(datasetId, hash, null, revision, null, signal);
      return response.labels;
    },
  });
}
