import { useEffect, useState, type ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { createHubQueryClient } from "./queryClient";

function QuerySession({ children }: { children: ReactNode }): JSX.Element {
  const [client] = useState(createHubQueryClient);
  useEffect(() => () => client.clear(), [client]);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/** Leaving Hub (including logout) disposes the cache; credential changes remount it. */
export default function HubQueryProvider({ children }: { children: ReactNode }): JSX.Element {
  const [session, setSession] = useState(0);
  useEffect(() => {
    const reset = (): void => setSession((value) => value + 1);
    const onStorage = (event: StorageEvent): void => {
      if (event.key === null || event.key === "dataset-hub-api-key") reset();
    };
    window.addEventListener("dataset-hub-credentials-changed", reset);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("dataset-hub-credentials-changed", reset);
      window.removeEventListener("storage", onStorage);
    };
  }, []);
  return <QuerySession key={session}>{children}</QuerySession>;
}
