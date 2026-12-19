import { expect, test } from 'claude-code/testing';
import { initialState, textColumns } from './catalog';
import { catalogRow, catalogRowParts, directoryFeedback, displayEntry, emptyCatalogLabel, previewPlacement, previewReveal, requestScope,
  needsPreview, scopeLabel, SIDEBAR_COLORS, viewportLabel } from './presentation';

test('同一正文仅在列宽容纳不下时有预览，计入编号位数', () => {
  const entry = { uuid: 'a', time: null, preview: '中'.repeat(23) };
  expect(needsPreview(entry, 99, 52)).toBe(false);
  expect(needsPreview(entry, 100, 52)).toBe(true);
  expect(needsPreview(entry, 99, 51)).toBe(true);
  expect(needsPreview(entry, 100, 19)).toBe(false);
});

test('旧预览仅展开已配对或被截短的粘贴前缀，不改行内引用和冲突标记', () => {
  const show = (preview: string) => displayEntry({ uuid: 'u', time: null, preview }).preview;
  const start = '<pasted_content id="ab12">';
  expect(show(`${start} 内容</pasted_content> 后续`)).toBe('内容 后续');
  expect(show(`${start} 内容...`)).toBe('内容...');
  for (const literal of [`${start} 未闭合`, `解读 ${start} …`, `${start} 内容</pasted_content id="beef">…`, '<xml>示例…'])
    expect(show(literal)).toBe(literal);
});

test('编号和单行高亮填充遵守中文与emoji显示列宽', () => {
  for (const columns of [12, 24, 54]) {
    const row = catalogRow({ uuid: 'a', time: null, preview: '中文请求👩‍💻'.repeat(20) }, 3, 100, true, columns);
    expect(row.startsWith('▎ 004  ')).toBe(true);
    expect(textColumns(row)).toBe(columns);
    expect(row.trimEnd().endsWith('...')).toBe(true);
    expect(row.includes('\n')).toBe(false);
  }
});

test('短请求不省略，窄窗口不为编号挤走全部正文', () => {
  expect(catalogRow({ uuid: 'a', time: null, preview: '短请求' }, 0, 5, false, 20).trimEnd()).toBe('  01  短请求');
  const narrow = catalogRow({ uuid: 'a', time: null, preview: '中文请求' }, 0, 5, false, 5);
  expect(textColumns(narrow)).toBeLessThanOrEqual(5);
  expect(narrow).not.toContain('01');
});

test('加载失败歧义和就绪分别反馈，失败原因不被通用警告隐藏', () => {
  const state = initialState();
  expect(directoryFeedback({ ...state, phase: 'loading' })).toBe('正在更新目录…');
  expect(directoryFeedback({ ...state, phase: 'failed', directoryStatus: '解释器退出 1' })).toContain('解释器退出 1');
  expect(directoryFeedback({ ...state, phase: 'unconfirmed', terminalCount: 232 })).not.toContain('232');
  expect(directoryFeedback({ ...state, status: '正在核对目录…' })).toBe('正在核对目录…');
  expect(directoryFeedback({ ...state, verified: true, phase: 'ready', entries: [{ uuid: 'a', time: null, preview: 'a' }] }))
    .toBe('点击定位 · 滚轮浏览');
});

test('预览从列表结束处开始，只占独立预留区，不覆盖相邻请求', () => {
  expect(previewPlacement(3, 7, 0)).toBe(null);
  expect(previewReveal(0)).toEqual({ scope: requestScope(0), display: 'flex' });
  expect(previewReveal(1).scope).not.toBe(requestScope(0));
  for (const listRows of [5, 9, 20]) {
    const card = previewPlacement(3, listRows, 3)!;
    expect(card.top).toBe(3 + listRows);
    expect(card.height).toBe(3);
    expect(card.top + card.height).toBe(3 + listRows + 3);
    for (let requestRow = 3; requestRow < 3 + listRows; requestRow += 1)
      expect(requestRow).toBeLessThan(card.top);
  }
});

test('颜色使用宿主语义键，序号和正文分别提供', () => {
  expect(SIDEBAR_COLORS).toEqual({ text: 'text', muted: 'inactive', rule: 'promptBorder' });
  const parts = catalogRowParts({ uuid: 'a', time: null, preview: '请求正文' }, 0, 10, false, 24);
  expect(parts.number).toBe('01');
  expect(parts.separator).toBe('  ');
  expect(parts.body.trimEnd()).toBe('请求正文');
  expect(textColumns(parts.marker + parts.number + parts.separator + parts.body)).toBe(24);
});

test('只有真正读取中才显示加载文案，未确认不冒充零请求', () => {
  const state = initialState();
  expect(emptyCatalogLabel({ ...state, phase: 'loading' })).toBe('正在读取请求…');
  expect(emptyCatalogLabel({ ...state, phase: 'unconfirmed' })).toBe('历史目录待核对');
  expect(emptyCatalogLabel({ ...state, phase: 'failed' })).toBe('历史目录读取失败');
  expect(scopeLabel({ ...state, phase: 'unconfirmed' }, 0, 0)).toBe('—');
  expect(directoryFeedback({ ...state, phase: 'unconfirmed', directoryStatus: '恢复检查点暂未找到 · 请重试' }))
    .toBe('恢复检查点暂未找到 · 请重试');
});

test('范围与可见区计数是目录信息，不是未读或检查点计数', () => {
  expect(scopeLabel(initialState(), 0, 0)).toBe('—');
  const state = { ...initialState(), verified: true, entries: Array.from({ length: 11 }, (_, i) => ({
    uuid: String(i), time: null, preview: '正文' })) };
  expect(scopeLabel(state, 0, 11)).toBe('11 条请求');
  expect(scopeLabel({ ...state, scope: 'compact:new' }, 1, 8)).toBe('压缩后 · 2–8 / 11');
  expect(scopeLabel({ ...initialState(), verified: true, phase: 'ready' }, 0, 0)).toBe('0 条请求');
  expect(viewportLabel(5, 12, 20)).toBe('6–12 / 20');
  expect(viewportLabel(0, 0, 0)).toBe('0 条');
});
