// The example prices as Hypixel and the daily file would send them, for testing the live page.
import type { Book, Daily } from "./feed";
import type { Market } from "./planner";

export function asSent(market: Market): { book: Book; daily: Daily } {
  const orders = (levels: Market["book"][string][0]) => levels.map(([pricePerUnit, amount]) => ({ pricePerUnit, amount }));
  const products: Book["products"] = {}, names: Daily["names"] = {}, npc: Daily["npc"] = {}, unstackable: string[] = [];
  for (const { id, name, exit, sell, sells, buys, cap } of market.flips) {
    const [bids, asks] = market.book[id]!;
    products[id] = { sell_summary: orders(bids), buy_summary: orders(asks), quick_status: { sellMovingWeek: sells * 168, buyMovingWeek: buys * 168 } };
    names[id] = name;
    if (exit === "npc") npc[id] = sell;
    if (cap === 256) unstackable.push(id);
  }
  const { dates, history, asks, fills } = market;
  return { book: { lastUpdated: market.taken, products }, daily: { names, npc, unstackable, dates, history, asks, fills } };
}

/** As our server compresses prices. */
export const zipped = (reply: object) => new Response(new Response(JSON.stringify(reply)).body!.pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
