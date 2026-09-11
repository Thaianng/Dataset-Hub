import assert from "node:assert/strict";
import { test } from "node:test";
import { InfiniteQueryObserver, QueryObserver } from "@tanstack/react-query";
import { createHubQueryClient } from "../../cvat-ui/src/components/dataset-hub/api/queryClient.ts";

test("shared queries reuse results, isolate keys, and invalidate after updates", async () => {
  const client = createHubQueryClient();
  try {
    let requests = 0;
    const options = {
      queryKey: ["dataset", "user-a", "dataset-a"],
      queryFn: async () => ({ revision: ++requests }),
    };
    const [first, second] = await Promise.all([client.fetchQuery(options), client.fetchQuery(options)]);
    assert.strictEqual(first, second);
    assert.strictEqual(await client.fetchQuery(options), first);
    assert.equal(requests, 1);
    assert.equal(client.getQueryData(["dataset", "user-b", "dataset-a"]), undefined);
    assert.equal(client.getQueryData(["dataset", "user-a", "dataset-b"]), undefined);
    await assert.rejects(client.fetchQuery({
      queryKey: ["dataset", "user-a", "dataset-b"],
      queryFn: async () => { throw new Error("Dataset B is unavailable"); },
    }), /Dataset B is unavailable/);
    assert.equal(client.getQueryData(["dataset", "user-a", "dataset-b"]), undefined);
    await client.invalidateQueries({ queryKey: options.queryKey });
    assert.deepEqual(await client.fetchQuery(options), { revision: 2 });
  } finally {
    client.clear();
  }
});

test("inactive cache obeys entry and JSON byte budgets while active data remains usable", async () => {
  const client = createHubQueryClient();
  try {
    for (let index = 0; index < 100; index += 1) {
      client.setQueryData(["dataset", index], { id: index });
    }
    await Promise.resolve();
    assert.ok(client.getQueryCache().getAll().length <= 30);
    client.clear();
    for (let index = 0; index < 10; index += 1) {
      client.setQueryData(["dataset", index], { description: "x".repeat(300_000) });
    }
    await Promise.resolve();
    const bytes = client.getQueryCache().getAll().reduce((sum, query) =>
      sum + new TextEncoder().encode(JSON.stringify(query.state.data)).byteLength, 0);
    assert.ok(bytes <= 2 * 1024 * 1024);
    const observer = new QueryObserver(client, { queryKey: ["large"], enabled: false });
    const unsubscribe = observer.subscribe(() => undefined);
    client.setQueryData(["large"], "x".repeat(3 * 1024 * 1024));
    assert.ok(client.getQueryData(["large"]));
    unsubscribe();
    await Promise.resolve();
    assert.equal(client.getQueryData(["large"]), undefined);
  } finally {
    client.clear();
  }
});

test("unused entries expire and clearing a session cancels its requests", async () => {
  const client = createHubQueryClient();
  try {
    assert.equal(client.getDefaultOptions().queries?.gcTime, 120_000);
    await client.fetchQuery({ queryKey: ["expires"], gcTime: 10, queryFn: async () => 1 });
    await new Promise((resolve) => setTimeout(resolve, 30));
    assert.equal(client.getQueryData(["expires"]), undefined);
    let aborted = false;
    const pending = client.fetchQuery({
      queryKey: ["pending"],
      gcTime: 0,
      queryFn: ({ signal }) => new Promise<string>((_resolve, reject) => {
        signal.addEventListener("abort", () => {
          aborted = true;
          reject(new Error("Session disposed"));
        });
      }),
    });
    const rejected = assert.rejects(pending);
    client.clear();
    await rejected;
    assert.equal(aborted, true);
    assert.equal(client.getQueryCache().getAll().length, 0);
  } finally {
    client.clear();
  }
});

test("viewer pagination retains three pages and refreshes the retained window", async () => {
  const client = createHubQueryClient();
  const observer = new InfiniteQueryObserver(client, {
    queryKey: ["dataset", "user-a", "dataset-a", "assets"],
    queryFn: async ({ pageParam }) => ({ cursor: pageParam, next: pageParam + 60 }),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next,
    maxPages: 3,
  });
  const unsubscribe = observer.subscribe(() => undefined);
  try {
    await observer.refetch();
    for (let index = 0; index < 8; index += 1) await observer.fetchNextPage();
    const window = observer.getCurrentResult().data;
    assert.equal(window?.pages.length, 3);
    assert.deepEqual(window?.pageParams, [360, 420, 480]);
    await observer.refetch();
    assert.deepEqual(observer.getCurrentResult().data?.pageParams, window?.pageParams);
    await client.resetQueries({ queryKey: ["dataset", "user-a", "dataset-a", "assets"] });
    assert.deepEqual(observer.getCurrentResult().data?.pageParams, [0]);
  } finally {
    unsubscribe();
    client.clear();
  }
});

test("save invalidation refreshes shared CVAT status without invalidating another task", async () => {
  const client = createHubQueryClient();
  let requests = 0;
  const options = {
    queryKey: ["cvat", 7, 117, "sync"],
    queryFn: async () => ({ state: requests++ === 0 ? "pending" : "synced" }),
  };
  const first = new QueryObserver(client, options);
  const second = new QueryObserver(client, options);
  const unsubscribeFirst = first.subscribe(() => undefined);
  const unsubscribeSecond = second.subscribe(() => undefined);
  try {
    await first.refetch();
    assert.equal(requests, 1);
    client.setQueryData(["cvat", 7, 118, "sync"], { state: "synced" });
    await client.invalidateQueries({ queryKey: ["cvat", 7, 117] });
    assert.equal(requests, 2);
    assert.equal(first.getCurrentResult().data?.state, "synced");
    assert.strictEqual(first.getCurrentResult().data, second.getCurrentResult().data);
    assert.equal(client.getQueryState(["cvat", 7, 118, "sync"])?.isInvalidated, false);
  } finally {
    unsubscribeFirst();
    unsubscribeSecond();
    client.clear();
  }
});

test("live labels expire on close while saved revisions remain isolated by revision and session", async () => {
  const client = createHubQueryClient();
  const nextSession = createHubQueryClient();
  const liveKey = ["dataset", "user-a", "dataset-a", "image-workspace", "image-a", null];
  const live = new QueryObserver(client, {
    queryKey: liveKey, gcTime: 0, staleTime: 0, queryFn: async () => ({ labels: ["current"] }),
  });
  const unsubscribe = live.subscribe(() => undefined);
  try {
    await live.refetch();
    const revisionKey = ["dataset", "user-a", "dataset-a", "image-revision", "image-a", "revision-a"];
    await client.fetchQuery({ queryKey: revisionKey, queryFn: async () => ["saved"] });
    assert.equal(client.getQueryData([...revisionKey.slice(0, -1), "revision-b"]), undefined);
    assert.equal(nextSession.getQueryData(revisionKey), undefined);
    unsubscribe();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(client.getQueryData(liveKey), undefined);
    assert.deepEqual(client.getQueryData(revisionKey), ["saved"]);
  } finally {
    unsubscribe();
    client.clear();
    nextSession.clear();
  }
});
