export type VisibleRange = { first: number; last: number; of: number };

/** 局部边缘观测不是原子视口；只接受唯一被顶部截断的有效链消息。 */
export class ReadingCapture {
  private rows = new Map<string, VisibleRange>();
  clear(): void { this.rows.clear(); }
  observe(id: string, range: VisibleRange | null | undefined): void {
    if (!range || !Number.isSafeInteger(range.first) || range.first < 0
        || !Number.isSafeInteger(range.last) || range.last < range.first
        || !Number.isSafeInteger(range.of) || range.of <= range.last) {
      this.rows.delete(id);
      return;
    }
    this.rows.set(id, { ...range });
    if (this.rows.size > 128) this.clear();
  }
  original(members: readonly string[]): string | null {
    const clipped = [...this.rows.entries()].filter(([, range]) => range.first > 0);
    if (clipped.length !== 1) return null;
    const id = clipped[0]![0];
    return members.includes(id) ? id : null;
  }
}
