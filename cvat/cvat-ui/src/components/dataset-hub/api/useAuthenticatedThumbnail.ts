import { useEffect, useState } from "react";
import { fetchImageThumbnail } from "./client";

interface AuthenticatedThumbnailState {
  src: string | null;
  error: string | null;
}

export function useAuthenticatedThumbnail(
  contentSha256: string | null,
): AuthenticatedThumbnailState {
  const [state, setState] = useState<AuthenticatedThumbnailState>({
    src: null,
    error: null,
  });

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    const controller = new AbortController();
    setState({ src: null, error: null });

    if (contentSha256 === null) return () => undefined;

    fetchImageThumbnail(contentSha256, controller.signal)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setState({ src: objectUrl, error: null });
      })
      .catch((error: Error) => {
        if (!active) return;
        setState({ src: null, error: error.message });
      });

    return () => {
      active = false;
      controller.abort();
      if (objectUrl !== null) URL.revokeObjectURL(objectUrl);
    };
  }, [contentSha256]);

  return state;
}
