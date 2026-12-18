import { KEYBOARD_SHORTCUTS, resolveKeyboardShortcut } from './keyboard-shortcuts';

const viewport = { activeArea: 'workspace', workspaceView: 'mesh' } as const;
const maskEditor = { activeArea: 'workspace', workspaceView: 'mask' } as const;

function keyEvent(init: KeyboardEventInit): KeyboardEvent {
  return new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
}

describe('initial keyboard shortcuts', () => {
  it('keeps the displayed list and the mapping in one definition', () => {
    expect(KEYBOARD_SHORTCUTS.map(({ displayedKey }) => displayedKey)).toEqual([
      '?',
      'Ctrl+Z / ⌘Z',
      'Ctrl+Shift+Z / ⌘+Shift+Z',
      'Ctrl+Z / ⌘Z',
      'Ctrl+Shift+Z / ⌘+Shift+Z',
      '1',
      '2',
      '3',
      '4',
      '5',
      '6',
      'F',
      'H',
      'P',
    ]);
    expect(KEYBOARD_SHORTCUTS.find(({ action }) => action === 'toggle-shortcuts')?.scope).toBe(
      'application',
    );
    expect(KEYBOARD_SHORTCUTS.find(({ action }) => action === 'view-front')?.scope).toBe(
      'viewport',
    );
  });

  it('uses the top-row digits for all six views, only in the active 3D viewport', () => {
    const expected = [
      'view-front',
      'view-back',
      'view-left',
      'view-right',
      'view-top',
      'view-bottom',
    ];
    expected.forEach((action, index) => {
      const number = String(index + 1);
      expect(
        resolveKeyboardShortcut(keyEvent({ key: number, code: `Digit${number}` }), viewport),
      ).toBe(action);
    });

    expect(resolveKeyboardShortcut(keyEvent({ key: '1', code: 'Numpad1' }), viewport)).toBeNull();
    expect(
      resolveKeyboardShortcut(keyEvent({ key: '1', code: 'Digit1', ctrlKey: true }), viewport),
    ).toBeNull();
    expect(
      resolveKeyboardShortcut(keyEvent({ key: '1', code: 'Digit1' }), {
        activeArea: 'details',
        workspaceView: 'mesh',
      }),
    ).toBeNull();
    expect(resolveKeyboardShortcut(keyEvent({ key: '1', code: 'Digit1' }), maskEditor)).toBeNull();
  });

  it('assigns fit, home, and projection toggle to unmodified viewport keys', () => {
    expect(resolveKeyboardShortcut(keyEvent({ key: 'f' }), viewport)).toBe('view-fit');
    expect(resolveKeyboardShortcut(keyEvent({ key: 'h' }), viewport)).toBe('view-home');
    expect(resolveKeyboardShortcut(keyEvent({ key: 'p' }), viewport)).toBe('toggle-projection');
    expect(resolveKeyboardShortcut(keyEvent({ key: 'f', ctrlKey: true }), viewport)).toBeNull();
  });

  it('routes undo and redo to mask editing only when that view is active', () => {
    expect(resolveKeyboardShortcut(keyEvent({ key: 'z', ctrlKey: true }), maskEditor)).toBe(
      'mask-undo',
    );
    expect(
      resolveKeyboardShortcut(keyEvent({ key: 'z', metaKey: true, shiftKey: true }), maskEditor),
    ).toBe('mask-redo');
    expect(
      resolveKeyboardShortcut(keyEvent({ key: 'z', ctrlKey: true }), {
        activeArea: 'details',
        workspaceView: 'mesh',
      }),
    ).toBeNull();
  });

  it('routes the same undo and redo keys to mesh history when the viewport is active', () => {
    expect(resolveKeyboardShortcut(keyEvent({ key: 'z', ctrlKey: true }), viewport)).toBe(
      'mesh-undo',
    );
    expect(
      resolveKeyboardShortcut(keyEvent({ key: 'z', metaKey: true, shiftKey: true }), viewport),
    ).toBe('mesh-redo');
    expect(
      resolveKeyboardShortcut(keyEvent({ key: 'z', ctrlKey: true }), {
        activeArea: 'application',
        workspaceView: 'mesh',
      }),
    ).toBeNull();
  });

  it('shows the app-wide list without taking input or reserved browser shortcuts', () => {
    expect(
      resolveKeyboardShortcut(keyEvent({ key: '?', shiftKey: true }), {
        activeArea: 'jobs',
        workspaceView: 'mesh',
      }),
    ).toBe('toggle-shortcuts');

    const input = document.createElement('input');
    const inputEvent = keyEvent({ key: '?', shiftKey: true });
    Object.defineProperty(inputEvent, 'target', { value: input });
    expect(resolveKeyboardShortcut(inputEvent, viewport)).toBeNull();

    const reservedKeys = [
      { key: '1', code: 'Digit1', ctrlKey: true },
      { key: '9', code: 'Digit9', ctrlKey: true },
      { key: 'f', ctrlKey: true },
      { key: 'h', ctrlKey: true },
      { key: 'p', ctrlKey: true },
      { key: 'ArrowLeft', altKey: true },
      { key: 'F1' },
      { key: 'F5' },
    ];
    for (const reservedKey of reservedKeys) {
      expect(resolveKeyboardShortcut(keyEvent(reservedKey), viewport)).toBeNull();
    }
    expect(
      resolveKeyboardShortcut(keyEvent({ key: 'z', ctrlKey: true, isComposing: true }), maskEditor),
    ).toBeNull();
  });
});
