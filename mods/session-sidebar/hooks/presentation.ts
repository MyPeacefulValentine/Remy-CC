import { tr, requestCount } from './i18n';
import type { Entry, SidebarState } from '../types';
import { textColumns, truncateCells } from './catalog';

export const PANE_COLUMNS = 54;

// 文字与边界跟随宿主主题；背景由宿主绘制。
export const SIDEBAR_COLORS = {
  text: 'text', muted: 'inactive', rule: 'promptBorder',
} as const;

// 热重载保留旧目录。行首包装已被截断时，闭合标签可能在预览范围外。
export function displayEntry(entry: Entry): Entry {
  const text = entry.preview.trimStart();
  if (!text.startsWith('<pasted_content ')) return entry;
  const opening = /^<pasted_content id="([0-9a-fA-F]{4})">\s*/.exec(text);
  if (!opening) return entry;
  const body = text.slice(opening[0].length);
  const closing = /<[/\\]pasted_content(?: id="([0-9a-fA-F]{4})")?>/.exec(body);
  if (!closing && !/(?:…|\.\.\.)$/.test(body)) return entry;
  if (closing?.[1] && closing[1] !== opening[1]) return entry;
  const preview = closing
    ? `${body.slice(0, closing.index).trimEnd()} ${body.slice(closing.index + closing[0].length).trimStart()}`.trim()
    : body;
  return { ...entry, preview };
}

export function requestScope(index: number): string {
  return `request-${index}`;
}

export function previewReveal(index: number): { scope: string; display: 'flex' } {
  return { scope: requestScope(index), display: 'flex' };
}

export function previewPlacement(headerRows: number, listRows: number, previewRows: number): { top: number; height: number } | null {
  if (previewRows < 3) return null;
  return { top: headerRows + listRows, height: previewRows };
}

export function canRetryDirectory(state: SidebarState): boolean {
  return state.opened && !state.pending && (state.phase === 'failed' || state.phase === 'unconfirmed');
}

export function directoryFeedback(state: SidebarState): string {
  if (state.phase === 'failed') return tr(`读取失败：${state.directoryStatus}`, `Read failed: ${state.directoryStatus}`);
  if (state.phase === 'unconfirmed') return state.directoryStatus;
  if (state.status) return state.status;
  if (state.pending) return tr('正在跳转…', 'Jumping…');
  if (state.phase === 'loading') return tr('正在更新目录…', 'Refreshing…');
  if (!state.verified) return tr('打开后读取当前会话', 'Open to read this session');
  return state.entries.length ? tr('点击定位 · 滚轮浏览', 'Click to jump · Scroll to browse') : tr('当前范围没有请求', 'No requests in this scope');
}

export function emptyCatalogLabel(state: SidebarState): string {
  if (state.phase === 'loading') return tr('正在读取请求…', 'Reading requests…');
  if (state.phase === 'failed') return tr('历史目录读取失败', 'Could not read history');
  if (state.phase === 'unconfirmed') return tr('历史目录待核对', 'History unverified');
  if (state.verified) return tr('当前范围没有请求', 'No requests in this scope');
  return tr('打开导航后读取请求', 'Open to read requests');
}

export function scopeLabel(state: SidebarState, start: number, end: number): string {
  const scope = state.scope?.startsWith('compact:') ? tr('压缩后 · ', 'After compact · ') : '';
  if (!state.verified && !state.entries.length) return '—';
  const count = state.entries.length;
  const range = start === 0 && end === count ? requestCount(count) : viewportLabel(start, end, count);
  return `${scope}${range}${state.verified ? '' : tr(' · 待核对', ' · Unverified')}`;
}

function labelWidth(count: number): number {
  return Math.max(2, String(count).length);
}

// 整个目录共用预览预算，不能随当前窗口里长条目的进出改变滚动步长。
export function needsPreview(entry: Entry, count: number, columns: number): boolean {
  const available = columns - 4 - labelWidth(count);
  return columns >= 20 && entry.preview.length * 2 > available && textColumns(entry.preview) > available;
}

export function catalogRowParts(entry: Entry, index: number, count: number, selected: boolean, columns: number) {
  const marker = selected ? '▎ ' : '  ';
  const number = String(index + 1).padStart(labelWidth(count), '0');
  const separator = '  ';
  const available = columns - textColumns(marker + number + separator);
  if (available < 4)
    return { marker: '', number: '', separator: '', body: truncateCells(entry.preview, columns) };
  const text = truncateCells(entry.preview, available);
  const body = text + ' '.repeat(Math.max(0, available - textColumns(text)));
  return { marker, number, separator, body };
}

export function catalogRow(entry: Entry, index: number, count: number, selected: boolean, columns: number): string {
  const parts = catalogRowParts(entry, index, count, selected, columns);
  return parts.marker + parts.number + parts.separator + parts.body;
}

export function viewportLabel(start: number, end: number, count: number): string {
  return count ? `${start + 1}–${end} / ${count}` : tr('0 条', '0');
}
