// Ending a session, as each of its pages does it. Closing a tab leaves a session running; only
// these end it. Stopping removes its container and keeps it listed, to read how it ended and to
// resume it. Deleting forgets it, and closes its tabs.
import { message } from '../api/client';
import { deleteSession, getOffers, stopSession } from '../api/sessions';
import type { Offer, Session } from '../api/types';
import { ask, choose, notify } from './notices';

/** Stops a session once `question` is answered yes (in the page: lib/notices). Says whether it was asked to stop. */
export async function stopAfterAsking(s: Session, question: string): Promise<boolean> {
  if (!await ask(question, { yes: 'Stop', danger: true })) return false;
  await stopSession(s.id).catch(e => notify(message(e)));
  return true;
}

/** The delete dialog's own option, beside Cancel and the offers' options (WEB-294). */
export const CLOSE = 'Close Session';

/** Deletes a session (stopping it if it still runs) once its delete dialog (WEB-294) is answered
 *  with Close Session or an offer's option, which tidies up that offer's item too (WEB-296). The
 *  offers that name no option are asked about one by one, and done only on a yes (WEB-297). The
 *  offers fetched first (WEB-234); where they cannot be, the dialog offers Close Session alone
 *  (WEB-298). Says whether it went ahead. */
export async function deleteAfterAsking(s: Session): Promise<boolean> {
  const offers = await getOffers(s.id).then(r => r.offers, () => [] as Offer[]);
  const options = offers.filter(o => o.option);
  const picked = await choose('Delete this session?', [CLOSE, ...options.map(o => o.option!)]);
  if (picked === null) return false;
  const tidy = options.filter(o => o.option === picked).slice(0, 1).map(o => o.url);
  for (const o of offers) if (!o.option && await ask(o.ask, { yes: 'Yes', no: 'No' })) tidy.push(o.url);
  const done = await deleteSession(s.id, tidy).catch(e => notify(message(e)));
  if (done?.failed?.length) notify('Not done:\n' + done.failed.join('\n'));
  return true;
}
