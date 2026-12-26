export type Exit = "npc" | "offer";
export type Approach = "steady" | "npc" | "profit";
export type Group = "buy" | "next" | "avoid";
export type Level = [price: number, units: number];
type Near = [units: number, mayHideMore: 0 | 1];

interface Quote {
  id: string;
  name: string;
  buy: number;
  sells: number;
  buys: number;
  cap: number;
  exit: Exit;
  sell: number;
  net: number;
  margin: number;
}
interface Fill {
  nothing: number[];
  everything: number[];
  share: number[];
}
type Legs = Record<"buy" | "sell" | "npc", Fill>;
export interface Market {
  taken: number;
  dates: string[];
  flips: Quote[];
  history: Record<string, (number | null)[]>;
  asks: Record<string, (number | null)[]>;
  book: Record<string, [buyOrders: Level[], sellOffers: Level[]]>;
  /** Units within 1% of the top price on each side, when `book` leaves out some levels. */
  near?: Record<string, [buyOrders: Near | null, sellOffers: Near | null]>;
  /** How many times the normal sale tax the mayor charges. Derpy makes it 4. */
  taxTimes: number;
  /** The share of a sale left after tax, set by `taxed`. */
  kept: number;
  /** How past orders at 5% of trades filled, by the hours they were up. `npc` is the buy order of an NPC flip. */
  fills: { first_day: string; last_day: string; hours: number[]; averages: Legs; items: Record<string, Partial<Legs>> };
}
export interface Trip {
  /** Millions of coins. */
  coins: number;
  slots: number;
}
interface ExitTerms {
  exit: Exit;
  sell: number;
  net: number;
  /** The share of a Bazaar sale left after tax. */
  kept: number;
  margin: number;
  units: number;
  minimumMargin: number;
  /** The margin on a typical day last month. */
  usualMargin: number;
  fall: number | null;
  /** The buy price on the page, 0.1 above the top buy order. The fill estimates only cover orders that start there. */
  listed: number;
  /** Chances that the buy order gets none or all of its units, and the average shares it buys and then sells. */
  nothing: number;
  everything: number;
  bought: number;
  sold: number;
  /** Units bought on average. Null when the price is below the listed one. */
  likely: number | null;
  /** Average profit if prices hold. Null when the price is below the listed one. */
  expected: number | null;
  /** Profit if every unit fills and sells. */
  profit: number;
  /** The same after a price drop. Null when there is too little history to say. */
  low: number | null;
}
interface Item {
  id: string;
  name: string;
  buy: number;
  sells: number;
  buys: number;
  /** Undefined when there are no old prices to compare with. */
  move?: { span: string; by: number } | null;
  exits: ExitTerms[];
}
export interface Flip extends Item, ExitTerms {
  cost: number;
  group: Group;
  why: string;
}
/** An order the player has placed. It keeps the price they paid, whatever the market does next. */
export interface PlacedOrder extends Flip {
  placedAt: number;
}
/** "now" sells at once to the buy orders already listed. */
export type Way = Exit | "now";
export const WAYS: Record<Way, string> = { offer: "New sell offer", npc: "NPC", now: "Buy orders, right now" };
/** Units the player has claimed and still has to sell. */
export interface Holding {
  /** One item can be held twice, at different prices. */
  key: string;
  order: PlacedOrder;
  units: number;
  way: Way;
  /** The sell-offer price the player typed or listed at. Null follows the market. */
  asking: number | null;
  listedAt: number | null;
  /** Whether it was the lowest offer when listed. The estimates cover those, including any undercut later. */
  startedLowest?: boolean;
}
export interface Sale {
  holding: Holding;
  units: number;
  way: Way;
  price: number;
  /** What each unit sold for, after tax. */
  each: number;
  soldAt: number;
  /** Made before the current trip, so left out of its profit. */
  earlier?: boolean;
}
export interface Route {
  way: Way;
  price: number;
  /** What each unit brings in after tax. */
  each: number;
  /** Units that can go this way, which is fewer than held when the NPC limit or the buy orders run out. */
  units: number;
  nothing: number;
  everything: number;
  sold: number;
  /** Average profit if prices hold. Null when it starts behind other offers. */
  expected: number | null;
  /** Profit if every unit sells. */
  profit: number;
}
export interface Plan {
  approach: Approach;
  chosen: Flip[];
  rest: Flip[];
  cost: number;
  expected: number;
  profit: number;
  low: number;
  npcSales: number;
}
export interface Day {
  time: number;
  buy: number;
  ask: number | null;
  margin: number | null;
  now?: boolean;
}

export const NPC_LIMIT = 500e6;
export const NPC_LIMIT_USED = "Daily NPC limit used up";
/** The most the game lets a player have on sell offers at once, in coins. */
export const OFFER_LIMIT = 1e9;
export const saleTax = (level: number, taxTimes: number) => (0.0125 - 0.00125 * level) * taxTimes;
/** The market with prices after tax, for a player's Bazaar Flipper level (0 to 2). */
export function taxed(market: Market, level: number): Market {
  const kept = 1 - saleTax(level, market.taxTimes);
  return {
    ...market, kept,
    flips: market.flips.map((quote) => {
      const net = quote.exit === "npc" ? quote.sell : quote.sell * kept;
      return { ...quote, net, margin: net / quote.buy - 1 };
    }),
  };
}
const DAY = 864e5;
/** The largest order as a share of the trades while it's up. The fill estimates are for orders of this size. */
const TRADE_SHARE = 0.05;
/** How long every order is meant to be left up. In replays, orders of this size did as well when the player came back sooner. */
const HOURS_UP = 24;
const MINIMUM_MARGIN: Record<Exit, number> = { npc: 0.02, offer: 0.03 };
/** The fewest trades an hour, bought or sold, for a sell offer. */
const LEAST_TRADES = 500;

export const quantile = (list: number[], share: number) =>
  [...list].sort((a, b) => a - b)[Math.floor(share * (list.length - 1))] ?? 0;
const sum = (list: Flip[], key: "cost" | "expected" | "profit" | "low") => list.reduce((total, flip) => total + (flip[key] ?? 0), 0);

/** The larger of the two-week and one-month moves in the top buy order, if it is at least 20%. Undefined when neither can be checked. */
function recentMove(market: Market, id: string, price: number) {
  const moves = [["two weeks", 14], ["a month", 30]].map(([span, days]) => {
    // The last noon price that is at least this old, or up to three days older when noons are missing.
    const day = new Date(market.taken - (Number(days) + 0.5) * DAY).toISOString().slice(0, 10), at = market.dates.indexOf(day);
    const past = at < 0 ? null : market.history[id]?.slice(Math.max(0, at - 3), at + 1).findLast((noon) => noon);
    return { span: String(span), by: past ? price / past - 1 : null };
  }).filter((move): move is { span: string; by: number } => move.by !== null);
  if (!moves.length) return undefined;
  return moves.filter((move) => Math.abs(move.by) >= 0.2).sort((a, b) => Math.abs(b.by) - Math.abs(a.by))[0] ?? null;
}

/** How far the sell-offer price falls in a day one time in ten, from the last 60 noon prices. */
function usualDrop(market: Market, id: string) {
  const asks = market.asks[id] ?? [];
  const moves: number[] = [];
  for (let day = Math.max(1, asks.length - 60); day < asks.length; day++) {
    const now = asks[day], before = asks[day - 1];
    if (now && before) moves.push(now / before - 1);
  }
  return moves.length < 20 ? null : Math.min(0, quantile(moves, 0.1));
}

export function dailyMargins(market: Market, id: string, exit: Exit, sell: number) {
  return market.dates.map((_, day) => {
    const buy = market.history[id]?.[day], ask = market.asks[id]?.[day];
    if (!buy) return null;
    if (exit === "npc") return sell / buy - 1;
    return ask ? (ask * market.kept) / buy - 1 : null;
  });
}

export const usualMargin = (market: Market, id: string, exit: Exit, sell: number) =>
  quantile(dailyMargins(market, id, exit, sell).slice(-30).filter((margin) => margin !== null), 0.5);
export const isUnusuallyHigh = (margin: number, usual: number) => margin > usual * 1.5;

/** A price that left its usual level since yesterday, where flips like it went on to earn more or less than others. */
export function unusualPrice(market: Market, { id, exit }: Pick<Flip, "id" | "exit">) {
  const side = exit === "npc" ? "buy" : "sell", noons = (side === "buy" ? market.history : market.asks)[id];
  const yesterday = market.dates.indexOf(new Date(market.taken - DAY).toISOString().slice(0, 10));
  const past = (noons?.slice(Math.max(0, yesterday - 13), yesterday + 1) ?? []).filter((noon) => noon !== null);
  const now = market.book[id]?.[side === "buy" ? 0 : 1][0]?.[0], before = noons?.[yesterday];
  if (!now || !before || past.length < 10) return null;
  const usual = quantile(past, 0.5), by = now / usual - 1, sign = Math.sign(by);
  if (Math.abs(by) < 0.15 || sign * (before / usual - 1) >= 0.075 || (side === "buy" && by > 0)) return null;
  return { side, by, warn: side === "buy" || by > 0 } as const;
}

export function days(market: Market, flip: Flip, range: number): Day[] {
  const margins = dailyMargins(market, flip.id, flip.exit, flip.sell);
  const list: Day[] = [];
  market.dates.forEach((date, index) => {
    const time = Date.parse(`${date}T12:00Z`), buy = market.history[flip.id]?.[index];
    if (buy && time >= market.taken - range * DAY)
      list.push({ time, buy, ask: market.asks[flip.id]?.[index] ?? null, margin: margins[index] ?? null });
  });
  const [bids, asks] = market.book[flip.id] ?? [[], []];
  list.push({ time: market.taken, buy: bids[0]?.[0] ?? flip.buy, ask: asks[0]?.[0] ?? null, margin: flip.margin, now: true });
  return list;
}

/** A later market before tax, for previewing how the page reacts. Moves are [buy orders, sell offers] ratios. */
export function movedMarket(market: Market, moves: Record<string, number[]>, minutes: number): Market {
  const shift = (value: number, ratio = 1) => Math.round(value * ratio * 10) / 10;
  return {
    ...market,
    taken: market.taken + minutes * 6e4,
    book: Object.fromEntries(Object.entries(market.book).map(([id, sides]) => [id, sides.map((levels, side) => levels.map(([at, units]) => [shift(at, moves[id]?.[side]), units]))])) as Market["book"],
    flips: market.flips.map((quote) => {
      const buy = shift(quote.buy, moves[quote.id]?.[0]), sell = quote.exit === "npc" ? quote.sell : shift(quote.sell, moves[quote.id]?.[1]);
      return { ...quote, buy, sell };
    }),
  };
}

type Terms = Pick<ExitTerms, "units" | "net" | "kept" | "fall" | "listed" | "bought" | "sold">;
/** What an order makes at a buy price. Unsold units go to the top buy order, taken as 0.1 below that price. */
function outcomes({ units, net, kept, fall, listed, bought, sold }: Terms, buy: number) {
  const likely = buy < listed ? null : units * bought;
  return {
    likely,
    expected: likely === null ? null : likely * (sold * net + (1 - sold) * (buy - 0.1) * kept - buy),
    profit: units * (net - buy),
    low: fall === null ? null : units * (net * (1 + fall) - buy),
  };
}

/** The estimate for one leg of a flip, from the item's own record where there is one. */
const estimate = ({ fills }: Market, id: string, leg: keyof Legs, key: keyof Fill) =>
  (fills.items[id]?.[leg] ?? fills.averages[leg])[key][fills.hours.indexOf(HOURS_UP)]!;

export function findItems(market: Market, trip: Trip): Item[] {
  const items = new Map<string, Item>();
  for (const quote of market.flips) {
    const pace = quote.exit === "npc" ? quote.sells : Math.min(quote.sells, quote.buys);
    const room = (quote.exit === "npc" ? NPC_LIMIT : OFFER_LIMIT) / quote.sell;
    const units = Math.floor(Math.min(pace * HOURS_UP * TRADE_SHARE, quote.cap, (trip.coins * 1e6) / quote.buy, room));
    if (units < 1) continue;
    const fall = quote.exit === "npc" ? 0 : usualDrop(market, quote.id);
    const { id, name, buy, sells, buys, exit, sell, net, margin } = quote;
    const item = items.get(id) ?? { id, name, buy, sells, buys, move: recentMove(market, id, buy), exits: [] };
    const fill = (leg: keyof Legs, key: keyof Fill) => estimate(market, id, leg, key);
    const order = exit === "npc" ? "npc" : "buy";
    const terms = {
      units, net, kept: market.kept, fall, listed: buy, bought: fill(order, "share"),
      // The sell offer gets as long as the buy order.
      sold: exit === "npc" ? 1 : fill("sell", "share"),
    };
    item.exits.push({
      exit, sell, margin, minimumMargin: MINIMUM_MARGIN[exit], usualMargin: usualMargin(market, id, exit, sell), nothing: fill(order, "nothing"), everything: fill(order, "everything"), ...terms, ...outcomes(terms, buy),
    });
    items.set(id, item);
  }
  return [...items.values()];
}

export const buyReason = (flip: Flip) => (flip.exit === "npc" ? "NPC sale" : (flip.low ?? 0) > 0 ? "Sell offer" : "Loses if prices drop");

/** The same order at another buy price, such as the one the player sees in game. */
export function atPrice<Order extends Flip>(flip: Order, buy: number): Order {
  return { ...flip, buy, cost: flip.units * buy, margin: flip.net / buy - 1, ...outcomes(flip, buy) };
}

/** What placed orders and unsold items leave for more orders. Each exit is in coins of sales. */
export function roomLeft(trip: Trip, held: Held, placed: Flip[]) {
  const sales = (exit: Exit) => placed.reduce((total, flip) => total + (flip.exit === exit ? flip.units * flip.sell : 0), 0);
  return {
    slots: trip.slots - held.slots - placed.length,
    coins: trip.coins * 1e6 - held.coins - sum(placed, "cost"),
    npc: NPC_LIMIT - held.npcSales - sales("npc"),
    offer: OFFER_LIMIT - held.offers - sales("offer"),
  };
}
/** The most units of this order that fit in what is left. */
export const unitsThatFit = (flip: Flip, room: ReturnType<typeof roomLeft>) => Math.floor(Math.min(flip.units, room.coins / flip.buy, room[flip.exit] / flip.sell));

/** The same order after a tax change. Tax is charged on the sale, so it reaches orders placed before it. */
export const atTax = <Order extends Flip>(flip: Order, kept: number): Order =>
  atPrice({ ...flip, kept, net: flip.exit === "npc" ? flip.sell : flip.sell * kept }, flip.buy);

/** The highest buy price at which the planner would still pick this flip. */
export function highestBuy(flip: Flip, approach: Approach) {
  const afterDrop = approach === "profit" ? Infinity : flip.net * (1 + (flip.fall ?? 0));
  const unsold = (1 - flip.sold) * flip.kept, breakEven = (flip.sold * flip.net - unsold * 0.1) / (1 - unsold);
  return Math.floor(Math.min(flip.net / (1 + flip.minimumMargin), afterDrop, breakEven) * 10) / 10;
}

export const lowestOffer = (market: Market, id: string) => market.book[id]?.[1][0]?.[0] ?? null;
/** One step under the lowest sell offer, or null when nobody is selling. */
export function firstOffer(market: Market, id: string) {
  const lowest = lowestOffer(market, id);
  return lowest && Math.round(lowest * 10 - 1) / 10;
}
export const npcPrice = (market: Market, order: Flip) =>
  market.flips.find((quote) => quote.id === order.id && quote.exit === "npc")?.sell ?? order.exits.find((sale) => sale.exit === "npc")?.sell ?? null;

/** Every way to sell what the player holds, and what each would make on the price they paid. */
export function waysToSell(market: Market, { order, units, asking, listedAt, startedLowest }: Holding, npcLeft: number): Route[] {
  const { id, buy: paid } = order, routes: Route[] = [];
  const certain = (way: Way, price: number, each: number, most: number) => {
    const sellable = Math.min(units, most), profit = sellable * (each - paid);
    routes.push({ way, price, each, units: sellable, nothing: 0, everything: 1, sold: 1, expected: profit, profit });
  };
  let left = units, taken = 0;
  const [bids, asks] = market.book[id] ?? [[], []];
  for (const [at, wanted] of bids) {
    taken += Math.min(left, wanted) * at;
    left -= Math.min(left, wanted);
  }

  const offer = asking ?? firstOffer(market, id), npc = npcPrice(market, order);
  if (offer) {
    const each = offer * market.kept, sold = estimate(market, id, "sell", "share"), leftover = (bids[0]?.[0] ?? 0) * market.kept;
    const isFirst = id in market.book && (listedAt === null ? offer < (asks[0]?.[0] ?? Infinity) : startedLowest);
    routes.push({
      way: "offer", price: offer, each, units, sold, nothing: estimate(market, id, "sell", "nothing"), everything: estimate(market, id, "sell", "everything"),
      expected: isFirst ? units * (sold * each + (1 - sold) * leftover - paid) : null, profit: units * (each - paid),
    });
  }
  if (npc) certain("npc", npc, npc, Math.max(0, Math.floor(npcLeft / npc)));
  if (units > left) certain("now", taken / (units - left), (taken / (units - left)) * market.kept, units - left);
  return routes;
}

const RANKED_BY = { steady: "low", npc: "expected", profit: "expected" } as const;
interface Choices {
  skipped?: ReadonlySet<string>;
  placed?: ReadonlyMap<string, PlacedOrder>;
  /** Leave out sell offers whose margin is well above the item's usual one. NPC prices are fixed, so those stay. */
  usualOnly?: boolean;
  /** What unsold items already use up. */
  held?: Held;
}
export interface Held {
  slots: number;
  coins: number;
  npcSales: number;
  /** Coins of items on sell offers, or waiting to be listed. */
  offers: number;
}
export function makePlan(approach: Approach, items: Item[], trip: Trip, { skipped = new Set(), placed = new Map(), usualOnly = false, held = { slots: 0, coins: 0, npcSales: 0, offers: 0 } }: Choices = {}): Plan {
  const key = RANKED_BY[approach];
  const score = (sale: ExitTerms) => sale[key] ?? -Infinity;
  const ready: Flip[] = [], left: Flip[] = [];
  for (const item of items) {
    if (placed.has(item.id)) continue;
    const ruledOut = (sale: ExitTerms) =>
      sale.exit === "npc" ? null
      : approach === "npc" ? "No profit at an NPC"
      : Math.min(item.sells, item.buys) < LEAST_TRADES ? `Under ${LEAST_TRADES} trades an hour`
      : usualOnly && isUnusuallyHigh(sale.margin, sale.usualMargin) ? "Unusually high margin"
      : null;
    const allowed = item.exits.filter((sale) => !ruledOut(sale));
    const sale = [...(allowed.length ? allowed : item.exits)].sort((a, b) => score(b) - score(a))[0];
    if (!sale) continue;
    const flip: Flip = { ...item, ...sale, cost: sale.units * item.buy, group: "next", why: "" };
    const leave = (group: Group, why: string) => left.push({ ...flip, group, why });
    if (skipped.has(item.id)) leave("next", "You skipped this");
    else if (sale.exit === "offer" && item.move) leave("avoid", moved(item.move));
    else if (sale.low === null || (sale.exit === "offer" && item.move === undefined)) leave("avoid", "Not enough price history");
    else if (sale.exit === "offer" && sale.low <= 0 && approach !== "profit") leave("avoid", "Loses if prices drop");
    else if (!allowed.length) leave("next", ruledOut(sale)!);
    else if (sale.margin < sale.minimumMargin) leave("next", `Margin under ${100 * sale.minimumMargin}%`);
    else if (sale.expected !== null && sale.expected <= 0) leave("next", "Too few would sell");
    else ready.push(flip);
  }
  // Placed orders count here too, or the cutoff would fall as the player works through the plan.
  const floor = 0.04 * Math.max(0, ...[...ready, ...placed.values()].map(score));

  const fill = (rank: (flip: Flip) => number) => {
    // Placed orders already hold their coins, slots and NPC allowance.
    const chosen: Flip[] = [...placed.values()], rest: Flip[] = [];
    const room = roomLeft(trip, held, chosen);
    for (const flip of [...ready].sort((a, b) => rank(b) - rank(a))) {
      const affordable = Math.floor(room.coins / flip.buy), units = unitsThatFit(flip, room);
      const why =
        score(flip) < floor ? "Makes very little"
        : chosen.length + held.slots >= trip.slots ? "No order slot left"
        : units < Math.max(1, flip.units * 0.25) ? (units === affordable ? "Not enough coins left" : flip.exit === "npc" ? NPC_LIMIT_USED : "1B sell offer limit used up")
        : null;
      if (why) {
        rest.push({ ...flip, why });
        continue;
      }
      room.coins -= units * flip.buy;
      room[flip.exit] -= units * flip.sell;
      chosen.push({ ...atPrice({ ...flip, units }, flip.buy), group: "buy", why: buyReason(flip) });
    }
    return { chosen, rest, npcSales: NPC_LIMIT - room.npc };
  };
  // shortcut: tries a few greedy orders, from most profit per coin to most profit per slot, and keeps the best. Use a solver if it leaves much behind
  const ranks = [(flip: Flip) => score(flip) / flip.cost, ...[0, 0.01, 0.02, 0.04, 0.07, 0.1].map((toll) => (flip: Flip) => score(flip) - toll * flip.cost)];
  const { chosen, rest, npcSales } = ranks.map(fill).reduce((a, b) => (sum(b.chosen, key) > sum(a.chosen, key) ? b : a));
  const mostFirst = (list: Flip[]) => list.sort((a, b) => (b.expected ?? 0) - (a.expected ?? 0));
  return withTotals({ approach, chosen: mostFirst(chosen), npcSales, rest: mostFirst([...rest, ...left]) });
}
export const withTotals = (plan: Omit<Plan, "cost" | "expected" | "profit" | "low">): Plan => ({
  ...plan, cost: sum(plan.chosen, "cost"), expected: sum(plan.chosen, "expected"), profit: sum(plan.chosen, "profit"), low: sum(plan.chosen, "low"),
});

export const price = (value: number) =>
  value >= 1e7 ? `${(value / 1e6).toFixed(3)}M` : value.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
export const whole = (value: number) => Math.round(value).toLocaleString("en-US");
/** Two significant digits, since an average can't promise more. */
export const about = (units: number | null) => (units === null ? "unknown" : whole(Number(units.toPrecision(2))));
export function short(value: number) {
  const size = Math.abs(value);
  const text = size >= 1e9 ? `${(size / 1e9).toFixed(2)}B` : size >= 1e6 ? `${(size / 1e6).toFixed(1)}M` : size >= 1e3 ? `${(size / 1e3).toFixed(1)}K` : whole(size);
  return (value < 0 ? "−" : "") + text;
}
export const gain = (value: number | null) => (value === null ? "unknown" : (value > 0 ? "+" : "") + short(value));
export const percent = (value: number) => `${(100 * value).toFixed(1).replace("-", "−")}%`;
export const wholePercent = (value: number) => `${Math.round(100 * value)}%`;
export const monthDay = (time: number) => new Date(time).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
export const clock = (time: number) => new Date(time).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
export const weekday = (time: number) => new Date(time).toLocaleDateString("en-US", { weekday: "long" });
export const moved = (move: { span: string; by: number }) => `${move.by > 0 ? "Up" : "Down"} ${Math.abs(100 * move.by).toFixed(0)}% in ${move.span}`;

/** The most coins, in millions, at which NPC only earned more in replays however soon the player came back. */
const NPC_EARNS_MOST = 100;
/** The plan to suggest: NPC only where it earned the most, and otherwise the one that keeps the most if prices drop. */
export function recommend(plans: Plan[], trip: Trip): Plan {
  const npc = plans.find((plan) => plan.approach === "npc" && plan.chosen.length);
  if (npc && trip.coins <= NPC_EARNS_MOST) return npc;
  return plans.reduce((a, b) => (b.low > a.low ? b : a));
}
