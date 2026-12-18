import { useEffect, useState } from 'react';
import { askPlugin } from '@ui/api/sessions';
import type { PageProps } from '@ui/plugins';
import type { ChangedFile } from './Changes';
import { FileDiff } from './FileDiff';

/** A changed file's diff, the plugin's page `diff` (WEB-195): the file (its path, the page's
 *  argument) as the changed-files list has it now, then its diff, asked once: drawn anew only when
 *  the tab is opened again from the list (WEB-201, WEB-284). A file the list no longer has is asked
 *  for all the same (its counts unknown). */
export function DiffPage({ session, arg, setTitle }: PageProps) {
  const [file, setFile] = useState<ChangedFile | null>(null);
  useEffect(() => setTitle(arg.slice(arg.lastIndexOf('/') + 1)), [arg, setTitle]);
  useEffect(() => {
    let live = true;
    const unknown: ChangedFile = { path: arg, status: 'M', added: 0, removed: 0 };
    askPlugin<ChangedFile[]>(session.id, 'git-workspace', 'changes').then(
      files => live && setFile((Array.isArray(files) && files.find(f => f.path === arg)) || unknown),
      () => live && setFile(unknown));
    return () => { live = false; };
  }, [session.id, arg]);
  return file ? <FileDiff session={session.id} file={file} /> : <p className="none">Loading…</p>;
}
