// When the chat bridge tries a failed turn again (AGT-67 to AGT-69), and the notice that says so (AGT-70).
// A turn the API failed waits `api` ms; one a usage limit of the user's plan ended waits until `margin`
// ms after the limit resets, or `limit` ms where Claude Code reports no reset time in the future.

export const RETRYABLE = ['server_error', 'rate_limit', 'unknown'];

const LIMITS = {
  five_hour: 'five-hour', seven_day: 'weekly', seven_day_opus: 'weekly Opus', seven_day_sonnet: 'weekly Sonnet',
  seven_day_overage_included: 'weekly', overage: 'extra usage',
};

// A usage limit, not a passing rate limit: Claude Code's latest rate_limit_event of the turn rejected
// the request, or the failed message reads as one of its usage-limit errors.
export const usageLimited = ({ error, text = '', info }, prefixes = []) =>
  error === 'rate_limit' && (info?.status === 'rejected' || prefixes.some(p => text.startsWith(p)));

// When the limit lets requests through again, in ms since the epoch (resetsAt is in seconds: Claude
// Code compares resetsAt * 1000 with Date.now()). Where extra usage is used up too, the earlier reset.
export function resetOf(info) {
  const times = [info?.resetsAt, info?.overageStatus === 'rejected' ? info?.overageResetsAt : undefined]
    .filter(t => Number.isFinite(t));
  return times.length ? Math.min(...times) * 1000 : undefined;
}

const pad = n => String(n).padStart(2, '0');
const MINUTE = 60000;
// Both read off the clock: the next try's minute, rounded up, and the minutes from now's to it.
function left(at, now) {
  const minutes = Math.max(1, Math.ceil(at / MINUTE) - Math.floor(now / MINUTE));
  const [d, h, m] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24, minutes % 60];
  return [d && `${d} d`, h && `${h} h`, m && `${m} min`].filter(Boolean).join(' ');
}
function clock(at, now) {
  const [t, n] = [new Date(Math.ceil(at / MINUTE) * MINUTE), new Date(now)];
  const time = `${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())} UTC`;
  return t.toISOString().slice(0, 10) === n.toISOString().slice(0, 10) ? time : `${t.toISOString().slice(0, 10)} ${time}`;
}

// Calls fire once `wait` ms have passed. A timer cuts a delay over 2^31-1 ms (about 24.8 days) to 1 ms,
// and a usage limit can reset a month away, so it waits in steps. { cancel } stops it at any step.
const LONGEST = 2 ** 31 - 1;
export function after(wait, fire) {
  const at = Date.now() + wait;
  let timer;
  const arm = () => {
    const rest = at - Date.now();
    timer = rest > LONGEST ? setTimeout(arm, LONGEST) : setTimeout(fire, Math.max(0, rest));
  };
  arm();
  return { cancel: () => clearTimeout(timer) };
}

// The retry for a failed turn that ended at `now`: { wait, text, prompt }, wait in ms; text for the
// notice, prompt for the agent when it fires.
export function retryOf(failure, now, waits, prefixes) {
  let wait = waits.api, reason = 'The API failed';
  if (usageLimited(failure, prefixes)) {
    const reset = resetOf(failure.info);
    wait = reset !== undefined && reset > now ? reset + waits.margin - now : waits.limit;
    const name = LIMITS[failure.info?.rateLimitType];
    reason = name ? `The ${name} usage limit was reached` : 'A usage limit was reached';
  }
  return { wait, text: `${reason}; trying again in ${left(now + wait, now)}, at ${clock(now + wait, now)}.`,
           prompt: `${reason}, so your last turn ended early; carry on where you left off.` };
}
