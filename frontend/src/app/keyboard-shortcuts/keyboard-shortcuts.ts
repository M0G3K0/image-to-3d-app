export type KeyboardShortcutAction =
  | 'toggle-shortcuts'
  | 'mask-undo'
  | 'mask-redo'
  | 'mesh-undo'
  | 'mesh-redo'
  | 'view-front'
  | 'view-back'
  | 'view-left'
  | 'view-right'
  | 'view-top'
  | 'view-bottom'
  | 'view-fit'
  | 'view-home'
  | 'toggle-projection';

export type KeyboardShortcutScope = 'application' | 'mask-editor' | 'viewport';

type ShortcutModifier = 'none' | 'control-or-meta' | 'control-or-meta-shift';

export interface KeyboardShortcutDefinition {
  readonly action: KeyboardShortcutAction;
  readonly key: string;
  readonly code?: string;
  readonly modifiers: ShortcutModifier;
  readonly scope: KeyboardShortcutScope;
  readonly label: string;
  readonly displayedKey: string;
  readonly condition: string;
}

/** The single source for shortcut matching and the read-only shortcut list. */
export const KEYBOARD_SHORTCUTS: readonly KeyboardShortcutDefinition[] = [
  {
    action: 'toggle-shortcuts',
    key: '?',
    modifiers: 'none',
    scope: 'application',
    label: 'キー操作一覧を表示・非表示',
    displayedKey: '?',
    condition: '文字入力中を除き、アプリ全体で使えます。',
  },
  {
    action: 'mask-undo',
    key: 'z',
    modifiers: 'control-or-meta',
    scope: 'mask-editor',
    label: '編集中のマスクを元に戻す',
    displayedKey: 'Ctrl+Z / ⌘Z',
    condition: 'マスク編集を操作対象にしているときだけ使えます。',
  },
  {
    action: 'mask-redo',
    key: 'z',
    modifiers: 'control-or-meta-shift',
    scope: 'mask-editor',
    label: '編集中のマスクをやり直す',
    displayedKey: 'Ctrl+Shift+Z / ⌘+Shift+Z',
    condition: 'マスク編集を操作対象にしているときだけ使えます。',
  },
  {
    action: 'mesh-undo',
    key: 'z',
    modifiers: 'control-or-meta',
    scope: 'viewport',
    label: 'メッシュ版履歴を元に戻す',
    displayedKey: 'Ctrl+Z / ⌘Z',
    condition: '版履歴APIとの接続は後続 #360 の範囲で、現時点では未接続です。',
  },
  {
    action: 'mesh-redo',
    key: 'z',
    modifiers: 'control-or-meta-shift',
    scope: 'viewport',
    label: 'メッシュ版履歴をやり直す',
    displayedKey: 'Ctrl+Shift+Z / ⌘+Shift+Z',
    condition: '版履歴APIとの接続は後続 #360 の範囲で、現時点では未接続です。',
  },
  {
    action: 'view-front',
    key: '1',
    code: 'Digit1',
    modifiers: 'none',
    scope: 'viewport',
    label: '正面',
    displayedKey: '1',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-back',
    key: '2',
    code: 'Digit2',
    modifiers: 'none',
    scope: 'viewport',
    label: '背面',
    displayedKey: '2',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-left',
    key: '3',
    code: 'Digit3',
    modifiers: 'none',
    scope: 'viewport',
    label: '左',
    displayedKey: '3',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-right',
    key: '4',
    code: 'Digit4',
    modifiers: 'none',
    scope: 'viewport',
    label: '右',
    displayedKey: '4',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-top',
    key: '5',
    code: 'Digit5',
    modifiers: 'none',
    scope: 'viewport',
    label: '上面',
    displayedKey: '5',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-bottom',
    key: '6',
    code: 'Digit6',
    modifiers: 'none',
    scope: 'viewport',
    label: '下面',
    displayedKey: '6',
    condition: '3D表示が操作対象のときだけ使えます。テンキーではなく上段の数字キーです。',
  },
  {
    action: 'view-fit',
    key: 'f',
    modifiers: 'none',
    scope: 'viewport',
    label: 'フィット',
    displayedKey: 'F',
    condition: '3D表示が操作対象のときだけ使えます。',
  },
  {
    action: 'view-home',
    key: 'h',
    modifiers: 'none',
    scope: 'viewport',
    label: 'ホーム',
    displayedKey: 'H',
    condition: '3D表示が操作対象のときだけ使えます。',
  },
  {
    action: 'toggle-projection',
    key: 'p',
    modifiers: 'none',
    scope: 'viewport',
    label: '透視投影・正射影を切り替える',
    displayedKey: 'P',
    condition: '3D表示が操作対象のときだけ使えます。',
  },
];

export interface KeyboardShortcutContext {
  readonly activeArea: 'jobs' | 'workspace' | 'details' | 'info' | 'application';
  readonly workspaceView: 'mesh' | 'mask';
}

export function resolveKeyboardShortcut(
  event: KeyboardEvent,
  context: KeyboardShortcutContext,
): KeyboardShortcutAction | null {
  if (
    event.defaultPrevented ||
    event.isComposing ||
    event.key === 'Process' ||
    isEditingTarget(event.target) ||
    (typeof document !== 'undefined' && isEditingTarget(document.activeElement))
  ) {
    return null;
  }

  const applicationShortcut = KEYBOARD_SHORTCUTS.find(
    (shortcut) => shortcut.scope === 'application' && matches(event, shortcut),
  );
  if (applicationShortcut) return applicationShortcut.action;

  const activeScope =
    context.activeArea === 'workspace'
      ? context.workspaceView === 'mask'
        ? 'mask-editor'
        : 'viewport'
      : null;
  if (!activeScope) return null;

  return (
    KEYBOARD_SHORTCUTS.find(
      (shortcut) => shortcut.scope === activeScope && matches(event, shortcut),
    )?.action ?? null
  );
}

function matches(event: KeyboardEvent, shortcut: KeyboardShortcutDefinition): boolean {
  const keyMatches =
    event.key.toLowerCase() === shortcut.key.toLowerCase() &&
    (!shortcut.code || event.code === shortcut.code);
  if (!keyMatches || event.altKey) return false;

  switch (shortcut.modifiers) {
    case 'none':
      return !event.ctrlKey && !event.metaKey && (shortcut.key === '?' || !event.shiftKey);
    case 'control-or-meta':
      return event.ctrlKey !== event.metaKey && !event.shiftKey;
    case 'control-or-meta-shift':
      return event.ctrlKey !== event.metaKey && event.shiftKey;
  }
}

function isEditingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    Boolean(target.closest('input, textarea, select, [contenteditable="true"], [role="textbox"]'))
  );
}
