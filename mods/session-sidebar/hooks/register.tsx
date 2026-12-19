import { atom, read, update } from 'claude-code';
import type { EngineInterface, Register, UiScrollInput, UiScrollResult } from 'claude-code';
import type { SidebarState, SidebarStored } from '../types';
import {
  applyInventory, awaitingHistory, beginLocate, cancelNavigation, currentNavigation, failInventory, finishLocate, TranscriptPending,
  initialState, invalidateScope, migrateState, moveSelection, parseInventory, setWindow,
  startRefresh, ticketFor, truncateCells,
} from './catalog';
import { paneWindow, revealSelection, scrollWindow } from './layout';
import { canRetryDirectory, catalogRowParts, directoryFeedback, displayEntry, emptyCatalogLabel, PANE_COLUMNS, previewPlacement, previewReveal, requestScope,
  needsPreview, scopeLabel, SIDEBAR_COLORS } from './presentation';
import { runtime, tr } from './i18n';

const PANE = 'session-sidebar';
const SHAPE = 'sidebar-1';
const REFRESH_DEBOUNCE_MS = 600;
const TIMEOUT_MS = 120_000;
const store = atom({ plugin: 'session-sidebar', key: 'sidebar' } as const,
  { state: initialState() } satisfies SidebarStored, { shape: SHAPE });

// 仅保留本次打开的时间，不采集请求内容。生成渲染树不代表终端已绘制。
type OpenTiming = {
  start: number; refresh: number; processMs: number; parseMs: number; retried: boolean;
  commitMs?: number; treeMs?: number;
};
let timing: OpenTiming | null = null;

// 这里标识正在执行的模块；磁盘上的 manifest 可能已更新但宿主尚未重载。
const UI_VERSION = '0.4.0';

export function timingNotice(t: OpenTiming | null): string {
  const source = `v${UI_VERSION} · Remy-CC`;
  if (!t || t.treeMs === undefined || t.commitMs === undefined)
    return `${source} · ${tr('暂无本次打开的可定位目录计时', 'No timing for this opening yet')}`;
  return `${source} · ${tr('打开至目录树', 'Open to tree')} ${Math.round(t.treeMs)} ms`
    + ` · ${tr('进程', 'Process')} ${Math.round(t.processMs)} · ${tr('解析', 'Parse')} ${Math.round(t.parseMs)}`
    + ` · ${tr('提交', 'Commit')} ${Math.round(t.commitMs)}${t.retried ? tr(' · 已重试', ' · Retried') : ''}`;
}

let reloadPromise: Promise<void> | null = null;
let reloadAgain = false;
let opening = false;
let toggling = false;
let timer: { cancel(): void } | null = null;
let eventGeneration = 0;
let activation = 0;
let mainView = true;
let paneFocused = false;
let bottomMarker = '';
let renderedWindow: { sessionId: string | null; scope: string | null; sourceStart: number;
  sourceAnchor: string | null; sourceCapacity: number; start: number; capacity: number; width: number } | null = null;

function observedWindow(state: SidebarState): SidebarState {
  const window = renderedWindow;
  if (!window || state.sessionId !== window.sessionId || state.scope !== window.scope
      || state.windowStart !== window.sourceStart || state.windowAnchor !== window.sourceAnchor
      || state.windowCapacity !== window.sourceCapacity) return state;
  return setWindow(state, window.start, window.capacity);
}

async function save($: EngineInterface, change: (value: SidebarState) => SidebarState): Promise<SidebarState> {
  const written = await update($, store, current => ({ ...current, state: change(observedWindow(migrateState(current.state))) }));
  return written.state;
}

async function stateOf($: EngineInterface): Promise<SidebarState> {
  return migrateState((await read($, store)).state);
}

function forSession(state: SidebarState, id: string): SidebarState {
  if (state.sessionId === id) return state;
  return { ...(state.sessionId === null ? state : initialState()), sessionId: id };
}

async function bindSession($: EngineInterface): Promise<string> {
  const id = await $.session.id();
  await save($, state => forSession(state, id));
  return id;
}

async function inventory($: EngineInterface, id: string, sample?: OpenTiming): Promise<ReturnType<typeof parseInventory>> {
  // Never resolve the interpreter through the session's working directory or PATH.
  const python = runtime.python;
  if (!/^(?:[a-z]:[\\/]|\/|\\\\)/i.test(python))
    throw new Error(tr('缺少 Python，请安装后重装 Remy-CC', 'Install Python, then reinstall Remy-CC'));
  const { transcriptPath } = await $.session.info();
  if (!transcriptPath) throw new TranscriptPending(tr('宿主尚未提供会话文件', 'Waiting for transcript path'));
  const path = transcriptPath.replace(/\\/g, '/');
  if (!/^(?:[a-z]:)?\//i.test(path) || path.split('/').includes('..') || path.split('/').pop() !== `${id}.jsonl`)
    throw new Error(tr('会话路径与当前会话不符，未读取', 'Transcript path does not match session'));
  const script = `${$.plugin.root}/inventory.py`;
  let result;
  const start = performance.now();
  try {
    result = await $.process.run([python, '-I', '-B', script, '--lang', runtime.language, transcriptPath, '--session', id], { timeoutMs: TIMEOUT_MS });
  } catch {
    throw new Error(tr('Python 调用失败，请检查解释器和执行权限', 'Check Python and process permissions'));
  } finally {
    if (sample) sample.processMs += performance.now() - start;
  }
  if (result.isStdoutTruncated) throw new Error(tr('目录输出被截断；未采用结果', 'Truncated output ignored'));
  if (!result.stdout.trim())
    throw new Error(tr(`目录进程无输出（退出码 ${result.exitCode}）· 请检查加载路径`, `No output (exit ${result.exitCode}) · Check install path`));
  const returned = performance.now();
  let parsed;
  try { parsed = parseInventory(result.stdout); }
  finally { if (sample) sample.parseMs += performance.now() - returned; }
  if (result.exitCode !== 0) throw new Error(tr(`只读进程退出码 ${result.exitCode}；未采用结果`, `Reader exited ${result.exitCode}; output ignored`));
  if (parsed.sessionId !== id) throw new Error(tr('目录数据的会话标识不符；未采用结果', 'Session ID mismatch; output ignored'));
  return parsed;
}

function ownsRead(state: SidebarState, ticket: SidebarState): boolean {
  return state.opened && state.sessionId === ticket.sessionId && state.generation === ticket.generation
    && state.refreshGeneration === ticket.refreshGeneration;
}

// 只在用户打开目录时等待一次。事件刷新和手动重试不递归追加读取。
async function readOnOpen($: EngineInterface, id: string, ticket: SidebarState, epoch: number, sample?: OpenTiming) {
  try {
    const first = await inventory($, id, sample);
    if (!awaitingHistory(first)) return first;
  } catch (error) {
    if (!(error instanceof TranscriptPending)) throw error;
  }
  await $.clock.sleep(180);
  if (!ownsRead(await stateOf($), ticket) || (await $.session.id()) !== id || epoch !== eventGeneration) return null;
  if (sample) sample.retried = true;
  return inventory($, id, sample);
}

export async function reload($: EngineInterface, opened?: SidebarState): Promise<void> {
  if (reloadPromise) { reloadAgain = true; return reloadPromise; }
  timer?.cancel();
  timer = null;
  reloadPromise = runReload($, opened).finally(() => { reloadPromise = null; });
  return reloadPromise;
}

async function runReload($: EngineInterface, opened?: SidebarState): Promise<void> {
  let attempts = 0;
  do {
    attempts += 1;
    reloadAgain = false;
    let ticket: SidebarState | null = null;
    const epoch = eventGeneration;
    try {
      const id = await $.session.id();
      const first = attempts === 1 ? opened : undefined;
      if (first) {
        // 展开面板时可能已收到追加事件。复用同一次打开的新代次，不能取消定时刷新后停在加载中。
        const current = await stateOf($);
        if (id !== first.sessionId || !current.opened || current.sessionId !== id
            || current.refreshGeneration !== first.refreshGeneration) break;
        ticket = current;
      } else {
        ticket = await save($, state => state.opened && state.sessionId === id ? startRefresh(state) : state);
        if (!ticket.opened || ticket.sessionId !== id) return;
      }
      const sample = first && timing?.refresh === first.refreshGeneration ? timing : undefined;
      const parsed = first ? await readOnOpen($, id, ticket, epoch, sample) : await inventory($, id);
      if (!parsed || (await $.session.id()) !== id) continue;
      if (epoch !== eventGeneration) {
        reloadAgain = (await stateOf($)).opened;
        continue;
      }
      const owner = ticket;
      const commit = performance.now();
      await save($, state => ownsRead(state, owner) ? applyInventory(state, parsed) : state);
      if (sample) sample.commitMs = performance.now() - commit;
    } catch (error) {
      const owner = ticket;
      if (epoch !== eventGeneration || (owner && await $.session.id().catch(() => null) !== owner.sessionId)) continue;
      await save($, state => !state.opened || (owner && !ownsRead(state, owner)) ? state
        : failInventory(state, error instanceof Error ? error.message : String(error))).catch(() => {});
    }
  } while (reloadAgain && attempts < 2);
  if (reloadAgain && (await stateOf($)).opened) {
    reloadAgain = false;
    schedule($);
  }
}

export async function retryDirectory($: EngineInterface): Promise<void> {
  if (canRetryDirectory(await stateOf($))) await reload($);
}

async function markDirty($: EngineInterface): Promise<void> {
  eventGeneration += 1;
  const state = await save($, invalidateScope);
  if (state.opened) schedule($);
}

function schedule($: EngineInterface): void {
  // 连续追加只合并到已排定的读取，不把首次更新无限推迟。
  if (timer) return;
  timer = $.clock.after(REFRESH_DEBOUNCE_MS, () => {
    timer = null;
    void reload($).catch(() => {});
  });
}

export async function open($: EngineInterface, start = performance.now()): Promise<void> {
  if (opening) return;
  opening = true;
  try {
    const id = await $.session.id();
    const ticket = await save($, state => startRefresh({ ...forSession(state, id), opened: true, status: '' }));
    timing = { start, refresh: ticket.refreshGeneration, processMs: 0, parseMs: 0, retried: false };
    await $.ui.open({ id: PANE, title: tr('会话导航', 'Requests'), columns: PANE_COLUMNS, backgroundColor: 'transparent' });
    await reload($, ticket);
  } catch (error) {
    await save($, state => ({ ...failInventory(state,
      tr(`无法打开侧栏：${error instanceof Error ? error.message : String(error)}`, `Cannot open sidebar: ${error instanceof Error ? error.message : String(error)}`)), opened: false })).catch(() => {});
  } finally {
    opening = false;
  }
}

export async function close($: EngineInterface): Promise<void> {
  activation += 1;
  timer?.cancel();
  timer = null;
  reloadAgain = false;
  await save($, state => ({ ...cancelNavigation(state), opened: false,
    refreshGeneration: state.refreshGeneration + 1 }));
  await $.ui.close({ id: PANE });
}

async function toggle($: EngineInterface): Promise<void> {
  if (toggling) return;
  toggling = true;
  const start = performance.now();
  try {
    if ((await stateOf($)).opened) await close($);
    else await open($, start);
  } finally {
    toggling = false;
  }
}

function catalogWindow(state: SidebarState, rows: number, columns?: number) {
  // 滚轮事件只提供高度；沿用该会话上次绘制的真实宽度。
  const width = columns ?? (renderedWindow?.sessionId === state.sessionId ? renderedWindow.width : PANE_COLUMNS - 2);
  const count = state.entries.length;
  const showPreview = rows >= 12 && width >= 20
    && state.entries.some(entry => needsPreview(displayEntry(entry), count, width));
  return paneWindow(count, -1, state.windowStart, rows, showPreview);
}

function selectInWindow(state: SidebarState, delta: number, rows: number): SidebarState {
  const window = catalogWindow(state, rows);
  const next = moveSelection(setWindow(state, window.start, window.capacity), delta);
  const index = next.entries.findIndex(entry => entry.uuid === next.selected);
  return setWindow(next, revealSelection(window, next.entries.length, index), window.capacity);
}

export async function scrollCatalog(
  $: EngineInterface, e: UiScrollInput, next: (input: UiScrollInput) => Promise<UiScrollResult>,
): Promise<UiScrollResult> {
  if (e.component !== 'Pane' || e.requestId !== PANE || e.origin.kind !== 'person') return next(e);
  if (e.by === 0) return {};
  await save($, state => {
    const window = catalogWindow(state, e.bodyRows);
    if (e.pointer && (e.pointer.row < window.headerRows || e.pointer.row >= window.headerRows + window.listRows)) return state;
    if (!e.pointer && Math.abs(e.by) === 1) return selectInWindow(state, Math.sign(e.by), e.bodyRows);
    return setWindow(state, scrollWindow(window, state.entries.length, e.by), window.capacity);
  });
  $.ui.invalidate('ui.render');
  return {};
}

async function observeFocus($: EngineInterface, focused: boolean): Promise<void> {
  const lost = paneFocused && !focused;
  paneFocused = focused;
  if (lost) {
    activation += 1;
    await save($, cancelNavigation);
  }
}

export async function locate($: EngineInterface, requestedUuid?: string): Promise<string> {
  const operation = ++activation;
  const id = await bindSession($);
  const before = await stateOf($);
  if (!before.opened || operation !== activation) return '';
  const requested = requestedUuid ?? before.selected;
  if (mainView && (!before.verified || before.phase !== 'ready')) {
    await save($, state => operation === activation ? { ...state, status: tr('正在核对目录…', 'Verifying…') } : state);
    await reload($);
    if (operation !== activation || (await $.session.id()) !== id) return '';
    await save($, state => operation === activation ? { ...state, status: '' } : state);
  }
  const panes = await $.ui.panes();
  const heldKeys = panes.some(pane => pane.id === PANE && pane.isFocused);
  let accepted = false;
  const prepared = await save($, state => {
    if (operation !== activation) return state;
    if (!mainView) return { ...cancelNavigation(state), status: tr('请回到主对话再定位', 'Return to the main conversation to jump') };
    const check = beginLocate(state, requested);
    accepted = check.ok;
    return check.ok ? check.next : { ...cancelNavigation(state), status: check.reason };
  });
  if (!accepted || operation !== activation) return prepared.status;
  const ticket = ticketFor(prepared);
  const latest = await stateOf($);
  const focusNow = (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused);
  if (operation !== activation || !mainView || !currentNavigation(latest, ticket)
      || latest.generation !== ticket.generation || !latest.verified || (heldKeys && !focusNow)) {
    await save($, state => currentNavigation(state, ticket) ? cancelNavigation(state) : state);
    return '';
  }
  let outcome: { ok: true } | { ok: false; reason: string };
  try {
    const result = await $.ui.scroll({ to: { requestId: ticket.target }, block: 'start' });
    outcome = result.deny === undefined ? { ok: true } : { ok: false, reason: result.deny };
  } catch (error) {
    outcome = { ok: false, reason: error instanceof Error ? error.message : String(error) };
  }
  const sessionNow = await $.session.id();
  const focused = (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused);
  const settled = await save($, state => {
    if (!currentNavigation(state, ticket)) return state;
    if (operation !== activation || sessionNow !== id || !mainView || (heldKeys && !focused)) return cancelNavigation(state);
    return finishLocate(state, ticket, outcome);
  });
  return settled.status;
}

export async function jumpToBottom($: EngineInterface): Promise<void> {
  const operation = ++activation;
  const id = await bindSession($);
  const heldKeys = (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused);
  const prepared = await save($, state => {
    if (operation !== activation || !state.opened) return state;
    if (!mainView) return { ...cancelNavigation(state), status: tr('请回到主对话再定位', 'Return to the main conversation to jump') };
    return { ...cancelNavigation(state), pending: true, navigationTarget: 'conversation-bottom', status: '' };
  });
  if (!prepared.pending || operation !== activation) return;
  const ticket = ticketFor(prepared);
  try {
    // 新的显示行位于点击时的对话末尾；它不进入 transcript 或模型上下文。
    bottomMarker = `sidebar-bottom-${ticket.navigationGeneration}`;
    const placed = await $.ui.place({ id: bottomMarker });
    if (!placed.isPlaced) throw new Error(placed.reason);
    const state = await stateOf($);
    const focused = (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused);
    if (operation !== activation || !mainView || !currentNavigation(state, ticket)
        || (await $.session.id()) !== id || (heldKeys && !focused)) {
      await save($, value => currentNavigation(value, ticket) ? cancelNavigation(value) : value);
      return;
    }
    const result = await $.ui.scroll({ to: { requestId: placed.requestId }, block: 'end' });
    const sessionNow = await $.session.id();
    const focusedNow = (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused);
    await save($, value => {
      if (!currentNavigation(value, ticket)) return value;
      if (operation !== activation || !mainView || sessionNow !== id || (heldKeys && !focusedNow)) return cancelNavigation(value);
      return { ...value, pending: false, navigationTarget: null,
        status: result.deny ? `${tr('跳转失败：', 'Scroll failed: ')}${result.deny}` : '' };
    });
  } catch (error) {
    const sameSession = (await $.session.id()) === id;
    await save($, value => {
      if (!currentNavigation(value, ticket)) return value;
      if (operation !== activation || !mainView || !sameSession) return cancelNavigation(value);
      return { ...value, pending: false, navigationTarget: null,
        status: `${tr('跳转失败：', 'Scroll failed: ')}${error instanceof Error ? error.message : String(error)}` };
    });
  }
}

export async function observeView($: EngineInterface, agentId?: string): Promise<void> {
  mainView = agentId === undefined;
  activation += 1;
  await save($, cancelNavigation);
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    timing = null;
    eventGeneration += 1;
    activation += 1;
    paneFocused = false;
    timer?.cancel();
    timer = null;
    try {
      const previous = (await read($, store)).state;
      const legacy = previous?.modelVersion !== 3;
      await bindSession($);
      const state = await save($, current => invalidateScope(cancelNavigation(current)));
      if (legacy) await $.ui.close({ id: PANE });
      else if (state.opened && e.isInteractive && e.surface === 'terminal') {
        await $.ui.open({ id: PANE, title: tr('会话导航', 'Requests'), columns: PANE_COLUMNS, backgroundColor: 'transparent' });
        schedule($);
      }
    } catch (error) {
      await save($, state => failInventory(state,
        error instanceof Error ? error.message : String(error))).catch(() => {});
    }
    return next(e);
  });

  on('ui.render', { component: 'PromptHint' }, async ($, e, next) => {
    const original = await next(e);
    if (e.surface !== 'terminal') return original;
    const { Box, Button } = $.ui.resolve(e);
    const state = await stateOf($);
    return (
      <Box flexDirection="row" gap={1} alignItems="center">
        <Box flexGrow={1} flexShrink={1}>{original}</Box>
        <Button key="sidebar-open" label={state.opened ? tr('收起导航 ‹', 'Hide requests ‹') : tr('请求导航 ›', 'Requests ›')}
          variant="secondary" onPress={async () => { await toggle($); }} />
      </Box>
    );
  });

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e, next) => {
    if (e.surface !== 'terminal') return next(e);
    const { Box, Text, Button } = $.ui.resolve(e);
    const view = e.props.view.agentId === undefined;
    if ((mainView && !view) || (paneFocused && !e.props.isFocused)) activation += 1;
    mainView = view;
    paneFocused = e.props.isFocused;
    const stored = await stateOf($);
    const width = Math.max(0, e.props.bodyColumns - 2);
    const window = catalogWindow(stored, e.props.scroll.bodyRows, width);
    renderedWindow = { width, sessionId: stored.sessionId, scope: stored.scope, sourceStart: stored.windowStart,
      sourceAnchor: stored.windowAnchor, sourceCapacity: stored.windowCapacity,
      start: window.capacity > 0 ? window.start : stored.windowStart, capacity: window.capacity };
    const state = window.capacity > 0 ? setWindow(stored, window.start, window.capacity) : stored;
    const visible = width >= 5 ? state.entries.slice(window.start, window.end).map(displayEntry) : [];
    const retry = state.phase === 'failed' || state.phase === 'unconfirmed';
    const selectedIndex = state.selected ? state.entries.findIndex(row => row.uuid === state.selected) : -1;
    const message = !view ? tr('当前是代理视图 · 请回主对话', 'Agent view · Return to main conversation')
      : retry || state.pending || state.status || (state.entries.length && !state.verified) ? directoryFeedback(state) : '';
    const compact = width < 42;
    const card = previewPlacement(window.headerRows, window.listRows, window.previewRows);
    const tone = retry || state.status.startsWith(tr('定位失败', 'Jump failed')) || state.status.startsWith(tr('跳转失败', 'Scroll failed'))
      ? 'warning' : state.phase === 'loading' || state.pending ? 'claude' : 'subtle';
    const rule = '─'.repeat(Math.max(0, Math.floor(width)));
    const pane = (
      <Box key="sidebar-body" flexDirection="column" height={window.rows} paddingX={1}
        overflow="hidden">
        {window.headerRows > 0 && <Box key="sidebar-heading" flexDirection="column" height={window.headerRows}
          flexShrink={0}>
          <Box flexDirection="row" justifyContent="space-between" height={1} overflow="hidden">
            <Button key="open-timing" plain onPress={() => $.ui.toast(timingNotice(timing))}>
              <Text color="claude" weight="bold" wrap="truncate-end" hover={{ inverse: true }}>{tr('≡ 会话导航', '≡ Requests')}</Text>
            </Button>
            <Text color={SIDEBAR_COLORS.muted} wrap="truncate-end">{scopeLabel(state, window.start, window.end)}</Text>
          </Box>
          {window.headerRows === 2 && <Text color={SIDEBAR_COLORS.rule} wrap="truncate-end">{rule}</Text>}
        </Box>}
        <Box key="sidebar-list" flexDirection="column" height={window.listRows} flexShrink={0} overflow="hidden">
          {visible.map((entry, offset) => {
            const selected = entry.uuid === state.selected;
            const scope = requestScope(window.start + offset);
            const parts = catalogRowParts(entry, window.start + offset, state.entries.length, selected, width);
            return <Box key={`item-${entry.uuid}`} height={1} flexShrink={0} overflow="hidden" hover={{ scope }}>
              <Button key={`row-${entry.uuid}`} plain onPress={async () => { await locate($, entry.uuid); }}>
                <Text wrap="truncate-end" color={SIDEBAR_COLORS.text} dimColor={!state.verified && state.phase !== 'loading'}>
                  <Text color="claude">{parts.marker}</Text>
                  <Text color={selected ? 'claude' : SIDEBAR_COLORS.muted}
                    hover={{ scope, color: 'claude' }}>{parts.number}</Text>
                  {parts.separator}<Text color={selected ? 'claude' : SIDEBAR_COLORS.text}
                    hover={{ scope, color: 'claude', underline: true }}>{parts.body.trimEnd()}</Text>
                  {parts.body.slice(parts.body.trimEnd().length)}
                </Text>
              </Button>
            </Box>;
          })}
          {visible.length === 0 && window.listRows > 0 && <Text color="subtle" wrap="truncate-end">
            {state.entries.length ? tr('窗口太窄，尝试加宽侧栏', 'Widen the sidebar') : emptyCatalogLabel(state)}
          </Text>}
        </Box>
        {window.previewRows > 0 && <Box key="sidebar-preview" height={window.previewRows}
          flexShrink={0} overflow="hidden" />}
        <Box key="sidebar-footer" flexDirection="column" height={window.footerRows}
          flexShrink={0} overflow="hidden">
          {window.statusRows > 0 && <Box key="sidebar-feedback" height={1} flexShrink={0}
            flexDirection="row" justifyContent="center" overflow="hidden">
            {message ? <Text color={tone === 'subtle' ? SIDEBAR_COLORS.muted : tone} wrap="truncate-end">
              {truncateCells(message, width)}</Text> : <Text color={SIDEBAR_COLORS.rule} wrap="truncate-end">{rule}</Text>}
          </Box>}
          {window.controlsRows > 0 && <Box key="sidebar-actions" height={1} flexShrink={0}
            flexDirection="row" gap={1} alignItems="center" overflow="hidden">
            <Button key="prev" label="↑" plain={compact || undefined} variant="secondary"
              onPress={async () => { await save($, current => selectInWindow(current, -1, window.rows)); }} />
            <Button key="next" label="↓" plain={compact || undefined} variant="secondary"
              onPress={async () => { await save($, current => selectInWindow(current, 1, window.rows)); }} />
            <Button key="go" label={tr('定位', 'Go')} plain={compact || undefined} hotkey={width >= 32 ? 'g' : undefined}
              variant="secondary" dimColor={!view || !state.selected}
              onPress={async () => { if (width >= 5 && window.capacity > 0) await locate($); }} />
            {selectedIndex >= 0 && !retry && width >= 44 && <Text color={SIDEBAR_COLORS.muted} wrap="truncate-end">
              {`${tr('已选', 'Selected')} ${String(selectedIndex + 1).padStart(2, '0')}`}</Text>}
            <Box flexGrow={1} />
            {retry && <Button key="retry" label={width >= 20 ? tr('重试', 'Retry') : '↻'} plain={compact || undefined} variant="secondary"
              dimColor={!canRetryDirectory(state)} onPress={async () => { await retryDirectory($); }} />}
            <Button key="bottom" label={width >= 46 ? tr('对话末尾', 'Bottom') : width >= 20 ? tr('末尾', 'End') : '⇣'} plain={compact || undefined} variant="secondary" dimColor={!view}
              onPress={async () => { await jumpToBottom($); }} />
          </Box>}
        </Box>
        {card && visible.map((entry, offset) => {
          if (!needsPreview(entry, state.entries.length, width)) return null;
          return <Box key={`preview-card-${entry.uuid}`} position="absolute" top={card.top}
            left={1} right={1} height={card.height} flexDirection="column" paddingX={1}
            display="none" hover={previewReveal(window.start + offset)} overflow="hidden">
            <Box key={`preview-title-${entry.uuid}`} height={1} flexShrink={0} overflow="hidden">
              <Text color="claude" wrap="truncate-end">{tr(`请求 ${window.start + offset + 1} · 点击定位`, `Request ${window.start + offset + 1} · Jump`)}</Text>
            </Box>
            <Box key={`preview-content-${entry.uuid}`} height={2} flexShrink={0} overflow="hidden">
              <Button key={`preview-go-${entry.uuid}`} plain onPress={async () => { await locate($, entry.uuid); }}>
                <Text color={SIDEBAR_COLORS.text}>{truncateCells(entry.preview, (width - 2) * 2)}</Text>
              </Button>
            </Box>
          </Box>;
        })}
      </Box>
    );
    if (timing && timing.treeMs === undefined && timing.refresh === state.refreshGeneration
        && state.opened && view && state.verified && state.phase === 'ready' && visible.length > 0)
      timing.treeMs = performance.now() - timing.start;
    return pane;
  });

  on('ui.render', { component: 'Placed' }, async ($, e, next) => {
    if (e.props.plugin !== 'session-sidebar' || !e.props.id.startsWith('sidebar-bottom-')) return next(e);
    const { Text } = $.ui.resolve(e);
    return e.props.id === bottomMarker ? <Text color="subtle">{tr('─ 当前对话 ─', '─ Current conversation ─')}</Text> : <Text />;
  });

  on('ui.scroll', { requestId: PANE }, ($, e, next) => scrollCatalog($, e, next));
  on('ui.focus', { requestId: PANE }, async ($, e, next) => {
    const result = await next(e);
    try {
      await observeFocus($, (await $.ui.panes()).some(pane => pane.id === PANE && pane.isFocused));
    } catch {}
    return result;
  });
  on('classic.SessionStart', async ($, e, next) => {
    try { if ((await stateOf($)).opened) schedule($); } catch {}
    return next(e);
  });
  on('classic.UserPromptSubmit', ($, e, next) => next(e));
  on('classic.FileChanged', async ($, e, next) => {
    try {
      const id = await $.session.id();
      if (typeof e.file_path === 'string' && e.file_path.replace(/\\/g, '/').endsWith(`/${id}.jsonl`)) await markDirty($);
    } catch {}
    return next(e);
  });
  on('session.append', async ($, e, next) => {
    const result = await next(e);
    if (e.agentId === undefined) await markDirty($).catch(() => {});
    return result;
  });
  on('ui.view', async ($, e, next) => {
    const result = await next(e);
    if (result.deny === undefined) await observeView($, e.agentId).catch(() => {});
    return result;
  });
  on('session.end', async ($, e, next) => {
    timer?.cancel();
    timer = null;
    activation += 1;
    eventGeneration += 1;
    reloadAgain = false;
    await save($, () => initialState());
    return next(e);
  });
  on('ui.close', { id: PANE }, async ($, e, next) => {
    activation += 1;
    timer?.cancel();
    timer = null;
    reloadAgain = false;
    paneFocused = false;
    await save($, state => ({ ...cancelNavigation(state), opened: false,
      refreshGeneration: state.refreshGeneration + 1 }));
    return next(e);
  });
};
