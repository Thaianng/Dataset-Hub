import { translate } from "i18n";
import { useQuery } from "@tanstack/react-query";
import { useSelector } from "react-redux";
import { Alert, Spin } from "antd";
import type { CombinedState } from "reducers";
import { getFrameDocumentLabels } from "../api/client";
import HubQueryProvider from "../api/HubQueryProvider";
import DocumentKie, { documentAnswers } from "../pages/workspace/DocumentKie";

function DocumentKieContext(): JSX.Element | null {
  const job = useSelector((state: CombinedState) => state.annotation.job.instance);
  const frame = useSelector((state: CombinedState) => state.annotation.player.frame.number);
  const user = useSelector((state: CombinedState) => state.auth.user?.id);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const query = useQuery({
    queryKey: ["document-kie-context", user, job?.id, frame],
    queryFn: async ({ signal }) => documentAnswers(await getFrameDocumentLabels(job!.id, frame, signal), null),
    enabled: !!job && !preview,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  if (!job || preview) return null;
  if (query.error) {
    return <Alert type="error" showIcon message={translate("Không tải được đáp án tài liệu")}
      description={String(query.error)} data-testid="document-kie-error" />;
  }
  if (query.isPending) return <Spin size="small" />;
  return <DocumentKie answers={query.data} />;
}

export default function CVATDocumentKie(): JSX.Element {
  return <HubQueryProvider><DocumentKieContext /></HubQueryProvider>;
}
