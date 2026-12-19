export type PaneWindow = {
  rows: number;
  headerRows: number;
  listRows: number;
  previewRows: number;
  controlsRows: number;
  statusRows: number;
  footerRows: number;
  footerTop: number;
  capacity: number;
  start: number;
  end: number;
};

function nonnegative(value: number): number {
  return Number.isSafeInteger(value) && value >= 0 ? value : 0;
}

function clamp(value: number, maximum: number): number {
  return Math.min(maximum, Math.max(0, value));
}

export function paneWindow(
  count: number, selectedIndex: number, storedStart: number | undefined, bodyRows: number, hasPreview = false,
): PaneWindow {
  const rows = nonnegative(bodyRows);
  const size = nonnegative(count);
  const controlsRows = rows >= 2 ? 1 : 0;
  const headerRows = rows >= 8 ? 2 : rows >= 4 ? 1 : 0;
  // 状态占用分隔线原来的一行，刷新和失败不移动列表或按钮。
  const statusRows = rows >= 5 ? 1 : 0;
  const footerRows = controlsRows + statusRows;
  const previewRows = hasPreview && rows >= 12 ? 3 : 0;
  const listRows = rows - headerRows - footerRows - previewRows;
  const capacity = listRows;
  const maximum = Math.max(0, size - capacity);
  const initial = selectedIndex >= 0 && selectedIndex < size
    ? Math.max(0, selectedIndex - capacity + 1) : 0;
  const preferred = storedStart !== undefined && Number.isSafeInteger(storedStart) ? storedStart : initial;
  const start = capacity === 0 ? 0 : clamp(preferred, maximum);
  return { rows, headerRows, listRows, previewRows, controlsRows, statusRows, footerRows,
    footerTop: headerRows + listRows + previewRows, capacity, start, end: Math.min(size, start + capacity) };
}

export function scrollWindow(window: PaneWindow, count: number, by: number): number {
  if (window.capacity === 0 || !Number.isFinite(by) || by === 0) return window.start;
  const step = Math.sign(by) * Math.ceil(Math.abs(by));
  return clamp(window.start + step, Math.max(0, nonnegative(count) - window.capacity));
}

export function revealSelection(window: PaneWindow, count: number, index: number): number {
  if (window.capacity === 0 || index < 0 || index >= count) return window.start;
  const start = index < window.start ? index
    : index >= window.end ? index - window.capacity + 1 : window.start;
  return clamp(start, Math.max(0, nonnegative(count) - window.capacity));
}
