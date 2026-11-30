import { useCallback, useEffect, useRef } from 'react';
import { useLatest } from './useLatest';

export interface StreamHandlers {
  /** A message of the stream, as its text. */
  onMessage: (data: string) => void;
  /** The stream broke; `closed` says the browser gave up on it instead of reconnecting. */
  onError?: (closed: boolean) => void;
}

/** A server-sent event stream (EventSource) for as long as the component is there. Returns how
 *  to close it sooner: once nothing more will come. */
export function useEventStream(url: string, handlers: StreamHandlers): () => void {
  const latest = useLatest(handlers);
  const source = useRef<EventSource | null>(null);
  useEffect(() => {
    const es = (source.current = new EventSource(url));
    es.onmessage = e => latest.current.onMessage(e.data);
    es.onerror = () => latest.current.onError?.(es.readyState === EventSource.CLOSED);
    return () => es.close();
  }, [url, latest]);
  return useCallback(() => source.current?.close(), []);
}
