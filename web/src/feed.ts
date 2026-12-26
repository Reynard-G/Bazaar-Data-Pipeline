import type { Level, Market } from "./planner";

/** The parts of Hypixel's Bazaar response the page needs. Its "sell_summary" lists buy orders, and "buy_summary" sell offers. */
export interface Book {
  lastUpdated: number;
  products: Record<string, { sell_summary: Order[]; buy_summary: Order[]; quick_status: { sellMovingWeek?: number; buyMovingWeek?: number } }>;
}
interface Order {
  pricePerUnit: number;
  amount: number;
}
export interface Election {
  mayor?: { perks?: { name: string }[]; minister?: { perk?: { name: string } } | null };
}
type Column<Value> = Value[];
/** Current prices for every item, one column per value so that it compresses well. Prices are in tenths of a coin. */
export interface Feed {
  taken: number;
  taxTimes: number;
  ids: Column<string>;
  bids: Column<number | null>;
  asks: Column<number | null>;
  /** Instant sells and instant buys an hour. */
  sells: Column<number>;
  buys: Column<number>;
  /** Units at the top price, then the step to each next price and its units. */
  bidLevels: Column<number[]>;
  askLevels: Column<number[]>;
  /** Units within 1% of the top price. Null when nobody is ordering. */
  bidsNear: Column<Near>;
  asksNear: Column<Near>;
}
type Near = [units: number, mayHideMore: 0 | 1] | null;
/** What changes once a day: names, order limits, past prices and fill estimates. */
export interface Daily {
  names: Record<string, string>;
  npc: Record<string, number>;
  /** Items that take 256 units per order instead of 71,680. */
  unstackable: string[];
  dates: string[];
  history: Market["history"];
  asks: Market["asks"];
  fills: Market["fills"];
}

export const HYPIXEL = "https://api.hypixel.net/v2/";
export const LEAST_PACE = 50;
const ROWS = 8, SLOW_ROWS = 3, API_ROWS = 30, HOURS_IN_WEEK = 168, BIGGEST_ORDER = 71680, UNSTACKABLE_ORDER = 256;
/** Perks that change the sale tax, from gold's perk_effects seed. */
const TAX_PERKS: Record<string, number> = { "QUAD TAXES!!!": 4, "Economy Restoration": 2 };

export const taxTimesOf = ({ mayor }: Election) =>
  [...(mayor?.perks ?? []), mayor?.minister?.perk].reduce((times, perk) => times * (TAX_PERKS[perk?.name ?? ""] ?? 1), 1);

const tenths = (price: number) => Math.round(price * 10);
const pace = (week = 0) => Number((week / HOURS_IN_WEEK).toPrecision(3));
const inRange = (margin: number) => margin >= 0.02 && margin <= 0.3;
const isOfferFlip = (buy: number, sell: number, trades: number) => trades >= LEAST_PACE && inRange((sell * 0.9875) / buy - 1);

/** The best levels: enough to show, and enough to fill `units`. */
function cut(orders: Order[], rows: number, units: number) {
  const levels: number[] = [];
  let total = 0;
  for (const [index, { pricePerUnit, amount }] of orders.entries()) {
    if (index >= rows && total >= units) break;
    if (index) levels.push(Math.abs(tenths(pricePerUnit) - tenths(orders[index - 1]!.pricePerUnit)));
    levels.push(amount);
    total += amount;
  }
  return levels;
}
function near(orders: Order[]): Near {
  const inside = orders.filter((order) => Math.abs(order.pricePerUnit / orders[0]!.pricePerUnit - 1) <= 0.01);
  return orders.length ? [inside.reduce((units, order) => units + order.amount, 0), inside.length >= API_ROWS ? 1 : 0] : null;
}

/** Cuts Hypixel's response down to what the page reads. Covers every item, so nobody has to say which ones they hold. */
export function trim({ lastUpdated, products }: Book, taxTimes: number): Feed {
  const feed: Feed = { taken: lastUpdated, taxTimes, ids: [], bids: [], asks: [], sells: [], buys: [], bidLevels: [], askLevels: [], bidsNear: [], asksNear: [] };
  for (const id of Object.keys(products).sort()) {
    const { sell_summary: bids, buy_summary: asks, quick_status } = products[id]!, bid = bids[0]?.pricePerUnit, ask = asks[0]?.pricePerUnit;
    const sells = pace(quick_status.sellMovingWeek), buys = pace(quick_status.buyMovingWeek), rows = sells >= LEAST_PACE ? ROWS : SLOW_ROWS;
    // A full order is 5% of a day's trades. Its buyer may want to sell all of it to the listed buy orders.
    const fullOrder = Math.min(BIGGEST_ORDER, Math.max(sells, buys) * 24 * 0.05);
    feed.ids.push(id);
    feed.bids.push(bid === undefined ? null : tenths(bid));
    feed.asks.push(ask === undefined ? null : tenths(ask));
    feed.sells.push(sells);
    feed.buys.push(buys);
    feed.bidLevels.push(cut(bids, rows, fullOrder));
    feed.askLevels.push(cut(asks, rows, 0));
    feed.bidsNear.push(near(bids));
    feed.asksNear.push(near(asks));
  }
  // Hypixel's first response after a restart has every weekly total at 0, which would empty the page.
  if (!feed.sells.some(Boolean)) throw new Error("No trades in Hypixel's response");
  return feed;
}

function levels(top: number | null, packed: number[], direction: 1 | -1): Level[] {
  if (top === null) return [];
  const list: Level[] = [[top / 10, packed[0]!]];
  for (let at = 1, price = top; at < packed.length; at += 2) list.push([(price += direction * packed[at]!) / 10, packed[at + 1]!]);
  return list;
}
const nameFrom = (id: string) => id.toLowerCase().replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());

/** The market as the planner reads it. Without the daily file there are no past prices, so it suggests nothing. */
export function toMarket(feed: Feed, daily: Daily | null, averages: Market["fills"]): Market {
  const market: Market = {
    taken: feed.taken, taxTimes: feed.taxTimes, kept: 1, dates: daily?.dates ?? [], history: daily?.history ?? {}, asks: daily?.asks ?? {}, fills: daily?.fills ?? averages,
    flips: [], book: {}, near: {},
  };
  const unstackable = new Set(daily?.unstackable);
  feed.ids.forEach((id, at) => {
    const bids = levels(feed.bids[at]!, feed.bidLevels[at]!, -1), asks = levels(feed.asks[at]!, feed.askLevels[at]!, 1);
    market.book[id] = [bids, asks];
    market.near![id] = [feed.bidsNear[at]!, feed.asksNear[at]!];
    if (!bids.length) return;
    const sells = feed.sells[at]!, buys = feed.buys[at]!, buy = (feed.bids[at]! + 1) / 10, npc = daily?.npc[id];
    const quote = { id, name: daily?.names[id] ?? nameFrom(id), buy, sells, buys, cap: unstackable.has(id) || id.startsWith("ENCHANTMENT_") ? UNSTACKABLE_ORDER : BIGGEST_ORDER, net: 0, margin: 0 };
    const sell = asks.length ? (feed.asks[at]! - 1) / 10 : 0;
    if (sell && isOfferFlip(buy, sell, Math.min(sells, buys))) market.flips.push({ ...quote, exit: "offer", sell });
    if (npc && sells >= LEAST_PACE && inRange(npc / buy - 1)) market.flips.push({ ...quote, exit: "npc", sell: npc });
  });
  return market;
}
