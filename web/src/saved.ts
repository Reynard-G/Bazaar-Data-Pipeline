import { WAYS, type Approach, type Holding, type PlacedOrder, type Sale, type Trip } from "./planner";

/** Raise this when the shape below changes. Saves with another number are then kept aside instead of read. */
export const SAVE_VERSION = 1;
export interface Saved {
  version: number;
  /** When the prices behind the saved plan were taken. Null when that plan can't be brought back. */
  taken: number | null;
  trip: Partial<Trip>;
  usualOnly: boolean;
  flipperLevel: number;
  approach: Approach | null;
  skipped: string[];
  placed: PlacedOrder[];
  pinned: PlacedOrder[];
  checkedPrices: [string, number][];
  checkedUnits: [string, number][];
  holdings: Holding[];
  sales: Sale[];
}

// `kept` isn't here because saves made before December 23 lack it. `atTax` fills it in.
const ORDER_NUMBERS: (keyof PlacedOrder)[] = ["buy", "sells", "buys", "sell", "net", "margin", "units", "cost", "minimumMargin", "usualMargin", "listed", "nothing", "everything", "bought", "sold", "profit", "placedAt"];
const isNumber = Number.isFinite, isNumberOrNull = (value: unknown) => value === null || isNumber(value);
const isOrder = (order: any) => typeof order?.id === "string" && typeof order.name === "string" && ["npc", "offer"].includes(order.exit) && ORDER_NUMBERS.every((key) => isNumber(order[key]));
const isHolding = (holding: any) => typeof holding?.key === "string" && isOrder(holding.order) && isNumber(holding.units) && holding.way in WAYS && isNumberOrNull(holding.asking) && isNumberOrNull(holding.listedAt);
const isSale = (sale: any) => isHolding(sale?.holding) && sale.way in WAYS && [sale.units, sale.price, sale.each, sale.soldAt].every(isNumber);

/** Reads what it can. `saved` is null when that is nothing, and `isComplete` is false when any orders or sales are left out. */
export function readSave(text: string): { saved: Saved | null; isComplete: boolean } {
  let raw: any = null;
  try {
    raw = JSON.parse(text);
  } catch {
    // Handled below, like a save from another version.
  }
  if (raw?.version !== SAVE_VERSION) return { saved: null, isComplete: false };

  const list = (entries: unknown): any[] => (Array.isArray(entries) ? entries : []);
  // Saves with a trip length are from when the filter was off by default, so their "off" wasn't a choice.
  const { hours: oldTripLength, ...trip } = raw.trip ?? {};
  const placed = list(raw.placed).filter(isOrder), pinned = list(raw.pinned).filter(isOrder);
  // Saves made before the page tracked selling have no holdings or sales.
  const holdings = list(raw.holdings).filter(isHolding), sales = list(raw.sales).filter(isSale);
  const isComplete = placed.length === raw.placed?.length && holdings.length === (raw.holdings ?? []).length && sales.length === (raw.sales ?? []).length;
  return {
    isComplete,
    saved: {
      version: SAVE_VERSION, placed, pinned, holdings, sales,
      taken: isComplete && pinned.length === raw.pinned?.length ? (raw.taken ?? null) : null,
      trip: Object.fromEntries(Object.entries(trip).filter(([, value]) => isNumber(value))),
      usualOnly: raw.usualOnly !== false || oldTripLength !== undefined, flipperLevel: raw.flipperLevel ?? 1, approach: raw.approach ?? null,
      skipped: list(raw.skipped), checkedPrices: list(raw.checkedPrices), checkedUnits: list(raw.checkedUnits),
    },
  };
}
