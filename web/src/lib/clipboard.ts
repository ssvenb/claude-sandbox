/** Copies text; whether it did. Off localhost over plain http there is no Clipboard API: the old way, through a textarea, in the
 *  open dialog where there is one (a modal dialog makes all outside it inert: nothing there can be selected). */
export async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = Object.assign(document.createElement('textarea'), { value: text });
    ([...document.querySelectorAll('dialog[open]')].at(-1) ?? document.body).append(area);
    area.select();
    const copied = document.execCommand('copy');
    area.remove();
    return copied;
  }
}
