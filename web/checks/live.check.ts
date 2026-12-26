import { asSent } from "../src/example";
import { trim } from "../src/feed";
import fills from "../src/fills.json" with { type: "json" };
import frozen from "../src/frozen.json" with { type: "json" };
import type { Market } from "../src/planner";
import { expect, Planner, says, test as base } from "./planner";

const { book, daily } = asSent({ ...frozen, fills, taxTimes: 1 } as unknown as Market);
/** The live page, with a stand-in for the server and for Hypixel. */
const test = base.extend<{ sent: { taken: number; liveStatus: number; dailyStatus: number }; opened: Planner }>({
  sent: async ({}, use) => use({ taken: book.lastUpdated, liveStatus: 200, dailyStatus: 200 }),
  opened: async ({ page, sent }, use) => {
    await page.clock.install({ time: book.lastUpdated + 3000 });
    await page.route(/\/live(\?since=\d{13})?$/, async (route) => route.fulfill({ status: sent.liveStatus, json: trim({ ...book, lastUpdated: sent.taken }, 1), headers: { "x-now": String(await page.evaluate(() => Date.now())) } }));
    await page.route("**/daily.json", (route) => route.fulfill({ status: sent.dailyStatus, json: daily }));
    await page.route("https://api.hypixel.net/**", (route) => route.fulfill({ json: route.request().url().endsWith("bazaar") ? { ...book, lastUpdated: sent.taken } : { mayor: { perks: [] } }, headers: { "access-control-allow-origin": "*" } }));
    await use(new Planner(page));
  },
});

test("shows live prices, applies newer ones, and has no preview", async ({ opened, sent }) => {
  await opened.page.goto("/");
  await opened.ready();
  await expect(opened.page.locator(".review")).toHaveCount(0);
  await says(opened.approaches, "NPC only +29.9M");
  await says(opened.page.locator(".unofficial"), "Not affiliated with or endorsed by Hypixel");
  await opened.expectGoodLook();
  sent.taken += 20_000;
  await opened.page.clock.runFor(25_000);
  await expect(opened.page.locator(".freshness")).toContainText("just now");
});

test("falls back to Hypixel, and says when it can't check", async ({ opened, sent, problems }) => {
  sent.liveStatus = 429;
  await opened.page.goto("/");
  await opened.ready();
  await says(opened.approaches, "NPC only +29.9M");
  await opened.page.route("https://api.hypixel.net/**", (route) => route.abort());
  await opened.page.clock.runFor(45_000);
  await says(opened.page.locator(".freshness"), "Can’t check for newer prices");
  await opened.expectGoodLook();
  sent.liveStatus = 200;
  await opened.press("Try again");
  await expect(opened.page.locator(".freshness")).not.toContainText("Can’t check");
  problems.length = 0;
});

test("says so when past prices are missing", async ({ opened, sent, problems }) => {
  sent.dailyStatus = 404;
  await opened.page.goto("/");
  await says(opened.status, "Past prices didn’t load");
  await opened.expectGoodLook();
  problems.length = 0;
});

test("new prices never replace a number being typed", async ({ opened, sent }) => {
  const { page } = opened, box = page.getByLabel("Your price", { exact: true }), item = "Enchanted Mycelium", id = "ENCHANTED_MYCELIUM";
  const original = book.products[id]!, raise = async (by: number) => {
    sent.taken += 20_000;
    const [top, ...rest] = original.sell_summary;
    book.products[id] = { ...original, sell_summary: [{ ...top!, pricePerUnit: top!.pricePerUnit + by }, ...rest] };
    await page.clock.runFor(25_000);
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
