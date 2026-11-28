import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AuthFilesContext, fileName, useAuthFiles } from '@ui/components/settings/AuthFiles';

describe('AuthFiles', () => {
  it('takes a name of letters, digits, _, - and . that does not start with - or .', () => {
    expect(['work', 'my_key.2', '_x', 'a-b'].map(fileName)).toEqual([true, true, true, true]);
    expect(['', '.hidden', '-x', 'a/b', 'a b'].map(fileName)).toEqual([false, false, false, false, false]);
  });

  it('gives the files of the authentications it is inside, and is used nowhere else', () => {
    const files = { get: () => null, put: () => {} };
    const { result } = renderHook(() => useAuthFiles(), { wrapper: ({ children }) => <AuthFilesContext value={files}>{children}</AuthFilesContext> });
    expect(result.current).toBe(files);
    expect(() => renderHook(() => useAuthFiles())).toThrow('not inside your authentications');
  });
});
