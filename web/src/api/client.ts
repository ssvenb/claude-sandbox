// Talking to drivers/web/api: JSON in, JSON out, its `error` thrown.

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body as T;
}

/** What a route answers a JSON line at a time, each handed to `each` as it comes. */
export async function lines<T>(path: string, init: RequestInit, each: (line: T) => void): Promise<void> {
  const response = await fetch(path, init);
  if (!response.ok) throw new Error((await response.json()).error);
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  for (let text = ''; ;) {
    const { value, done } = await reader.read();
    const parts = (text + (value ?? '')).split('\n');
    text = done ? '' : parts.pop()!;
    for (const part of parts) if (part) each(JSON.parse(part) as T);
    if (done) return;
  }
}

const send = (method: string) => <T = unknown>(path: string, body?: unknown): Promise<T> =>
  api<T>(path, body === undefined ? { method } : { method, body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

export const post = send('POST');
export const put = send('PUT');
export const del = send('DELETE');

/** The message of whatever was thrown. */
export const message = (e: unknown): string => (e instanceof Error ? e.message : String(e));
