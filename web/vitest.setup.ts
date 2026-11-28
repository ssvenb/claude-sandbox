// Each test's components go once it is over (the testing library does it itself only where vitest's globals are on).
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

afterEach(cleanup);
