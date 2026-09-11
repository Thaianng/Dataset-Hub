import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { getWorkingState, listDatasetVersions, listSources } from "./client";
import { useCurrentUser } from "./useCurrentUser";
import type { IngestSourceResponse, VersionResponse, WorkingState } from "./types";

export function useDatasetVersions(datasetId: string): UseQueryResult<VersionResponse[], Error> {
  const user = useCurrentUser();
  return useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "versions"],
    queryFn: () => listDatasetVersions(datasetId),
  });
}

export function useDatasetWorkingState(datasetId: string): UseQueryResult<WorkingState, Error> {
  const user = useCurrentUser();
  return useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "working-state"],
    queryFn: () => getWorkingState(datasetId),
    refetchInterval: 30_000,
  });
}

export function useDatasetSources(datasetId: string): UseQueryResult<IngestSourceResponse[], Error> {
  const user = useCurrentUser();
  return useQuery({
    queryKey: ["dataset", user?.user_id, datasetId, "sources"],
    queryFn: ({ signal }) => listSources(datasetId, signal),
    refetchInterval: (query) => query.state.data?.some((source) =>
      source.status === "ready" || source.status === "listing") ? 5000 : 30_000,
  });
}
