/** Immutable version previews only. The live editor preview must never be cached. */
export class SnapshotCache {
  private readonly entries = new Map<string, ArrayBuffer>();
  private used = 0;

  constructor(private readonly limit = 32 * 1024 * 1024) {}

  get(id: string) {
    const bytes = this.entries.get(id);
    if (bytes) {
      this.entries.delete(id);
      this.entries.set(id, bytes);
    }
    return bytes;
  }

  put(id: string, bytes: ArrayBuffer) {
    if (this.entries.has(id) || bytes.byteLength > this.limit) return;
    while (this.used + bytes.byteLength > this.limit) {
      const [oldest, entry] = this.entries.entries().next().value!;
      this.entries.delete(oldest);
      this.used -= entry.byteLength;
    }
    this.entries.set(id, bytes);
    this.used += bytes.byteLength;
  }
}
