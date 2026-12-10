import { describe, expect, it } from 'vitest';
// @ts-expect-error: a plain module of the chat bridge, untyped
import { clock, left, resetOf, retryOf, usageLimited } from '../../retry.mjs';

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

describe('left and clock', () => {
  it('say the time left in whole minutes, rounded up', () => {
    expect(left(1000)).toBe('1 min');
    expect(left(120_000)).toBe('2 min');
    expect(left(3 * 3600_000 + 61_000)).toBe('3 h 2 min');
    expect(left(2 * 86400_000 + 3600_000)).toBe('2 d 1 h');
  });
  it('say the time of day in UTC, with the date when it is not today', () => {
    expect(clock(now + 125 * 60_000, now)).toBe('16:05 UTC');
    expect(clock(now + 86400_000, now)).toBe('2026-12-11 14:00 UTC');
  });
});

describe('retryOf', () => {
  it('waits 2 minutes when the API failed (AGT-67)', () => {
    for (const error of ['server_error', 'unknown', 'rate_limit'])
      expect(retryOf({ error, text: 'API Error: 529' }, now, waits, prefixes))
        .toEqual({ wait: 120_000, text: 'The API failed; trying again in 2 min, at 14:02 UTC.' });
  });
  it('waits until a minute after a usage limit resets (AGT-68)', () => {
    const info = { status: 'rejected', rateLimitType: 'five_hour', resetsAt: s(now + 3 * 3600_000) };
    expect(retryOf({ error: 'rate_limit', text: '', info }, now, waits, prefixes))
      .toEqual({ wait: 3 * 3600_000 + 60_000, text: 'The five-hour usage limit was reached; trying again in 3 h 1 min, at 17:01 UTC.' });
    const weekly = { status: 'rejected', rateLimitType: 'seven_day', resetsAt: s(now + 86400_000) };
    expect(retryOf({ error: 'rate_limit', info: weekly }, now, waits, prefixes).text)
      .toBe('The weekly usage limit was reached; trying again in 1 d 1 min, at 2026-12-11 14:01 UTC.');
  });
  it('waits 30 minutes for a usage limit with no reset time in the future (AGT-69)', () => {
    const noReset = retryOf({ error: 'rate_limit', text: "You've hit your limit" }, now, waits, prefixes);
    expect(noReset).toEqual({ wait: 1_800_000, text: 'A usage limit was reached; trying again in 30 min, at 14:30 UTC.' });
    const past = { status: 'rejected', rateLimitType: 'seven_day_opus', resetsAt: s(now - 60_000) };
    expect(retryOf({ error: 'rate_limit', info: past }, now, waits, prefixes))
      .toEqual({ wait: 1_800_000, text: 'The weekly Opus usage limit was reached; trying again in 30 min, at 14:30 UTC.' });
    expect(retryOf({ error: 'rate_limit', info: { status: 'rejected', resetsAt: s(now) } }, now, waits, prefixes).wait).toBe(1_800_000);
  });
});
