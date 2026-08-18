export const SLOT_ORDER = [
  "QB",
  "RB",
  "WR",
  "TE",
  "FLEX",
  "SUPERFLEX",
  "SUPER_FLEX",
  "SF",
  "Q/W/R/T",
  "DEF",
  "DST",
  "D/ST",
  "K",
  "BN",
  "BENCH",
  "IR",
  "TAXI",
  "RESERVE",
];

export function slotRank(slot: string): number {
  const key = slot.toUpperCase();
  const idx = SLOT_ORDER.indexOf(key);
  return idx === -1 ? SLOT_ORDER.indexOf("FLEX") : idx;
}

export function sortSlots<T>(entries: Array<[string, T]>): Array<[string, T]> {
  return [...entries].sort((a, b) => slotRank(a[0]) - slotRank(b[0]));
}

export function sortBySlot<T extends { slot: string }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => slotRank(a.slot) - slotRank(b.slot));
}
