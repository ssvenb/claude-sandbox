import { useCallback, useRef, useState } from 'react';
import { message } from '../api/client';
import type { OpenSettings } from '../components/settings/SettingsDialog';
import type { Crumb } from '../components/settings/SheetHead';
import { notify } from '../lib/notices';

type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never;
/** What a window shows once it is read. */
export type Read = () => Promise<DistributiveOmit<OpenSettings, 'opening' | 'loading'>>;

/** The settings window: what is open in it, `open` and `close`. `open` shows it at once, headed by
 *  where it is (`path`), a spinner in its middle until what `read` gives is there; a window closed
 *  (or another opened) meanwhile is left as it is. One that cannot be read closes, saying why. */
export function useSettingsWindow() {
  const [settings, setSettings] = useState<OpenSettings | null>(null);
  const openings = useRef(0);
  const open = useCallback(async (path: Crumb[], read: Read) => {
    const opening = ++openings.current;
    setSettings({ opening, loading: path });
    try {
      const what = await read();
      if (openings.current === opening) setSettings({ ...what, opening: ++openings.current } as OpenSettings);
    } catch (e) {
      if (openings.current !== opening) return;
      setSettings(null);
      notify(message(e));
    }
  }, []);
  const close = useCallback(() => { openings.current++; setSettings(null); }, []);
  return { settings, open, close };
}
