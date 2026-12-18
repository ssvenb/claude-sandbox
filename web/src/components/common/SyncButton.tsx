import { message } from '../../api/client';
import type { UnitRestartFailed } from '../../api/types';
import { getState, syncServer } from '../../api/sessions';
import { ask } from '../../lib/notices';
import { BusyButton } from './BusyButton';
import { Info } from '../settings/Field';
import { Icon } from './Icon';

const TITLE = "Update: pull main, run install.sh, restart the drivers' units and the server";

/** What a partial update says: each driver's unit that did not restart, and why. */
const notApplied = (failed: UnitRestartFailed[]) =>
  'The update was not applied in full: these units did not restart and still run the old code.\n'
  + failed.map(f => `\n${f.unit}: ${f.message}`).join('');

async function sync() {
  if (!await ask(TITLE + '?\nSessions keep running: the restarted server takes them back.', { yes: 'Update' })) return;
  // What the update did is told in the browser's own popups: the page reloads (or not) after them,
  // the one exception to lib/notices (CLAUDE.md).
  try {
    const { restarting, failed } = await syncServer();
    if (!restarting) return alert((failed.length ? notApplied(failed) + '\n\n' : 'Updated. ')
      + 'This server does not run in a unit a driver declares, or cannot tell which: restart it yourself.');
    // WEB-238: a driver's unit that did not restart still runs the old code; the server restarts all the same (WEB-239).
    if (failed.length) alert(notApplied(failed));
    // Back once the restarted server answers.
    for (let i = 0; i < 60; i++) {
      await new Promise(r => setTimeout(r, 2000));
      if (await getState().then(() => true, () => false)) return location.reload();
    }
    alert('The server has not come back: see journalctl --user -u claude-sandbox-web.service');
  } catch (e) {
    alert(message(e));
  }
}

/** Brings this checkout up to date with main and restarts the web UI with it: a row of the General
 *  settings' Server section. */
export function SyncRow() {
  return (
    <>
      <div className="label">
        <span>Update and restart</span>
        <Info about="Update and restart" text="Pulls main, runs install.sh and restarts the drivers' running units and the server. Sessions keep running: the restarted server takes them back." />
      </div>
      <div className="control">
        <BusyButton className="act sync" title={TITLE} aria-label="Update and restart" onClick={sync}>
          <Icon name="sync" /><span>Update</span>
        </BusyButton>
      </div>
    </>
  );
}
