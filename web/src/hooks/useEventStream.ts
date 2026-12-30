import { useCallback, useEffect, useRef } from 'react';
import { useLatest } from './useLatest';

/** The code the server closes the WebSocket with where what it was to tell of is not there (WEB-349). */
const NOT_THERE = 4404;
/** How long after a loss or a failed try the next one is opened: well within WEB-351's 5 s, since a browser itself holds
 *  each one back for some seconds more once many have failed. */
const AGAIN = 1000;  // ms

export interface StreamHandlers {
  /** A message of the stream, as its text. After a loss the new WebSocket's come, from its first on. */
  onMessage: (data: string) => void;
  /** What the stream is of is not there: no further WebSocket is opened. */
  onNotThere?: () => void;
}

/** The messages of a WebSocket at `path` on the page's own server for as long as the component is
 *  there, one lost or refused opened anew. Returns how to close it sooner: once nothing more will come. */
export function useEventStream(path: string, handlers: StreamHandlers): () => void {
  const latest = useLatest(handlers);
  const close = useRef(() => {});
  useEffect(() => {
    let socket: WebSocket, timer: ReturnType<typeof setTimeout> | undefined;
    const open = () => {
      socket = new WebSocket(location.origin.replace(/^http/, 'ws') + path);
      socket.onmessage = e => latest.current.onMessage(e.data);
      socket.onclose = e => {
        if (e.code === NOT_THERE) latest.current.onNotThere?.();
        else timer = setTimeout(open, AGAIN);
      };
    };
    open();
    const stop = close.current = () => {
      clearTimeout(timer);
      socket.onmessage = socket.onclose = null;
      socket.close();
    };
    return stop;
  }, [path, latest]);
  return useCallback(() => close.current(), []);
}
