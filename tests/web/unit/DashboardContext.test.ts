import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useDashboardActions } from '@ui/components/dashboard/DashboardContext';

describe('DashboardContext', () => {
  it('is used only inside the dashboard', () => {
    expect(() => renderHook(() => useDashboardActions())).toThrow('not inside the dashboard');
  });
});
