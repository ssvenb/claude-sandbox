import { afterEach, describe, expect, it, vi } from 'vitest';
// @ts-expect-error: a plain module of the chat bridge, untyped
import { after, resetOf, retryOf, usageLimited } from '../../retry.mjs';

const waits = { api: 120_000, margin: 60_000, limit: 1_800_000 };
const now = Date.UTC(2026, 11, 10, 14, 0, 0);
const s = (ms: number) => ms / 1000;  // resetsAt is in seconds since the epoch
const prefixes = ["You've hit your", "You've reached your"];

describe('usageLimited', () => {
  it('is a rate_limit failure that Claude Code rejected, or whose text reads as a usage limit', () => {
    expect(usageLimited({ error: 'rate_limit', info: { status: 'rejected' } }, prefixes)).toBe(true);
    expect(usageLimited({ error: 'rate_limit', text: "You've hit your limit · resets 3pm" }, prefixes)).toBe(true);
    expect(usageLimited({ error: 'rate_limit', text: 'API Error: 429', info: { status: 'allowed_warning' } }, prefixes)).toBe(false);
    expect(usageLimited({ error: 'server_error', info: { status: 'rejected' } }, prefixes)).toBe(false);
  });
});

describe('resetOf', () => {
  it('reads resetsAt as seconds since the epoch', () => {
    expect(resetOf({ status: 'rejected', resetsAt: 1_800_000_000 })).toBe(1_800_000_000_000);
    expect(resetOf(undefined)).toBeUndefined();
    expect(resetOf({ status: 'rejected' })).toBeUndefined();
  });
  it('takes the earlier overage reset only where extra usage is used up too', () => {
    expect(resetOf({ resetsAt: 2000, overageStatus: 'rejected', overageResetsAt: 1000 })).toBe(1_000_000);
    expect(resetOf({ resetsAt: 2000, overageStatus: 'rejected', overageResetsAt: 3000 })).toBe(2_000_000);
    expect(resetOf({ resetsAt: 2000, overageStatus: 'allowed', overageResetsAt: 1000 })).toBe(2_000_000);
  });
});

describe('the time of the next try', () => {
  const at = (from: number, wait: number) => retryOf({ error: 'server_error' }, from, { ...waits, api: wait }, prefixes).text;
  it('says the time left in minutes, and days and hours where it is that far', () => {
    expect(at(now, 1000)).toBe('The API failed; trying again in 1 min, at 14:01 UTC.');
    expect(at(now, 2 * 86400_000 + 3600_000)).toBe('The API failed; trying again in 2 d 1 h, at 2026-12-12 15:00 UTC.');
  });
  it('rounds the time left and the time of day the same way, up to the next minute on the clock', () => {
    expect(at(now, 3 * 3600_000 + 30_000)).toBe('The API failed; trying again in 3 h 1 min, at 17:01 UTC.');
    expect(at(now + 30_000, 2 * 60_000)).toBe('The API failed; trying again in 3 min, at 14:03 UTC.');
  });
});

describe('after', () => {
  afterEach(() => vi.useRealTimers());
  it('fires once, when the wait is over, even past the longest delay a timer takes (2^31-1 ms)', () => {
    vi.useFakeTimers({ now });
    const fired = vi.fn();
    after(30 * 86400_000, fired);
    vi.advanceTimersByTime(30 * 86400_000 - 1);
    expect(fired).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(fired).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(60 * 86400_000);
    expect(fired).toHaveBeenCalledTimes(1);
  });
  it('can be cancelled at any step', () => {
    vi.useFakeTimers({ now });
    const fired = vi.fn();
    const pending = after(30 * 86400_000, fired);
    vi.advanceTimersByTime(26 * 86400_000);
    pending.cancel();
    vi.advanceTimersByTime(10 * 86400_000);
    expect(fired).not.toHaveBeenCalled();
  });
});

describe('retryOf', () => {
  it('waits 2 minutes when the API failed (AGT-67)', () => {
    for (const error of ['server_error', 'unknown', 'rate_limit'])
      expect(retryOf({ error, text: 'API Error: 529' }, now, waits, prefixes))
        .toMatchObject({ wait: 120_000, text: 'The API failed; trying again in 2 min, at 14:02 UTC.',
                         prompt: 'The API failed, so your last turn ended early; carry on where you left off.' });
  });
  it('waits until a minute after a usage limit resets (AGT-68)', () => {
    const info = { status: 'rejected', rateLimitType: 'five_hour', resetsAt: s(now + 3 * 3600_000) };
    expect(retryOf({ error: 'rate_limit', text: '', info }, now, waits, prefixes))
      .toMatchObject({ wait: 3 * 3600_000 + 60_000, text: 'The five-hour usage limit was reached; trying again in 3 h 1 min, at 17:01 UTC.',
                       prompt: 'The five-hour usage limit was reached, so your last turn ended early; carry on where you left off.' });
    const monthly = { status: 'rejected', rateLimitType: 'overage', resetsAt: s(now + 30 * 86400_000) };
    expect(retryOf({ error: 'rate_limit', info: monthly }, now, waits, prefixes).wait).toBe(30 * 86400_000 + 60_000);
    const weekly = { status: 'rejected', rateLimitType: 'seven_day', resetsAt: s(now + 86400_000) };
    expect(retryOf({ error: 'rate_limit', info: weekly }, now, waits, prefixes).text)
      .toBe('The weekly usage limit was reached; trying again in 1 d 1 min, at 2026-12-11 14:01 UTC.');
  });
  it('waits 30 minutes for a usage limit with no reset time in the future (AGT-69)', () => {
    const noReset = retryOf({ error: 'rate_limit', text: "You've hit your limit" }, now, waits, prefixes);
    expect(noReset).toMatchObject({ wait: 1_800_000, text: 'A usage limit was reached; trying again in 30 min, at 14:30 UTC.' });
    const past = { status: 'rejected', rateLimitType: 'seven_day_opus', resetsAt: s(now - 60_000) };
    expect(retryOf({ error: 'rate_limit', info: past }, now, waits, prefixes))
      .toMatchObject({ wait: 1_800_000, text: 'The weekly Opus usage limit was reached; trying again in 30 min, at 14:30 UTC.' });
    expect(retryOf({ error: 'rate_limit', info: { status: 'rejected', resetsAt: s(now) } }, now, waits, prefixes).wait).toBe(1_800_000);
  });
});
