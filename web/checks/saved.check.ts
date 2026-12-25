import { expect, look, neverSays, Planner, says, test } from "./planner";

test("usual margins only starts on, and remembers being switched off", look, async ({ planner }) => {
  const filter = planner.page.getByRole("checkbox", { name: "Usual margins only" });
  await expect(filter).toBeChecked();
  await expect(planner.row("Shard Kraken")).toContainText("Unusually high margin");
  await filter.press("Space");
  await expect(filter).not.toBeChecked();
  await says(planner.approaches, "+72.1M", "+29.9M", "+82.4M");
  await expect(planner.row("Shard Kraken")).not.toContainText("Unusually high margin");
  await planner.expectGoodLook();
  await planner.reload();
  await expect(filter).not.toBeChecked();
});

test("a reload brings back placed orders and the same list", look, async ({ planner }) => {
  const rows = planner.page.locator(".grid tr.row"), list = async () => ({ rows: await rows.allTextContents(), placed: await rows.locator(".placed").count() });
  const nameEdge = async () => (await rows.first().locator(".name").boundingBox())!.x, edge = await nameEdge();
  await planner.place("Enchanted Mycelium", "Sulphuric Coal", "Nether Star");
  await says(planner.status, "3 of 8 placed");
  expect(await nameEdge(), "the table stays put").toBe(edge);
  await planner.expectGoodLook();

  const before = await list();
  expect(before.placed).toBe(3);
  await planner.reload();
  expect(await list()).toEqual(before);
  await says(planner.status, "3 of 8 placed");
});

test("switching the approach or updating prices keeps placed orders", async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Sulphuric Coal");
  await planner.choose("NPC only");
  await expect(planner.page.locator(".grid .placed")).toHaveCount(2);
  await planner.choose("Balanced");
  await planner.updatePrices();
  await planner.reload();
  await expect(planner.status).toContainText(/2 of \d+ placed/);
});

test("collecting an order opens the next placed one", look, async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Sulphuric Coal", "Nether Star");
  await planner.open("Sulphuric Coal");
  // The narrower desktop layout stacks the order's parts, so its last lines start below the fold.
  if (planner.page.viewportSize()!.width >= 1200) await planner.expectProfitInView();
  await planner.expectGoodLook();
  await planner.press(/^Collected/);
  await expect(planner.page.getByRole("heading", { level: 1 })).toHaveText(/Nether Star|Enchanted Mycelium/);
  await planner.back();
  await expect(planner.status).toContainText(/2 of \d+ placed/);
});

test("a new trip clears placed orders and can be undone", async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Nether Star");
  await planner.press("Start new trip");
  await expect(planner.status).toContainText(/0 of \d+ placed/);
  await planner.press("Undo new trip");
  await expect(planner.status).toContainText(/2 of \d+ placed/);
  await planner.expectHelp(planner.status, "Placed orders");
});

test("two tabs keep each other's orders", async ({ planner, context }) => {
  await planner.place("Enchanted Mycelium");
  const other = new Planner(await context.newPage());
  await other.page.goto("/");
  await other.ready();
  await says(other.status, "1 of 8 placed");
  await other.place("Enchanted Cactus Green");
  await says(planner.status, "2 of 8 placed");
  await planner.place("Nether Star");
  await says(planner.status, "3 of 8 placed");
  await says(other.status, "3 of 8 placed");
});

async function changeSave(planner: Planner, changes: Record<string, unknown>) {
  await planner.page.evaluate((changes) => {
    localStorage["bazaar-flip-planner"] = JSON.stringify({ ...JSON.parse(localStorage["bazaar-flip-planner"]), ...changes });
  }, changes);
}

test("a save with a part missing still opens with its orders", async ({ planner }) => {
  await planner.place("Enchanted Mycelium", "Sulphuric Coal", "Nether Star");
  await changeSave(planner, { skipped: undefined });
  await planner.reload();
  await says(planner.status, "3 of 8 placed");
});

test("the page says when saved orders may be missing, until the player has checked", look, async ({ planner }) => {
  const warning = "Some saved orders may be missing";
  await planner.place("Enchanted Mycelium");
  await changeSave(planner, { version: 0 });
  await planner.reload();
  await says(planner.status, "0 of 8 placed", warning);
  await planner.expectGoodLook();
  await planner.reload();
  await says(planner.status, warning);
  await planner.press("I’ve checked");
  await neverSays(planner.status, warning);
  await planner.reload();
  await neverSays(planner.status, warning);
});

test("a save from another tab that can't be read leaves this tab's orders alone", async ({ planner, context }) => {
  await planner.place("Enchanted Mycelium");
  const other = new Planner(await context.newPage());
  await other.page.goto("/");
  await other.ready();
  await changeSave(other, { version: 0 });
  await says(planner.status, "1 of 8 placed", "Some saved orders may be missing");
  // A good save replaces the bad one, so nothing is missing any more.
  await changeSave(other, { version: 1 });
  await neverSays(planner.status, "Some saved orders may be missing");
  await changeSave(other, { version: 0 });
  await planner.press("I’ve checked");
  await planner.place("Nether Star");
  await planner.reload();
  await says(planner.status, "2 of 8 placed");
  await neverSays(planner.status, "Some saved orders may be missing");
});

test("the page says when the browser blocks saving", look, async ({ planner, problems }) => {
  await planner.page.addInitScript(() => Object.defineProperty(window, "localStorage", { get() { throw new DOMException("blocked", "SecurityError"); } }));
  await planner.reload();
  await planner.place("Enchanted Mycelium");
  await says(planner.status, "Not saved");
  // Reka UI logs this when it can't save the pane sizes.
  expect(problems.splice(0)).toEqual([expect.stringContaining("SecurityError: blocked")]);
  await planner.expectGoodLook();
});
