import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { placeholder } from '@ui/components/settings/Control';
import { control } from '@testing/controls';

describe('Control', () => {
  it('shows the default in an empty field, else its own placeholder', () => {
    expect(placeholder({ default: 3, placeholder: 'n' })).toBe('3');
    expect(placeholder({ default: null, placeholder: 'n' })).toBe('n');
    expect(placeholder({})).toBe('');
  });

  it('draws a control by the type of its setting', () => {
    const kinds: [string, string][] = [
      ['boolean', 'button[role=switch]'], ['enum', 'select'], ['integer', 'input[type=number]'], ['text', 'textarea'],
      ['json', 'textarea.json'], ['list', '.entries'], ['map', '.entries'], ['object', 'fieldset.object'],
      ['string', 'input[type=text]'], ['path', 'input.mono'],
    ];
    for (const [type, drawn] of kinds) {
      const { container, unmount } = control({ type: type as never, key: 'value' });
      expect(container.querySelector(drawn), type).not.toBeNull();
      unmount();
    }
    expect(screen.queryByRole('switch')).toBeNull();
  });
});
