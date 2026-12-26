import { asSent, zipped } from "../src/example";
import { checksum, diff } from "../src/delta";
import { trim, type Feed } from "../src/feed";
import fills from "../src/fills.json" with { type: "json" };
import frozen from "../src/frozen.json" with { type: "json" };
import type { Market } from "../src/planner";
import type { WebSocketRoute } from "@playwright/test";
import { expect, Planner, says, test as base } from "./planner";

const { book, daily } = asSent({ ...frozen, fills, taxTimes: 1 } as unknown as Market);
// Playwright only takes Node's own kind of bytes, and Node's types aren't installed.
declare const Buffer: { from: (bytes: ArrayBuffer) => never };

/** Our server's end of the page's connection. */
class Server {
  isUp = true;
  taken = book.lastUpdated;
  dailyStatus = 200;
  private page: WebSocketRoute | null = null;
  private last: Feed | null = null;
  private now = () => String(this.taken + 3000);
  async join(page: WebSocketRoute) {
    if (!this.isUp) return void page.close();
    this.page = page;
    this.last = trim({ ...book, lastUpdated: this.taken }, 1);
    page.send(this.now());
    page.send(Buffer.from(await zipped(this.last)));
  }
  /** Sends what changed in the book, as each new one does. */
  async publish() {
    this.taken += 20_000;
    const next = trim({ ...book, lastUpdated: this.taken }, 1), steps = [diff(this.last!, next)];
    this.last = next;
    this.page!.send(Buffer.from(await zipped({ steps, checksum: checksum(JSON.stringify(next)) })));
    this.page!.send(this.now());
  }
}
/** The live page, with a stand-in for the server and for Hypixel. */
const test = base.extend<{ server: Server; opened: Planner }>({
  server: async ({}, use) => use(new Server()),
  opened: async ({ page, server }, use) => {
    await page.clock.install({ time: book.lastUpdated + 3000 });
    await page.routeWebSocket(/\/live(\?since=\d{13})?$/, (route) => server.join(route));
    await page.route(/\/(past|daily\.json)$/, (route) => route.fulfill({ status: server.dailyStatus, json: daily }));
    await page.route("https://api.hypixel.net/**", (route) => route.fulfill({ json: route.request().url().endsWith("bazaar") ? { ...book, lastUpdated: server.taken } : { mayor: { perks: [] } }, headers: { "access-control-allow-origin": "*" } }));
    await use(new Planner(page));
  },
});

test("shows live prices, applies newer ones, and has no preview", async ({ opened, server }) => {
  await opened.page.goto("/");
  await opened.ready();
  await expect(opened.page.locator(".review")).toHaveCount(0);
  await says(opened.approaches, "NPC only +29.9M");
  await says(opened.page.locator(".unofficial"), "Not affiliated with or endorsed by Hypixel");
  await opened.expectGoodLook();
  await opened.page.clock.runFor(20_000);
  await server.publish();
  await expect(opened.page.locator(".freshness")).toContainText("just now");
});

test("falls back to Hypixel, and says when it can't check", async ({ opened, server, problems }) => {
  server.isUp = false;
  await opened.page.goto("/");
  await opened.ready();
  await says(opened.approaches, "NPC only +29.9M");
  await opened.page.route("https://api.hypixel.net/**", (route) => route.abort());
  await opened.page.clock.runFor(60_000);
  await says(opened.page.locator(".freshness"), "Can’t check for newer prices");
  await opened.expectGoodLook();
  server.isUp = true;
  await opened.press("Try again");
  await expect(opened.page.locator(".freshness")).not.toContainText("Can’t check");
  problems.length = 0;
});

test("says so when past prices are missing", async ({ opened, server, problems }) => {
  server.dailyStatus = 404;
  await opened.page.goto("/");
  await says(opened.status, "Past prices didn’t load");
  await opened.expectGoodLook();
  problems.length = 0;
});

test("new prices never replace a number being typed", async ({ opened, server }) => {
  const { page } = opened, box = page.getByLabel("Your price", { exact: true }), item = "Enchanted Mycelium", id = "ENCHANTED_MYCELIUM";
  const original = book.products[id]!, raise = async (by: number) => {
    const [top, ...rest] = original.sell_summary;
    book.products[id] = { ...original, sell_summary: [{ ...top!, pricePerUnit: top!.pricePerUnit + by }, ...rest] };
    await page.clock.runFor(20_000);
    await server.publish();
  };
  await page.goto("/");
  await opened.open(item);
  await expect(box).toHaveValue("1,538.0");
  await raise(1);
  await expect(box).toHaveValue("1,539.0");
  await box.fill("15");
  await raise(2);
  // The new price did arrive.
  await says(opened.order, "from 1,539.0 in the last update");
  await expect(box).toHaveValue("15");
  await box.pressSequentially("45");
  await box.press("Enter");
  await raise(3);
  await expect(box).toHaveValue("1,545.0");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(item);
  book.products[id] = original;
});
