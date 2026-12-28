import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Boot } from '@ui/components/chat/Boot';

const boot = { text: 'pulling\nstarting\n', last: 'starting' };
const summary = (el: Element) => [...el.querySelector('summary')!.children].map(c => c.textContent);

describe('Boot', () => {
  it('says the sandbox is starting, and the step it is on', () => {
    const { container } = render(<Boot boot={boot} ready={false} failed={false} />);
    expect(container.firstElementChild!.className).toBe('boot starting');
    expect(summary(container).slice(1)).toEqual(['Starting the sandbox', 'starting']);
    expect(container.querySelector('pre')!.textContent).toBe(boot.text);
  });

  it('says the agent is starting once it said hello, and that the sandbox is ready', () => {
    const { container, rerender } = render(<Boot boot={boot} ready={false} failed={false} agent="an-agent" />);
    expect(summary(container)[1]).toBe('Starting the agent');
    rerender(<Boot boot={boot} ready failed={false} agent="an-agent" />);
    expect(summary(container)).toEqual(['✓', 'Sandbox ready', '']);
  });

  it('opens on its output when the sandbox failed', () => {
    const { container } = render(<Boot boot={boot} ready={false} failed />);
    expect((container.firstElementChild as HTMLDetailsElement).open).toBe(true);
    expect(summary(container).slice(0, 2)).toEqual(['✕', 'Sandbox failed']);
  });
});
