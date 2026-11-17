import { intlLocale } from "i18n/language";
import { formatMessage, translate } from "i18n";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useDispatch, useSelector } from "react-redux";
import {
  Alert, Button, Popover, Spin,
} from "antd";
import { HistoryOutlined, DownOutlined, LoadingOutlined } from "@ant-design/icons";
import { Job, ShapeType, Source } from "cvat-core-wrapper";
import { getCVATStore } from "cvat-store";
import type { CombinedState } from "reducers";
import { AnnotationActionTypes, fetchAnnotationsAsync } from "actions/annotation-actions";
import { imageHistoryOptions } from "../api/imageQueries";
import { getCVATHistoryImage, getCVATHistoryShapes } from "../api/client";

type Collection = Awaited<ReturnType<Job["annotations"]["export"]>>;

function frameCollection(data: Collection, frame: number): Collection {
  return {
    shapes: data.shapes.filter((shape) => shape.frame === frame),
    tags: data.tags.filter((tag) => tag.frame === frame),
    tracks: [],
    intervals: [],
  };
}

export default function CVATImageHistory({ taskId, filename, saving }: {
  taskId: number; filename: string; saving: boolean;
}): JSX.Element {
  const dispatch = useDispatch();
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const preview = useSelector((state: CombinedState) => state.annotation.historyPreview);
  const [open, setOpen] = useState(false);
  const [actionError, setError] = useState<string | null>(null);
  const client = useQueryClient();
  const userId = useSelector((state: CombinedState) => state.auth.user?.id);
  const scope = ["cvat", userId, taskId];
  const imageQuery = useQuery({
    queryKey: [...scope, "history-image", filename],
    queryFn: ({ signal }) => getCVATHistoryImage(taskId, filename, signal),
    enabled: open && !saving,
  });
  const item = imageQuery.data;
  const historyQuery = useInfiniteQuery({
    ...imageHistoryOptions(scope, item?.dataset_id ?? "", item?.content_sha256 ?? ""),
    enabled: open && !!item && !saving,
  });
  const history = historyQuery.data?.pages.flatMap((page) => page.history) ?? [];
  const cursor = historyQuery.hasNextPage;
  const listing = imageQuery.isFetching || historyQuery.isFetching;
  const error = actionError ?? imageQuery.error?.message ?? historyQuery.error?.message;

  async function restoreCurrent(): Promise<void> {
    const state = getCVATStore().getState() as CombinedState;
    const job = state.annotation.job.instance;
    if (!job || saving || preview?.loading) return;
    setError(null);
    dispatch({
      type: AnnotationActionTypes.SET_HISTORY_PREVIEW,
      payload: { preview: { loading: true, revision: "" } },
    });
    try {
      await job.annotations.clear({ reload: true });
      if (!mounted.current) return;
      dispatch(fetchAnnotationsAsync());
      dispatch({ type: AnnotationActionTypes.SET_HISTORY_PREVIEW, payload: { preview: null } });
      setOpen(false);
    } catch (reason) {
      if (!mounted.current) return;
      dispatch({ type: AnnotationActionTypes.SET_HISTORY_PREVIEW, payload: { preview } });
      setError(formatMessage("Không tải được bản đã lưu từ CVAT: {0}", [String(String(reason))]));
    }
  }

  async function selectRevision(revision: string): Promise<void> {
    const state = getCVATStore().getState() as CombinedState;
    const job = state.annotation.job.instance;
    const frame = state.annotation.player.frame.number;
    if (!job || saving || preview?.loading) return;
    setError(null);
    if (!preview && job.annotations.hasUnsavedChanges()) {
      setError(translate("Hãy Save các chỉnh sửa hiện tại trước khi chọn lịch sử.")); return;
    }
    if (!state.annotation.canvas.instance?.isAbleToChangeFrame()) {
      setError(translate("Hoàn tất thao tác vẽ đang thực hiện trước khi chọn lịch sử.")); return;
    }
    const previousPreview = preview;
    dispatch({ type: AnnotationActionTypes.SET_HISTORY_PREVIEW, payload: { preview: { loading: true, revision } } });
    let original: Collection | null = null;
    let replaced = false;
    try {
      original = await job.annotations.export();
      if (original.tracks.length ||
         original.intervals.length) throw new Error(translate("Lịch sử ảnh chưa hỗ trợ job có track hoặc dữ liệu âm thanh."));
      const result = await client.fetchQuery({
        queryKey: [...scope, "history-shapes", filename, revision],
        queryFn: ({ signal }) => getCVATHistoryShapes(taskId, filename, revision, signal),
      });
      if (result.frame !== frame) throw new Error(translate("Ảnh hiện tại không khớp lần lưu đã chọn. Mở lại lịch sử."));
      const replacement: Collection = {
        tags: result.tags.map((tag) => ({ ...tag, source: Source.MANUAL })),
        tracks: [],
        intervals: [],
        shapes: result.shapes.map((shape) => {
          const type = Object.values(ShapeType).find((value) => value === shape.type);
          if (!type || shape.frame !== frame ||
             !shape.points.every(Number.isFinite)) throw new Error(translate("Hình học của lần lưu không hợp lệ."));
          return {
            ...shape,
            points: [...shape.points],
            attributes: shape.attributes.map((attribute) => ({ ...attribute }
            )),
            type,
            source: Source.MANUAL,
            elements: [],
          };
        }),
      };
      const current = getCVATStore().getState() as CombinedState;
      if (current.annotation.job.instance !== job ||
         current.annotation.player.frame.number !== frame) throw new Error(translate("Job hoặc ảnh đã thay đổi trong khi tải lịch sử."));
      if (JSON.stringify(await job.annotations.export()) !== JSON.stringify(original)) throw new Error(translate("Nhãn đã thay đổi trong khi tải. Chọn lại lần lưu."));
      replaced = true;
      await job.annotations.commit(replacement, frameCollection(original, frame), frame);
      if (!mounted.current) return;
      dispatch(fetchAnnotationsAsync());
      dispatch({ type: AnnotationActionTypes.SET_HISTORY_PREVIEW, payload: { preview: { loading: false, revision } } });
      setOpen(false);
    } catch (reason) {
      // Disposing a job cancels its cached requests; do not update the next job's UI.
      if (!mounted.current) return;
      if (replaced && original) {
        await job.annotations.clear({
          reload: false, from: frame, to: frame, delTrackKeyframesOnly: false,
        });
        await job.annotations.import(frameCollection(original, frame));
        dispatch(fetchAnnotationsAsync());
      }
      dispatch({ type: AnnotationActionTypes.SET_HISTORY_PREVIEW, payload: { preview: previousPreview } });
      setError(String(reason));
    }
  }

  const content = <div style={{ width: 340 }} data-testid="cvat-history-dropdown">
    <strong>{translate("Lịch sử của ảnh")}</strong>
    <p style={{ color: "#6b7280", fontSize: 12 }}>{translate("Chọn lần lưu để nạp nhãn lên ảnh. Save để dùng làm bản hiện tại.")}</p>
    {error && <Alert type="error" showIcon message={error} />}
    <Button block type={!preview?.revision ? "primary" : "default"} disabled={!preview?.revision ||
       preview.loading || saving}
    data-testid="cvat-history-current" onClick={() => { void restoreCurrent(); }}>{translate("Bản hiện tại")}</Button>
    <div style={{ maxHeight: 300, overflowY: "auto", marginTop: 8 }}>
      {history.map((entry) => <Button key={entry.annotation_set_id} block type="text" disabled={saving ||
         preview?.loading}
      data-testid={`cvat-history-revision-${entry.annotation_set_id}`} onClick={() => {
        void selectRevision(entry.annotation_set_id);
      }}
      style={{
        height: "auto",
        padding: "8px 10px",
        textAlign: "left",
        background:
             preview?.revision === entry.annotation_set_id ? "#fff1f4" : undefined,
      }}>
        <div>{new Date(entry.created_at).toLocaleString(intlLocale)}</div>
        <small style={{ color: "#6b7280" }}>{entry.created_by} · {entry.task}</small>
      </Button>)}
    </div>
    {listing && <Spin size="small" />}
    {!listing && !history.length && !error && <p>{item ? translate("Ảnh chưa có lần lưu nhãn.") :
      translate("Task chưa liên kết với Dataset Hub.")}</p>}
    {historyQuery.data?.pageParams[0] && <Button type="link" data-testid="cvat-history-first" disabled={listing}
      onClick={() => {
        void client.resetQueries({ queryKey: [...scope, "image-history", item?.content_sha256] });
      }}>{translate("Về lần lưu mới nhất")}</Button>}
    {cursor && <Button type="link" disabled={listing} onClick={() => { void historyQuery.fetchNextPage(); }}
    >{translate("Lần lưu cũ hơn")}</Button>}
    {preview && <p style={{ fontSize: 12 }}>{translate("Save để lưu job và tiếp tục chuyển ảnh. Auto-save đang tạm dừng.")}</p>}
  </div>;
  return <>
    <Popover trigger="click" placement="bottomLeft" open={open} content={content} onOpenChange={(value) => {
      setOpen(value);
    }}>
      <button type="button" data-testid="cvat-image-history-open" disabled={!filename || saving || preview?.loading}
        aria-expanded={open} style={{
          display: "inline-flex",
          alignItems: "center",
          alignSelf: "center",
          gap: 6,
          height: 24,
          padding: "0 6px",
          border: 0,
          background: "transparent",
          cursor: "pointer",
          whiteSpace: "nowrap",
          fontSize: 12,
          color: "var(--color-muted-foreground)",
        }}>
        {preview?.loading ? <LoadingOutlined spin /> : <HistoryOutlined />} {preview ? (preview.revision ?
          translate("Bản lịch sử · chưa Save") : translate("Bản hiện tại · chưa Save")) : translate("Lịch sử nhãn")} <DownOutlined />
      </button>
    </Popover>
    {preview?.loading && <div role="status" aria-live="polite" data-testid="cvat-history-loading"
      style={{
        position: "fixed",
        inset: "110px 0 0",
        zIndex: 1000,
        background: "rgba(255,255,255,.75)",
        display: "grid",
        placeContent: "center",
      }}>
      <Spin tip={translate("Đang tải nhãn của lần lưu…")}><div style={{ width: 220, height: 70 }} /></Spin>
    </div>}
  </>;
}
