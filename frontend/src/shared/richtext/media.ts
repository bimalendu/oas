import { useEffect, useState } from "react";

import { apiResponse, CONTENT_API } from "../api";

// Staff see uploaded images through the authenticated media API, so <img src> can't point
// at it directly: fetch once, keep a blob: URL for the page's lifetime.
const cache = new Map<string, Promise<string>>();

function load(mediaId: string): Promise<string> {
  let url = cache.get(mediaId);
  if (!url) {
    url = apiResponse(`${CONTENT_API}/media/${mediaId}`)
      .then((r) => r.blob())
      .then((blob) => URL.createObjectURL(blob));
    url.catch(() => cache.delete(mediaId));
    cache.set(mediaId, url);
  }
  return url;
}

/** Resolves every image in a set of documents; returns a resolver for RichText. */
export function useMediaUrls(mediaIds: readonly string[]): (mediaId: string) => string | undefined {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const key = [...new Set(mediaIds)].sort().join(",");
  useEffect(() => {
    let alive = true;
    for (const id of key ? key.split(",") : []) {
      load(id).then(
        (url) => {
          if (alive) setUrls((prev) => (prev[id] === url ? prev : { ...prev, [id]: url }));
        },
        () => undefined, // a missing image renders as a placeholder
      );
    }
    return () => {
      alive = false;
    };
  }, [key]);
  return (id) => urls[id];
}

export function useMediaUrl(mediaId: string): string | undefined {
  return useMediaUrls([mediaId])(mediaId);
}
