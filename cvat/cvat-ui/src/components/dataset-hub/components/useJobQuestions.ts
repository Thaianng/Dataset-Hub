import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useSelector } from "react-redux";
import type { CombinedState } from "reducers";
import { getJobQuestions, type JobQuestions } from "../api/client";
import { createHubQueryClient } from "../api/queryClient";

// The top bar and the side bar share this list and have no common Hub provider. Wrapping the whole annotation page in
// one would remount it, and drop unsaved labels, whenever Hub credentials change.
const client = createHubQueryClient();

/** One cached list for the top bar, the side bar tab and the panel; null for a job without a Hub review team. */
export default function useJobQuestions(): UseQueryResult<JobQuestions | null> {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance?.id);
  const user = useSelector((state: CombinedState) => state.auth.user?.id);
  return useQuery({
    queryKey: ["job-questions", user, job],
    queryFn: ({ signal }) => getJobQuestions(job!, signal),
    enabled: !!job,
    // Answers arrive while the page stays open; the bell reports them, this keeps the thread itself current.
    refetchInterval: 60000,
  }, client);
}
