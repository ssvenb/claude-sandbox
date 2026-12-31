import { useEffect, useState } from 'react';
import { message } from '../../api/client';
import { getServer } from '../../api/sessions';
import type { ServerInfo } from '../../api/types';
import { CodeBlock } from '../chat/CodeBlock';
import { Loading } from '../common/Spinner';
import { Card } from './Card';
import { actionRow } from './SettingsCards';

/** The General sheet's section Server (WEB-335): the commit the web UI runs, and the commands that
 *  update it, to be run in a terminal: the page itself updates and restarts nothing. */
export function ServerCard({ query }: { query: string }) {
  const [server, setServer] = useState<ServerInfo>();
  const [error, setError] = useState('');
  useEffect(() => { getServer().then(setServer, e => setError(message(e))); }, []);
  const waiting = error ? <p className="error" role="alert">{error}</p> : <Loading text="Loading" />;
  return (
    <Card query={query} card={{ key: 'server', title: 'Server', description: 'The web UI itself, on this machine.', fields: [
      actionRow('server.version', 'Version', <>
        <div className="label"><span>Version</span></div>
        <div className="control">{server ? <code>{server.commit}</code> : waiting}</div>
      </>),
      actionRow('server.update', 'Update', <>
        <div className="label"><span>Update</span></div>
        <div className="update">
          {server && <CodeBlock text={server.update.join('\n')} lang="" />}
          <p>Run these in a terminal on this machine, <code>git pull</code> in the sandbox's clone. <code>./install.sh</code> has
            the flags it was last run with: one you leave out no longer holds.</p>
        </div>
      </>),
    ] }} />
  );
}
