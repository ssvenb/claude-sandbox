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
export function left(ms) {
  const minutes = Math.max(1, Math.ceil(ms / 60000));
  const [d, h, m] = [Math.floor(minutes / 1440), Math.floor(minutes / 60) % 24, minutes % 60];
  return [d && `${d} d`, h && `${h} h`, m && `${m} min`].filter(Boolean).join(' ');
}
export function clock(at, now) {
  const [t, n] = [new Date(at), new Date(now)];
  const time = `${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())} UTC`;
  return t.toISOString().slice(0, 10) === n.toISOString().slice(0, 10) ? time : `${t.toISOString().slice(0, 10)} ${time}`;
}

// The retry for a failed turn that ended at `now`: { wait, text }, wait in ms.
export function retryOf(failure, now, waits, prefixes) {
  let wait = waits.api, reason = 'The API failed';
  if (usageLimited(failure, prefixes)) {
    const reset = resetOf(failure.info);
    wait = reset !== undefined && reset > now ? reset + waits.margin - now : waits.limit;
    const name = LIMITS[failure.info?.rateLimitType];
    reason = name ? `The ${name} usage limit was reached` : 'A usage limit was reached';
  }
  return { wait, text: `${reason}; trying again in ${left(wait)}, at ${clock(now + wait, now)}.` };
}
