import { translate } from "i18n";
import { useQuery } from "@tanstack/react-query";
import { Alert } from "antd";
import { getTrainingRunMetrics } from "../api/client";
import ModelPublication from "./ModelPublication";

export default function TrainingModelUpload({ name }: { name: string }): JSX.Element {
  const metrics = useQuery({
    queryKey: ["training", "run", name],
    queryFn: () => getTrainingRunMetrics(name),
    retry: false,
    refetchOnWindowFocus: false,
  });
  return <section className="training-model-upload" data-testid={`training-model-upload-${name}`}>
    {metrics.isPending && <p role="status">{translate("Đang đọc checkpoint…")}</p>}
    {metrics.error && <Alert type="error" message={metrics.error.message} />}
    {metrics.data && <ModelPublication metrics={metrics.data} />}
  </section>;
}
