import { expect, test } from 'claude-code/testing';
import type { EngineInterface, On, UiScrollArgs, UiScrollInput } from 'claude-code';
import { close, jumpToBottom, locate, observeView, open, reload, retryDirectory, scrollCatalog, timingNotice } from './register';
import { directoryFeedback, scopeLabel } from './presentation';
import type { SidebarState, SidebarStored } from '../types';
import { runtime, requestCount } from './i18n';
import { historyOutput } from './history.fixture';
import {
  applyInventory, beginLocate, branchNotice, failInventory, formatRow, initialState, migrateState,
  moveSelection, parseInventory, PREVIEW_CHARS, SCHEMA, setWindow, textColumns, truncateCells,
} from './catalog';

const payload = (over: Record<string, unknown> = {}) => JSON.stringify({
  schema: SCHEMA, sessionId: 'sess', branch: 'confirmed',
  boundary: { kind: 'session-start', ordinal: 0, id: null }, complete: true,
  members: ['a', 'b', 'c', 'p'], reason: 'synthetic-confirmed',
  requests: [{ uuid: 'a', time: null, preview: '第一条' }, { uuid: 'b', time: null, preview: '第二条' }],
  counts: { requests: Array.isArray(over.requests) ? over.requests.length : 2 }, ...over,
});
const ready = () => ({ ...applyInventory(initialState(), parseInventory(payload())), opened: true, selected: 'b' });

const fixturePython = '/fixture/Python 3/python';

function historyHarness(on: On, python = fixturePython) {
  // Direct calls use a mock process and interpreter. UI mounts load a separate
  // copy of the repository module, whose interpreter is intentionally empty.
  runtime.python = python;
  let stored: { shape: string; value: SidebarStored } | undefined;
  let version = 0;
  let sessionId = 'sidebar-history-fixture';
  let shown = false;
  let focused = false;
  let rejectOpen = false;
  let duringOpen = () => {};
  let rejectWrites = false;
  let rejectNextReady = false;
  const commands: string[][] = [];
  const targets: string[] = [];
  const openings: unknown[] = [];
  const markers: string[] = [];
  let beforePlace: () => Promise<void> = async () => {};
  let refusePlacement = false;
  let closes = 0;
  let response = { exitCode: 0, stdout: historyOutput, stderr: '', isStdoutTruncated: false, isStderrTruncated: false };
  let beforeProcess: () => Promise<void> = async () => {};
  let beforeRead: () => Promise<void> = async () => {};
  let scrolling: (target: string) => Promise<{ deny?: string }> = async () => ({});
  const listeners: { matches: (state: SidebarState) => boolean; resolve: () => void }[] = [];
  function notify() {
    const state = migrateState(stored?.value.state);
    for (let index = listeners.length - 1; index >= 0; index -= 1)
      if (listeners[index]!.matches(state)) listeners.splice(index, 1)[0]!.resolve();
  }
  function write(value: typeof stored, ifVersion?: number) {
    if (rejectWrites || (rejectNextReady && value?.value.state.phase === 'ready')) {
      rejectNextReady = false;
      throw new Error('synthetic state refusal');
    }
    if (ifVersion !== undefined && ifVersion !== version) return { isSet: false, version };
    stored = value;
    version += 1;
    notify();
    return { isSet: true, version };
  }
  on('state.get', async () => { await beforeRead(); return { value: { value: stored, version } }; });
  on('state.set', (_, e) => {
    try { return { value: write(e.value as typeof stored, e.ifVersion) }; }
    catch { return { deny: 'synthetic state refusal' }; }
  });
  let path: string | undefined;
  let waitForRetry: (ms: number) => Promise<void> = async () => {};
  const info = () => ({ transcriptPath: path ?? `C:\\Test User\\projects\\project\\${sessionId}.jsonl` });
  on('session.id', () => ({ value: sessionId }));
  on('session.info', () => ({ value: info() as Awaited<ReturnType<EngineInterface['session']['info']>> }));
  on('session.start', (_, e) => ({ cwd: e.cwd }));
  const panes = () => shown ? [{ id: 'session-sidebar', title: '会话导航', isShown: true, isFocused: focused, isPlaced: true }] : [];
  on('ui.panes', () => ({ value: panes() }));
  on('ui.view', () => ({ value: {} }));
  on('session.end', (_, e) => ({ sessionId: e.sessionId }));
  on('ui.open', (_, e) => { openings.push(e); shown = true; return { value: { isPlaced: true } }; });
  on('ui.close', () => { closes += 1; shown = false; focused = false; return { value: undefined }; });
  on('process.run', async (_, e) => { commands.push([...e.argv]); await beforeProcess(); return { value: response }; });
  on('fs.read', () => ({ deny: 'synthetic test has no file reads' }));
  on('fs.list', () => ({ deny: 'synthetic test has no directory reads' }));
  on('ui.scroll', () => ({ deny: 'synthetic host scroll refusal' }));
  on('ui.place', async (_, e) => {
    markers.push(e.id); await beforePlace();
    return { value: refusePlacement ? { isPlaced: false as const, reason: 'synthetic placement refusal' }
      : { isPlaced: true as const, requestId: `placed-${e.id}` } };
  });
  const stateDollar = {
    get: async () => { await beforeRead(); return { value: stored, version }; },
    set: async (_ref: unknown, value: typeof stored, options?: { ifVersion?: number }) => write(value, options?.ifVersion),
  };
  const dollar = { state: stateDollar, session: { id: async () => sessionId, info: async () => info() },
    clock: { sleep: (ms: number) => waitForRetry(ms) },
    plugin: { root: 'synthetic-plugin-root' },
    process: { run: async (argv: string[]) => {
      commands.push([...argv]); await beforeProcess(); return response;
    } }, ui: {
    panes: async () => panes(),
    open: async (args: unknown) => {
      if (rejectOpen) throw new Error('synthetic open refusal');
      duringOpen();
      openings.push(args); shown = true; return { isPlaced: true };
    },
    close: async () => { closes += 1; shown = false; focused = false; },
    place: async (args: { id: string }) => {
      markers.push(args.id); await beforePlace();
      return refusePlacement ? { isPlaced: false, reason: 'synthetic placement refusal' }
        : { isPlaced: true, requestId: `placed-${args.id}` };
    },
    scroll: async (args: UiScrollArgs) => {
      const target = typeof args.to === 'object' && 'requestId' in args.to ? args.to.requestId : '';
      targets.push(target);
      return scrolling(target);
    },
    invalidate: () => {},
  } } as unknown as EngineInterface;
  return {
    dollar, commands, targets, openings, markers,
    path: (value: string) => { path = value; },
    retryWait: (fn: typeof waitForRetry) => { waitForRetry = fn; },
    pausePlace: (fn: () => Promise<void>) => { beforePlace = fn; },
    refusePlace: () => { refusePlacement = true; },
    state: () => migrateState(stored?.value.state),
    seed: (value: unknown) => { stored = { shape: 'sidebar-1', value: { state: value as SidebarState } }; version += 1; },
    change: (fn: (state: SidebarState) => SidebarState) => {
      stored = { shape: 'sidebar-1', value: { state: fn(migrateState(stored?.value.state)) } }; version += 1; notify();
    },
    ready: () => { stored = { shape: 'sidebar-1', value: { state: {
      ...applyInventory(initialState(), parseInventory(historyOutput)), opened: true } } }; version += 1; shown = true; },
    response: (value: Partial<typeof response>) => { response = { ...response, ...value }; },
    pause: (fn: () => Promise<void>) => { beforeProcess = fn; },
    pauseReads: (fn: () => Promise<void>) => { beforeRead = fn; },
    scroll: (fn: typeof scrolling) => { scrolling = fn; },
    focus: (value: boolean) => { focused = value; },
    session: (value: string) => { sessionId = value; },
    refuseOpen: () => { rejectOpen = true; },
    opening: (fn: () => void) => { duringOpen = fn; },
    refuseReadyOnce: () => { rejectNextReady = true; },
    refuseWrites: () => { rejectWrites = true; },
    closes: () => closes,
    waitFor: (matches: (state: SidebarState) => boolean) => new Promise<void>(resolve => {
      if (matches(migrateState(stored?.value.state))) resolve();
      else listeners.push({ matches, resolve });
    }),
  };
}

function gate() {
  let release!: () => void;
  let entered!: () => void;
  const waiting = new Promise<void>(resolve => { release = resolve; });
  const reached = new Promise<void>(resolve => { entered = resolve; });
  return { waiting, reached, release, entered };
}

const paneProps = (columns = 30, rows = 13, focused = false) => ({ title: '会话导航', isFocused: focused,
  bodyColumns: columns, placement: 'dock' as const, scroll: { offset: 0, bodyRows: rows, contentRows: rows }, view: {} });

test('清单解析压平控制字符，保留schema2外部契约', () => {
  const data = parseInventory(payload({ requests: [{ uuid: 'a', time: null, preview: '  多\n行\u0007 文本  ' }] }));
  expect(data.requests).toEqual([{ uuid: 'a', time: null, preview: '多 行 文本' }]);
  expect(JSON.parse(historyOutput).schema).toBe(2);
  expect(parseInventory(historyOutput).requests.map(entry => entry.uuid)).toEqual(['history-a', 'history-b']);
});

test('预览上限不切开代理对，省略明确显示', () => {
  const preview = parseInventory(payload({ requests: [{ uuid: 'a', preview: '字'.repeat(77) + '👩‍💻'.repeat(20) }] })).requests[0]!.preview;
  expect(Array.from(preview).length).toBeLessThanOrEqual(PREVIEW_CHARS);
  expect(preview.endsWith('...')).toBe(true);
  expect(preview.includes('�')).toBe(false);
  expect(preview.endsWith('‍...')).toBe(false);
});

test('非法结构版本身份成员计数和错误输出仍被拒绝', () => {
  const bad = ['not json', JSON.stringify({ schema: SCHEMA, error: 'read-failed' }),
    payload({ schema: 999 }), payload({ branch: 'weird' }), payload({ complete: undefined }),
    payload({ requests: [{ uuid: '', preview: 'x' }] }),
    payload({ requests: [{ uuid: 'a', preview: 'x' }, { uuid: 'a', preview: 'y' }] }),
    payload({ members: ['a', 'a'] }), payload({ members: [] }), payload({ counts: { requests: 99 } })];
  for (const input of bad) expect(() => parseInventory(input)).toThrow();
});

test('失败与真空目录不同，重复清单不重复追加', () => {
  const previous = ready();
  const failed = failInventory(previous, '无法启动只读进程');
  expect(failed.entries).toEqual(previous.entries);
  expect(beginLocate(failed).ok).toBe(false);
  const empty = applyInventory(previous, parseInventory(payload({ requests: [] })));
  expect(empty.directoryStatus).toBe('当前有效范围没有用户请求');
  expect(empty.selected).toBe(null);
  expect(applyInventory(previous, parseInventory(payload())).entries).toEqual(previous.entries);
  expect(branchNotice('confirmed', 1)).toBe('');
  expect(branchNotice('ambiguous', 3)).toContain('分支未确认');
});

test('选择与定位分离，无选择时从当前窗口首条开始', () => {
  const state = setWindow({ ...ready(), selected: null }, 1, 1);
  expect(moveSelection(state, -1).selected).toBe('b');
  expect(moveSelection(state, 1).pending).toBe(false);
  expect(moveSelection(ready(), -99).selected).toBe('a');
  expect(moveSelection(ready(), 99).selected).toBe('b');
  expect(moveSelection(initialState(), 1).selected).toBe(null);
  expect(beginLocate({ ...ready(), selected: null }).ok).toBe(false);
  expect(beginLocate(ready(), 'gone').ok).toBe(false);
  const a = beginLocate(ready(), 'a');
  if (!a.ok) throw new Error(a.reason);
  expect(beginLocate(a.next, 'b').ok).toBe(true);
});

test('单行截断按列预算处理ASCII中文组合字符和代表性emoji', () => {
  for (const text of ['abcdefghi', '中文请求内容', 'ab中文cd中文', 'é'.repeat(10), '😀'.repeat(8),
    '👩‍💻'.repeat(8), '🇨🇳'.repeat(8), '👍🏽'.repeat(8)]) {
    for (const width of [5, 7, 12, 24, 30]) {
      const row = formatRow({ uuid: 'a', time: null, preview: text }, true, width);
      expect(textColumns(row)).toBeLessThanOrEqual(width);
      expect(row.includes('\n')).toBe(false);
      expect(row.includes('�')).toBe(false);
      if (textColumns(text) > width - 2) expect(row.endsWith('...')).toBe(true);
    }
  }
  expect(truncateCells('中文', 4)).toBe('中文');
  expect(truncateCells('abcde', 4)).toBe('a...');
  expect(formatRow({ uuid: 'a', time: null, preview: '短' }, true, 24).slice(2))
    .toBe(formatRow({ uuid: 'a', time: null, preview: '短' }, false, 24).slice(2));
});

test('初始关闭且旧模型升级关闭一次，不读取并保留浏览', async ($, on) => {
  const history = historyHarness(on);
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true });
  expect(history.openings.length).toBe(0);
  expect(history.commands.length).toBe(0);
  history.seed({ modelVersion: 2, sessionId: 'sidebar-history-fixture', entries: parseInventory(historyOutput).requests,
    selected: 'history-b', returnAnchor: 'history-a', pending: true, windowStart: 1 });
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true });
  expect(history.state().entries.length).toBe(2);
  expect(history.state().selected).toBe('history-b');
  expect(history.state().windowStart).toBe(1);
  expect(history.state().opened).toBe(false);
  expect(history.state().verified).toBe(false);
  expect(history.closes()).toBe(1);
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true });
  expect(history.closes()).toBe(1);
  expect(history.commands.length).toBe(0);
});

test('提示行保留原生树与控件，带草稿鼠标打开不请求焦点', async ($, on) => {
  const history = historyHarness(on);
  let nativePresses = 0;
  on('ui.render', { component: 'PromptHint' }, ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e);
    return h(Box, { flexDirection: 'row' }, h(Text, null, e.props.hint),
      h(Button, { key: 'native-action', label: '宿主操作', onPress: () => { nativePresses += 1; } })) as import('claude-code').RenderElement;
  });
  const hint = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'PromptHint',
    props: { isDraft: true, isWorking: false, hint: '保留的宿主提示' },
    viewport: { columns: 140, rows: 40, isFullscreen: true } });
  expect(await hint.find({ type: 'Text', text: '保留的宿主提示' })).toBeDefined();
  await hint.press({ key: 'native-action', plugin: 'test' });
  await hint.press({ key: 'sidebar-open' });
  expect(nativePresses).toBe(1);
  expect(history.state().verified).toBe(false);
  expect(history.state().directoryStatus).toContain('缺少 Python');
  expect(history.openings.length).toBe(1);
  expect('focus' in (history.openings[0] as object)).toBe(false);
  expect(history.commands.length).toBe(0);
  await retryDirectory(history.dollar);
  expect(history.state().verified).toBe(true);
  expect(history.commands.length).toBe(1);
  expect(history.commands[0]!.slice(-2)).toEqual(['--session', 'sidebar-history-fixture']);
  await hint.press({ key: 'sidebar-open' });
  expect(history.state().opened).toBe(false);
  expect(history.state().entries.length).toBe(2);
  await hint.unmount();
});

test('打开被拒绝不运行清单进程', async ($, on) => {
  const history = historyHarness(on);
  history.refuseOpen();
  await open(history.dollar);
  expect(history.commands.length).toBe(0);
  expect(history.state().opened).toBe(false);
  expect(history.state().directoryStatus).toContain('无法打开侧栏');
});

test('解释器缺失或非绝对路径时不启动进程，并提示重新安装', async (_, on) => {
  const history = historyHarness(on, '');
  for (const path of ['', 'python', './python', 'C:python.exe']) {
    runtime.python = path;
    await open(history.dollar);
    expect(history.state().phase).toBe('failed');
    expect(history.state().directoryStatus).toContain('缺少 Python');
    expect(history.commands.length).toBe(0);
    await close(history.dollar);
  }
});

test('恢复启动后首次打开直接读取已有请求，不依赖新增prompt事件', async ($, on) => {
  const history = historyHarness(on);
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true });
  expect(history.commands.length).toBe(0);
  await open(history.dollar);
  expect(history.commands.length).toBe(1);
  expect(history.state().verified).toBe(true);
  expect(history.state().entries.map(entry => entry.uuid)).toEqual(['history-a', 'history-b']);
  expect(history.commands[0]!.slice(0, 4)).toEqual([fixturePython, '-I', '-B', 'synthetic-plugin-root/inventory.py']);
  expect(history.commands[0]!.slice(4, 6)).toEqual(['--lang', 'zh-CN']);
  expect(history.commands[0]!.slice(-3)).toEqual(['C:\\Test User\\projects\\project\\sidebar-history-fixture.jsonl', '--session', 'sidebar-history-fixture']);
  expect('members' in history.state()).toBe(false);
  await locate(history.dollar, 'history-a');
  expect(history.targets).toEqual(['history-a']);
  expect(history.commands.length).toBe(1);
});

test('脚本路径失效导致空输出时显示退出码，不误报会话 JSON 损坏', async (_, on) => {
  const history = historyHarness(on);
  history.response({ exitCode: 2, stdout: '', stderr: 'synthetic private path' });
  await open(history.dollar);
  expect(history.state().phase).toBe('failed');
  expect(history.state().directoryStatus).toBe('目录进程无输出（退出码 2）· 请检查加载路径');
  expect(history.commands.length).toBe(1);
});

test('固定解释器启动失败时不尝试项目 PATH 中的其他程序', async (_, on) => {
  const history = historyHarness(on);
  history.pause(async () => { throw new Error('synthetic interpreter unavailable'); });
  await open(history.dollar);
  expect(history.commands.map(argv => argv[0])).toEqual([fixturePython]);
  expect(history.state().phase).toBe('failed');
  expect(history.state().directoryStatus).toContain('Python 调用失败');
});

test('已有状态中的截断粘贴预览在目录与悬停卡片同步清理，不重新读取', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  const preview = '<pasted_content id="ab12"> 继续开发示例应用的登录、注销与权限管理功能，并优化交互…';
  history.change(state => ({ ...state, entries: [{ ...state.entries[0]!, preview }] }));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  for (const key of ['row-history-a', 'preview-go-history-a']) {
    const row = await pane.find({ type: 'Button', key });
    expect(row!.text).toContain('继续开发示例应用');
    expect(row!.text).not.toContain('pasted_content');
  }
  expect(history.state().entries[0]!.preview).toBe(preview);
  expect(history.commands.length).toBe(0);
  await pane.unmount();
});

test('标题只报告本次打开至可定位渲染树的耗时，不重读或夹带内容', async ($, on) => {
  const history = historyHarness(on);
  const notices: string[] = [];
  on('ui.toast', (_, e) => { notices.push(e.text); return { value: undefined }; });
  const hint = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'PromptHint',
    props: { isDraft: false, isWorking: false, hint: '' }, viewport: { columns: 160, rows: 40, isFullscreen: true } });
  await hint.press({ key: 'sidebar-open' });
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  expect(notices).toEqual([]);
  await pane.press({ key: 'open-timing' });
  expect(notices.length).toBe(1);
  expect(notices[0]).toBe('v0.4.0 · Remy-CC · 暂无本次打开的可定位目录计时');
  expect(history.commands.length).toBe(0);
  expect(timingNotice({ start: 0, refresh: 1, processMs: 20, parseMs: 3, commitMs: 2, treeMs: 40, retried: true }))
    .toBe('v0.4.0 · Remy-CC · 打开至目录树 40 ms · 进程 20 · 解析 3 · 提交 2 · 已重试');
  await pane.unmount();
  await hint.unmount();
});

test('旧版状态去掉父链但保留选择与目录', () => {
  const state = ready();
  expect(migrateState({ ...state, members: ['a', 'b', 'c'] })).toEqual(state);
});

const notReady = { stdout: JSON.stringify({ schema: 2, error: 'read-failed: FileNotFoundError' }), exitCode: 1 };
for (const kind of ['path', 'file', 'checkpoint', 'partial']) {
  test(`首开时${kind}尚未就绪，自动恢复并可按 UUID 定位`, async (_, on) => {
    const history = historyHarness(on);
    if (kind === 'path') history.path('');
    else if (kind === 'file') history.response(notReady);
    else history.response({ stdout: JSON.stringify({ ...JSON.parse(historyOutput), requests: [], members: [],
      branch: 'ambiguous', complete: kind !== 'partial', reason: 'explicit-anchor-unavailable',
      counts: { requests: 0, partialLastLine: kind === 'partial' ? 1 : 0 } }) });
    let waits = 0;
    history.retryWait(async ms => {
      waits++;
      expect(ms).toBeGreaterThan(0);
      expect(history.state().phase).toBe('loading');
      history.path('/project/sidebar-history-fixture.jsonl');
      history.response({ stdout: historyOutput, exitCode: 0 });
    });
    await open(history.dollar);
    expect(waits).toBe(1);
    expect(history.commands.length).toBe(kind === 'path' ? 1 : 2);
    expect(history.commands.at(-1)!.at(-3)).toBe('/project/sidebar-history-fixture.jsonl');
    await locate(history.dollar, 'history-b');
    expect(history.targets).toEqual(['history-b']);
  });
}

test('面板展开期间目录失效，首开和补读使用更新后的代次', async (_, on) => {
  const history = historyHarness(on);
  history.opening(() => history.change(state => ({ ...state, generation: state.generation + 1 })));
  history.response(notReady);
  history.retryWait(async () => history.response({ stdout: historyOutput, exitCode: 0 }));
  await open(history.dollar);
  expect(history.commands.length).toBe(2);
  expect(history.state().phase).toBe('ready');
});

test('持续找不到文件只补读一次，后续普通刷新不自动重试', async (_, on) => {
  const history = historyHarness(on);
  history.response(notReady);
  await open(history.dollar);
  expect(history.commands.length).toBe(2);
  expect(history.state().phase).toBe('failed');
  await reload(history.dollar);
  expect(history.commands.length).toBe(3);
});

for (const action of ['close', 'switch']) {
  test(`恢复等待期间 ${action} 不再发起读取`, async (_, on) => {
    const history = historyHarness(on);
    history.response(notReady);
    history.retryWait(async () => {
      if (action === 'close') await close(history.dollar);
      else history.session('another');
    });
    await open(history.dollar);
    expect(history.commands.length).toBe(1);
    expect(history.state().verified).toBe(false);
  });
}

test('路径会话不匹配时不启动扫描，不遍历其他项目', async (_, on) => {
  const history = historyHarness(on);
  history.path('/other/another.jsonl');
  await open(history.dollar);
  expect(history.commands.length).toBe(0);
  expect(history.state().directoryStatus).toContain('不符');
});

test('明确撤空、多个候选和损坏记录均不触发恢复补读', async (_, on) => {
  const history = historyHarness(on);
  let waits = 0;
  history.retryWait(async () => { waits++; });
  for (const row of [{ branch: 'confirmed', reason: 'explicit-empty' },
    { branch: 'ambiguous', reason: 'multiple-main-terminals' },
    { branch: 'ambiguous', reason: 'missing-parent', complete: false, counts: { requests: 0, invalidLines: 1 } }]) {
    history.response({ stdout: JSON.stringify({ ...JSON.parse(historyOutput), requests: [], members: [], counts: { requests: 0 }, ...row }) });
    await open(history.dollar);
    expect(history.state().verified).toBe(row.branch === 'confirmed');
    await close(history.dollar);
  }
  expect(waits).toBe(0);
  expect(history.commands.length).toBe(3);
});

test('读取已结束但分支缺连接时显示具体原因，不显示假加载或零请求', async ($, on) => {
  const history = historyHarness(on);
  const source = JSON.parse(historyOutput);
  history.response({ stdout: JSON.stringify({ ...source, branch: 'ambiguous', reason: 'missing-parent',
    requests: [], members: [], counts: { requests: 0, terminalCount: 2 } }) });
  await open(history.dollar);
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  expect(history.state().phase).toBe('unconfirmed');
  expect(await pane.find({ type: 'Text', text: '正在读取请求…' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: '当前会话 · 0 条请求' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: '当前分支缺少连接记录 · 请重试' })).toBeDefined();
  expect(await pane.find({ type: 'Text', text: '历史目录待核对' })).toBeDefined();
  await pane.unmount();
});

test('长目录每项一行，正常不绘制返回刷新焦点字段', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, entries: Array.from({ length: 100 }, (_, index) => ({
    uuid: `long-${index}`, time: null, preview: '长中文请求😀'.repeat(10) })), selected: 'long-3' }));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(), viewport: { columns: 140, rows: 40, isFullscreen: true } });
  expect((await pane.find({ type: 'Box', key: 'sidebar-list' }))!.props.height).toBe(6);
  expect((await pane.find({ type: 'Box', key: 'sidebar-footer' }))!.props.height).toBe(2);
  expect((await pane.find({ type: 'Box', key: 'item-long-0' }))!.props.height).toBe(1);
  const row = await pane.find({ type: 'Button', key: 'row-long-3' });
  expect(row!.text.trimEnd().endsWith('...')).toBe(true);
  expect(row!.text.startsWith('▎ 004  ')).toBe(true);
  expect(await pane.find({ type: 'Button', key: 'row-long-6' })).toBeUndefined();
  for (const key of ['back', 'end-reading', 'reload', 'collapse'])
    expect(await pane.find({ type: 'Button', key })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: /焦点：|原处|无法返回/ })).toBeUndefined();
  await pane.unmount();
});

test('预览卡片初始隐藏且不改变单行目录，模拟按钮沿同一UUID定位', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, entries: state.entries.map((row, i) => i ? row : { ...row, preview: '长文本'.repeat(15) }) }));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  const card = await pane.find({ type: 'Box', key: 'preview-card-history-a' });
  expect(card!.props.display).toBe('none');
  expect(card!.props.position).toBe('absolute');
  expect(card!.props.height).toBe(3);
  expect(card!.props.top).toBe(15);
  expect((await pane.find({ type: 'Box', key: 'sidebar-preview' }))!.props.height).toBe(3);
  expect((await pane.find({ type: 'Box', key: 'sidebar-list' }))!.props.height).toBe(13);
  expect(await pane.find({ type: 'Box', key: 'preview-card-history-b' })).toBeUndefined();
  expect((await pane.find({ type: 'Box', key: 'item-history-a' }))!.props.height).toBe(1);
  expect(history.commands.length).toBe(0);
  await pane.press({ key: 'preview-go-history-a' });
  expect(history.state().selected).toBe('history-a');
  expect(history.state().status).toContain('定位失败');
  await pane.unmount();
});

test('单行操作区保留选择、定位和末尾；短条目不占用预览行', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  const actions = await pane.find({ type: 'Box', key: 'sidebar-actions' });
  expect(actions!.props.height).toBe(1);
  expect(actions!.text).toContain('定位');
  expect(actions!.text).toContain('末尾');
  expect((await pane.find({ type: 'Box', key: 'sidebar-list' }))!.props.height).toBe(16);
  expect(await pane.find({ type: 'Box', key: 'sidebar-preview' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: '压缩后 · 2 条请求' })).toBeDefined();
  await pane.press({ key: 'next' });
  await pane.press({ key: 'next' });
  expect(history.state().selected).toBe('history-b');
  await pane.press({ key: 'prev' });
  expect(history.state().selected).toBe('history-a');
  expect(history.commands.length).toBe(0);
  await pane.unmount();
});

test('正常显示选中序号，异常才出现重试，提示行居中', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, selected: 'history-b' }));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  expect(await pane.find({ type: 'Button', key: 'retry' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: '已选 02' })).toBeDefined();
  expect((await pane.find({ type: 'Box', key: 'sidebar-feedback' }))!.props.justifyContent).toBe('center');
  expect(history.commands.length).toBe(0);
  history.change(state => ({ ...state, phase: 'failed', verified: false }));
  await pane.redraw();
  expect((await pane.find({ type: 'Button', key: 'retry' }))!.props.dimColor).toBe(false);
  history.change(state => ({ ...state, phase: 'ready', verified: true }));
  await pane.press({ key: 'retry' });
  expect(history.commands.length).toBe(0);
  history.change(state => ({ ...state, phase: 'failed', verified: false, pending: true }));
  await pane.redraw();
  await pane.press({ key: 'retry' });
  expect(history.commands.length).toBe(0);
  await pane.unmount();
});

test('精简操作区在目录未确认时提供重试入口', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, phase: 'unconfirmed', verified: false }));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(24, 5), viewport: { columns: 120, rows: 20, isFullscreen: true } });
  expect(await pane.find({ type: 'Button', key: 'retry' })).toBeDefined();
  await pane.press({ key: 'retry' });
  expect(history.commands.length).toBe(0);
  expect(history.state().directoryStatus).toContain('缺少 Python');
  await retryDirectory(history.dollar);
  expect(history.commands.length).toBe(1);
  expect(history.state().verified).toBe(true);
  await pane.unmount();
});

test('背景交给宿主，序号使用次级色，透明预览没有占位文字叠在下面', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  expect((history.openings[0] as { backgroundColor: string }).backgroundColor).toBe('transparent');
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  for (const key of ['sidebar-body', 'sidebar-heading', 'sidebar-footer'])
    expect((await pane.find({ type: 'Box', key }))!.props.backgroundColor).toBeUndefined();
  let runs = await pane.findAll({ type: 'Text' });
  expect(runs.find(run => run.text.trim() === '01')?.props.color).toBe('inactive');
  expect(await pane.find({ type: 'Box', key: 'preview-card-history-a' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: '将鼠标停在请求上查看预览' })).toBeUndefined();
  history.change(state => ({ ...state, selected: 'history-a' }));
  await pane.redraw();
  runs = await pane.findAll({ type: 'Text' });
  expect(runs.find(run => run.text.trim() === '01')?.props.color).toBe('claude');
  expect(runs.find(run => run.text.trim() === '▎')?.props.color).toBe('claude');
  expect(runs.some(run => run.props.inverse === true)).toBe(false);
  await pane.unmount();
});

test('短请求无卡片，长请求在窄宽窗口中都保留一行标题和两行正文', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  for (const columns of [24, 54]) {
    for (const preview of ['短请求', '中文长请求'.repeat(30)]) {
      history.change(state => ({ ...state, entries: state.entries.map(entry => ({ ...entry, preview })) }));
      const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
        requestId: 'session-sidebar', props: paneProps(columns, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
      const title = await pane.find({ type: 'Box', key: 'preview-title-history-a' });
      const body = await pane.find({ type: 'Box', key: 'preview-content-history-a' });
      if (preview === '短请求') {
        expect(title).toBeUndefined();
        expect(body).toBeUndefined();
      } else {
        expect(title!.props.height).toBe(1);
        expect(title!.props.flexShrink).toBe(0);
        expect(title!.text).toBe('请求 1 · 点击定位');
        expect(body!.props.height).toBe(2);
        expect(body!.props.overflow).toBe('hidden');
      }
      await pane.unmount();
    }
  }
});

test('实际Button press激活点击UUID并等待拒绝结果，不模拟成功', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(60, 20), viewport: { columns: 140, rows: 40, isFullscreen: true } });
  await pane.press({ key: 'row-history-a' });
  expect(history.state().selected).toBe('history-a');
  expect(history.state().pending).toBe(false);
  expect(history.state().status).toContain('定位失败');
  await pane.unmount();
});

test('读取错误保留旧目录，重试恢复后隐藏按钮', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  const cases = [
    { stdout: '{not json}', exitCode: 0, isStdoutTruncated: false },
    { stdout: JSON.stringify({ schema: 2, error: 'read-failed' }), exitCode: 1, isStdoutTruncated: false },
    { stdout: JSON.stringify({ ...JSON.parse(historyOutput), schema: 999 }), exitCode: 0, isStdoutTruncated: false },
    { stdout: JSON.stringify({ ...JSON.parse(historyOutput), sessionId: 'other' }), exitCode: 0, isStdoutTruncated: false },
    { stdout: historyOutput, exitCode: 1, isStdoutTruncated: false },
    { stdout: historyOutput, exitCode: 0, isStdoutTruncated: true },
  ];
  for (const response of cases) {
    history.change(state => ({ ...state, selected: 'history-a' }));
    history.response(response);
    await reload(history.dollar);
    expect(history.state().phase).toBe('failed');
    expect(history.state().entries.length).toBe(2);
    expect(history.state().selected).toBe('history-a');
    expect(beginLocate(history.state()).ok).toBe(false);
    const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
      requestId: 'session-sidebar', props: paneProps(60), viewport: { columns: 140, rows: 40, isFullscreen: true } });
    expect(await pane.find({ type: 'Text', text: /^读取失败：/ })).toBeDefined();
    expect(await pane.find({ type: 'Button', key: 'retry' })).toBeDefined();
    history.response({ stdout: historyOutput, exitCode: 0, isStdoutTruncated: false });
    await pane.press({ key: 'retry' });
    expect(history.state().directoryStatus).toContain('缺少 Python');
    await retryDirectory(history.dollar);
    expect(history.state().verified).toBe(true);
    await pane.redraw();
    expect(await pane.find({ type: 'Button', key: 'retry' })).toBeUndefined();
    await pane.unmount();
  }
});

test('歧义清单不替换为真空目录或暴露候选诊断', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  history.response({ stdout: JSON.stringify({ ...JSON.parse(historyOutput), branch: 'ambiguous',
    requests: [], members: [], counts: { requests: 0, terminalCount: 232 } }) });
  await reload(history.dollar);
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(60), viewport: { columns: 140, rows: 40, isFullscreen: true } });
  expect(history.state().entries.length).toBe(2);
  expect(history.state().verified).toBe(false);
  expect(await pane.find({ type: 'Text', text: '当前有效范围没有用户请求' })).toBeUndefined();
  expect(await pane.find({ type: 'Text', text: /232/ })).toBeUndefined();
  await pane.press({ key: 'row-history-a' });
  expect(history.state().status).toBe('目录暂未确认，定位不可用');
  await pane.unmount();
});

test('清单读取期间选择和窗口变化不被旧快照覆盖，press等待读取', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  const wait = gate();
  history.pause(async () => { wait.entered(); await wait.waiting; });
  let finished = false;
  const refreshing = reload(history.dollar).then(() => { finished = true; });
  await wait.reached;
  expect(finished).toBe(false);
  history.change(state => setWindow({ ...state, selected: 'history-b' }, 1, 1));
  wait.release();
  await refreshing;
  expect(history.state().selected).toBe('history-b');
  expect(history.state().windowAnchor).toBe('history-b');
});

test('ready写回拒绝进入失败，不虚报成功', async ($, on) => {
  const history = historyHarness(on);
  history.refuseReadyOnce();
  await open(history.dollar);
  expect(history.state().phase).toBe('failed');
  expect(history.state().directoryStatus).toContain('synthetic state refusal');
});

test('状态写回拒绝不启动进程或留下未处理拒绝', async ($, on) => {
  const history = historyHarness(on);
  history.refuseWrites();
  await open(history.dollar);
  expect(history.commands.length).toBe(0);
  expect(history.state().verified).toBe(false);
});

test('目录滚轮包括边界只改窗口，标题和固定区不连带滚动', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => setWindow({ ...state, selected: 'item-19',
    entries: Array.from({ length: 20 }, (_, index) => ({ uuid: `item-${index}`, time: null, preview: `${index}` })) }, 0, 11));
  let forwarded = 0;
  const next = async () => { forwarded += 1; return {}; };
  const wheel: UiScrollInput = { component: 'Pane', requestId: 'session-sidebar', offset: 1, by: 2,
    bodyRows: 13, contentRows: 13, origin: { kind: 'person' }, pointer: { column: 2, row: 4 } };
  await scrollCatalog(history.dollar, wheel, next);
  expect(history.state().windowStart).toBe(2);
  expect(history.state().selected).toBe('item-19');
  await scrollCatalog(history.dollar, { ...wheel, pointer: { column: 2, row: 0 } }, next);
  expect(history.state().windowStart).toBe(2);
  await scrollCatalog(history.dollar, { ...wheel, pointer: { column: 2, row: 12 } }, next);
  expect(history.state().windowStart).toBe(2);
  await scrollCatalog(history.dollar, { ...wheel, by: 999 }, next);
  expect(history.state().windowStart).toBe(11);
  expect(history.targets).toEqual([]);
  expect(forwarded).toBe(0);
});

test('固定预览区上的滚轮不移动请求列表', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => setWindow({ ...state, entries: Array.from({ length: 30 }, (_, index) => ({
    uuid: `preview-scroll-${index}`, time: null, preview: index === 24 ? '长请求'.repeat(20) : `${index}` })) }, 0, 13));
  const wheel: UiScrollInput = { component: 'Pane', requestId: 'session-sidebar', offset: 2, by: 2,
    bodyRows: 20, contentRows: 20, origin: { kind: 'person' }, pointer: { column: 3, row: 15 } };
  await scrollCatalog(history.dollar, wheel, async () => ({}));
  expect(history.state().windowStart).toBe(0);
  await scrollCatalog(history.dollar, { ...wheel, pointer: { column: 3, row: 4 } }, async () => ({}));
  expect(history.state().windowStart).toBe(2);
});

test('其他Pane与插件scroll来源保持next结果', async (_, on) => {
  const history = historyHarness(on);
  let forwarded = 0;
  const next = async () => { forwarded += 1; return { deny: 'synthetic passthrough' }; };
  const event: UiScrollInput = { component: 'Pane', requestId: 'other-pane', offset: 1, by: 1,
    bodyRows: 13, contentRows: 30, origin: { kind: 'person' } };
  expect(await scrollCatalog(history.dollar, event, next)).toEqual({ deny: 'synthetic passthrough' });
  expect(await scrollCatalog(history.dollar, { ...event, requestId: 'session-sidebar',
    origin: { kind: 'plugin', name: 'other-plugin' } }, next)).toEqual({ deny: 'synthetic passthrough' });
  expect(forwarded).toBe(2);
});

test('点击未确认的旧目录先重新读取，再按同一UUID定位', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, verified: false, phase: 'loading' }));
  await locate(history.dollar, 'history-a');
  expect(history.commands.length).toBe(1);
  expect(history.state().verified).toBe(true);
  expect(history.targets).toEqual(['history-a']);
});

test('点击核对后目标被移出目录，不定位相似项或替代项', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, verified: false, phase: 'loading' }));
  const source = JSON.parse(historyOutput);
  history.response({ stdout: JSON.stringify({ ...source,
    requests: source.requests.filter((row: { uuid: string }) => row.uuid !== 'history-a'),
    counts: { ...source.counts, requests: 1 } }) });
  await locate(history.dollar, 'history-a');
  expect(history.targets).toEqual([]);
  expect(history.state().status).toBe('请求已不在当前目录');
});

test('核对等待期间关闭，不提交旧点击的滚动', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, verified: false, phase: 'loading' }));
  const wait = gate();
  history.pause(async () => { wait.entered(); await wait.waiting; });
  const navigating = locate(history.dollar, 'history-a');
  await wait.reached;
  await close(history.dollar);
  wait.release(); await navigating;
  expect(history.targets).toEqual([]);
  expect(history.state().opened).toBe(false);
});

test('到底部使用新显示行的requestId，不借目录末条请求冒充底部', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => ({ ...state, verified: false, phase: 'failed' }));
  await jumpToBottom(history.dollar);
  expect(history.commands).toEqual([]);
  expect(history.markers.length).toBe(1);
  expect(history.targets).toEqual([`placed-${history.markers[0]}`]);
  expect(history.state().pending).toBe(false);
  await jumpToBottom(history.dollar);
  expect(history.markers[1]).not.toBe(history.markers[0]);
});

test('到底部显示行被拒绝时反馈，不发送滚动', async (_, on) => {
  const history = historyHarness(on);
  history.ready(); history.refusePlace();
  await jumpToBottom(history.dollar);
  expect(history.targets).toEqual([]);
  expect(history.state().status).toContain('synthetic placement refusal');
  expect(history.state().pending).toBe(false);
});

test('到底部等待期间关闭，旧显示行结果不再触发滚动', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  const wait = gate();
  history.pausePlace(async () => { wait.entered(); await wait.waiting; });
  const navigating = jumpToBottom(history.dollar);
  await wait.reached;
  await close(history.dollar);
  wait.release(); await navigating;
  expect(history.targets).toEqual([]);
  expect(history.state().pending).toBe(false);
});

test('实际到底部Button的宿主拒绝呈现为失败，不改草稿或打开新Pane', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(54, 20), viewport: { columns: 160, rows: 40, isFullscreen: true } });
  await pane.press({ key: 'bottom' });
  expect(history.markers.length).toBe(1);
  expect(history.state().status).toContain('跳转失败');
  expect(history.openings.length).toBe(0);
  await pane.unmount();
});

for (const order of ['A-first', 'B-first']) {
  test(`A/B的${order}完成顺序只允许当前B发布`, async (_, on) => {
    const history = historyHarness(on);
    history.ready();
    const a = gate();
    const b = gate();
    history.scroll(async target => {
      const wait = target === 'history-a' ? a : b;
      wait.entered(); await wait.waiting;
      return target === 'history-a' ? { deny: 'old A refusal' } : {};
    });
    const first = locate(history.dollar, 'history-a');
    await a.reached;
    const second = locate(history.dollar, 'history-b');
    await b.reached;
    history.change(state => setWindow({ ...state, selected: 'history-a' }, 1, 1));
    if (order === 'A-first') { a.release(); await first; expect(history.state().pending).toBe(true); b.release(); }
    else { b.release(); await second; a.release(); }
    await Promise.all([first, second]);
    expect(history.targets).toEqual(['history-a', 'history-b']);
    expect(history.state().selected).toBe('history-a');
    expect(history.state().windowAnchor).toBe('history-b');
    expect(history.state().pending).toBe(false);
    expect(history.state().status).toBe('');
  });
}

test('A提交前被B取代，只提交B；B拒绝不回退A', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  const wait = gate();
  let reads = 0;
  history.pauseReads(async () => { reads += 1; if (reads === 1) { wait.entered(); await wait.waiting; } });
  const first = locate(history.dollar, 'history-a');
  await wait.reached;
  history.scroll(async () => ({ deny: 'B refusal' }));
  await locate(history.dollar, 'history-b');
  wait.release();
  await first;
  expect(history.targets).toEqual(['history-b']);
  expect(history.state().status).toContain('B refusal');
});

test('同一目标重复激活不阻断后续不同目标', async (_, on) => {
  const history = historyHarness(on);
  history.ready();
  await locate(history.dollar, 'history-a');
  await locate(history.dollar, 'history-a');
  await locate(history.dollar, 'history-b');
  expect(history.targets).toEqual(['history-a', 'history-a', 'history-b']);
});

test('关闭后旧导航和旧清单完成不能重开或发布', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  const nav = gate();
  history.scroll(async () => { nav.entered(); await nav.waiting; return { deny: 'old refusal' }; });
  const navigating = locate(history.dollar, 'history-a');
  await nav.reached;
  const reading = gate();
  history.pause(async () => { reading.entered(); await reading.waiting; });
  const refreshing = reload(history.dollar);
  await reading.reached;
  await close(history.dollar);
  reading.release(); nav.release();
  await Promise.all([refreshing, navigating]);
  expect(history.state().opened).toBe(false);
  expect(history.state().pending).toBe(false);
  expect(history.state().entries.length).toBe(2);
  expect(history.state().status).toBe('');
  const before = history.commands.length;
  await reload(history.dollar);
  expect(history.commands.length).toBe(before);
  expect(history.openings.length).toBe(1);
});

for (const interruption of ['focus', 'session', 'view', 'scope', 'end']) {
  test(`${interruption}变化后不采用旧导航结果`, async ($, on) => {
    const history = historyHarness(on);
    history.ready(); history.focus(true);
    const wait = gate();
    history.scroll(async () => { wait.entered(); await wait.waiting; return { deny: 'obsolete refusal' }; });
    const navigation = locate(history.dollar, 'history-a');
    await wait.reached;
    if (interruption === 'focus') history.focus(false);
    if (interruption === 'session') history.session('another');
    if (interruption === 'view') await observeView(history.dollar, 'synthetic-agent');
    if (interruption === 'scope') history.change(state => ({ ...state, generation: state.generation + 1, verified: false }));
    if (interruption === 'end') await $.session.end({ reason: 'other', sessionId: 'sidebar-history-fixture', resume: { id: 'sidebar-history-fixture' } });
    wait.release(); await navigation;
    expect(history.state().pending).toBe(false);
    expect(history.state().status.includes('obsolete refusal')).toBe(false);
    await observeView(history.dollar);
  });
}

test('代理视图不能定位主目录，返回主视图后不自动定位', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  on('ui.view', () => ({ value: {} }));
  await observeView(history.dollar, 'synthetic-agent');
  await locate(history.dollar, 'history-a');
  expect(history.targets).toEqual([]);
  expect(history.state().status).toBe('请回到主对话再定位');
  await observeView(history.dollar);
  expect(history.targets).toEqual([]);
});

test('实际press在状态读取等待期间不会提前完成', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(60), viewport: { columns: 140, rows: 40, isFullscreen: true } });
  const wait = gate();
  let firstRead = true;
  history.pauseReads(async () => {
    if (firstRead) { firstRead = false; wait.entered(); await wait.waiting; }
  });
  let finished = false;
  const pressed = pane.press({ key: 'row-history-a' }).then(() => { finished = true; });
  await wait.reached;
  expect(finished).toBe(false);
  wait.release();
  await pressed;
  expect(history.state().pending).toBe(false);
  await pane.unmount();
});

test('resize渲染不写状态，实际窗口在后续滚轮事件中保存', async ($, on) => {
  const history = historyHarness(on);
  history.ready();
  history.change(state => setWindow({ ...state, entries: Array.from({ length: 100 }, (_, index) => ({
    uuid: `resize-${index}`, time: null, preview: `${index}` })) }, 89, 11));
  const pane = await $.ui.mount({ plugin: 'session-sidebar', surface: 'terminal', component: 'Pane',
    requestId: 'session-sidebar', props: paneProps(30, 20), viewport: { columns: 140, rows: 40, isFullscreen: true } });
  expect(await pane.find({ type: 'Button', key: 'row-resize-84' })).toBeDefined();
  expect(history.state().windowStart).toBe(89);
  expect(history.state().windowCapacity).toBe(11);
  await scrollCatalog(history.dollar, { component: 'Pane', requestId: 'session-sidebar', offset: 1, by: -1,
    bodyRows: 20, contentRows: 20, origin: { kind: 'person' }, pointer: { column: 2, row: 4 } }, async () => ({}));
  expect(history.state().windowStart).toBe(83);
  expect(history.state().windowAnchor).toBe('resize-83');
  expect(history.state().windowCapacity).toBe(16);
  await pane.unmount();
});

test('旧刷新代次不能重新赋予定位资格，重试可恢复', async ($, on) => {
  const history = historyHarness(on);
  await open(history.dollar);
  const wait = gate();
  history.pause(async () => { wait.entered(); await wait.waiting; });
  const reading = reload(history.dollar);
  await wait.reached;
  history.change(state => ({ ...state, generation: state.generation + 1, verified: false,
    directoryStatus: '新范围待核对' }));
  wait.release(); await reading;
  expect(history.state().verified).toBe(false);
  expect(history.state().directoryStatus).toBe('新范围待核对');
  history.pause(async () => {});
  await reload(history.dollar);
  expect(history.state().verified).toBe(true);
});

test('英文安装使用英文控件、数量、失败提示和读取参数，不翻译用户请求', async (_, on) => {
  const history = historyHarness(on, 'C:/Fixture Path/python.exe');
  runtime.language = 'en';
  try {
    expect(requestCount(1)).toBe('1 request');
    await open(history.dollar);
    expect(history.commands[0]![0]).toBe('C:/Fixture Path/python.exe');
    expect(history.commands[0]!.slice(4, 6)).toEqual(['--lang', 'en']);
    expect(history.state().entries[0]!.preview).toBe('加载前的历史请求甲');
    expect((history.openings[0] as { title: string }).title).toBe('Requests');
    expect(scopeLabel(history.state(), 0, 2)).toBe('After compact · 2 requests');
    expect(directoryFeedback(history.state())).toBe('Click to jump · Scroll to browse');
    expect(timingNotice(null)).toBe('v0.4.0 · Remy-CC · No timing for this opening yet');
    runtime.python = '';
    await reload(history.dollar);
    expect(history.commands.length).toBe(1);
    expect(directoryFeedback(history.state())).toContain('Read failed: Install Python');
  } finally {
    runtime.language = 'zh-CN';
  }
});
