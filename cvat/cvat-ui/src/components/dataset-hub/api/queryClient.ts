import { QueryClient } from "@tanstack/react-query";

/** Cache only small JSON responses in browser RAM; never persist dataset files. */
export function createHubQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 120_000,
        // The HTTP client already retries transient GET failures with warnings.
        retry: false,
        refetchOnWindowFocus: true,
      },
    },
  });
  const cache = client.getQueryCache();
  let evictionScheduled = false;
  cache.subscribe((event) => {
    if (event.type !== "observerRemoved" && event.type !== "updated") return;
    if (evictionScheduled) return;
    evictionScheduled = true;
    // Evict after Query finishes scheduling its own timers, so removal clears them.
    queueMicrotask(() => {
      evictionScheduled = false;
      const inactive = cache.getAll()
        .filter((query) => query.getObserversCount() === 0)
        .sort((left, right) => right.state.dataUpdatedAt - left.state.dataUpdatedAt);
      let retainedBytes = 0;
      inactive.forEach((query, index) => {
        const bytes = new TextEncoder().encode(JSON.stringify(query.state.data) ?? "").byteLength;
        // This bounds retained JSON payload, not the browser's total heap.
        if (index >= 30 || retainedBytes + bytes > 2 * 1024 * 1024) {
          cache.remove(query);
        } else {
          retainedBytes += bytes;
        }
      });
    });
  });
  return client;
}
