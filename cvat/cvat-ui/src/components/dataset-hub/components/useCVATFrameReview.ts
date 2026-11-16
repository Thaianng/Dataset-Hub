import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useSelector } from "react-redux";
import type { CombinedState } from "reducers";
import { getFrameReview, type FrameReview } from "../api/client";

export default function useCVATFrameReview(): UseQueryResult<FrameReview | null> {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const user = useSelector((state: CombinedState) => state.auth.user?.id);
  const saving = useSelector((state: CombinedState) => state.annotation.annotations.saving.uploading);
  const issuesRevision = useSelector((state: CombinedState) => state.review.issues.map((issue) => `${issue.id}:${issue.resolved}`).join("|"));
  const issueFetching = useSelector((state: CombinedState) => state.review.fetching.issueId);
  return useQuery({
    queryKey: ["frame-review", user, job?.id, frame, job?.stage, job?.state, saving, issuesRevision, issueFetching],
    queryFn: ({ signal }) => getFrameReview(job!.id, frame, signal),
    enabled: !!job?.twoLevelReview && !saving,
    staleTime: 0,
  });
}
