import type { Locator } from "@playwright/test";
import { expect, look, neverSays, says, test } from "./planner";

test("the list compares the approaches and shows likely results", look, async ({ planner }) => {
  await says(planner.status, "0 of 1.00B used");
  await says(planner.approaches, "Balanced (recommended) +42.3M", "NPC only +29.9M", "Highest profit +62.8M");
  const heads = planner.page.locator(".grid thead");
  await says(heads, "Likely to get", "Expected profit");
  await neverSays(heads, "drop", "all sells");
  await planner.expectGoodLook();
});

test("a smaller budget recommends NPC only, and says why", look, async ({ planner }) => {
  await planner.enter("Coins, million", 100);
  await says(planner.approaches, "NPC only (recommended)");
  await expect(planner.page.locator(".modes [data-state=checked]")).toContainText("NPC only");
  await planner.expectHelp(planner.page.locator(".toolbar"), "Approach", "NPC only earned the most with up to 100M coins", "If you only come back once a day", "sell offers have earned less of theirs");
  await planner.expectGoodLook();
});

test("columns sort the list", async ({ planner }) => {
  const likely = () => planner.page.locator(".grid tbody").first().locator("tr.row .likely").allInnerTexts().then((units) => units.map((unit) => Number(unit.replaceAll(",", ""))));
  const before = await likely(), sorted = [...before].sort((a, b) => b - a);
  expect(before).not.toEqual(sorted);
  await planner.press(/^Likely to get/);
  await expect.poll(likely).toEqual(sorted);
  await planner.press(/^Likely to get/);
  await expect.poll(likely).toEqual(before);
});

/** Where each value ends, so the numbers can be checked against one right edge. */
const rightEdges = (order: Locator) =>
  order.locator("dd:not(.across)").evaluateAll((values) =>
    values.map((value) => {
      const input = value.querySelector("input");
      if (input) return input.getBoundingClientRect().right - parseFloat(getComputedStyle(input).paddingRight);
      const text = document.createRange(), last = value.lastElementChild;
      text.selectNodeContents(last?.tagName === "B" ? last : value.lastChild!);
      return text.getBoundingClientRect().right;
    }));

test("an order shows how much is likely to fill and sell", look, async ({ planner }) => {
  await planner.open("Enchanted Mycelium");
  await says(planner.order, "about 26,000 (80%)", "5% nothing", "19% some", "76% all", "about 20,000 (77%)", "if your sell offer stays up for a day", "if prices hold +4.8M");
  await says(planner.order, "If every unit fills and sells", "+7.9M", "+4.2M");
  await planner.expectProfitInView();
  const edges = await rightEdges(planner.order);
  expect(Math.max(...edges) - Math.min(...edges)).toBeLessThanOrEqual(0.2);
  await planner.expectGoodLook();
});

test("help fits on screen and closes", async ({ planner }) => {
  await planner.open("Enchanted Mycelium");
  await planner.expectHelp(planner.order, "Likely to get");
  await planner.expectHelp(planner.order, "Likely to sell");
  await planner.expectHelp(planner.order, "Expected profit", "Balanced earned 65–76% of this, Highest profit 63–78% and NPC only 72–80%");
  await planner.expectHelp(planner.order, "If every unit fills and sells");
});

test("a price below the top order has no estimate and leaves the total", look, async ({ planner }) => {
  await planner.open("Enchanted Mycelium");
  await planner.enter("Your price", 1500);
  await says(planner.order, "No estimate", "Estimates start at 1,538.0");
  await neverSays(planner.order, "nothing", "Likely to sell");
  await planner.expectGoodLook();
  await planner.back();
  await says(planner.status, "1 not in the expected profit");
  await says(planner.approaches, "+37.5M");
  await says(planner.row("Enchanted Mycelium"), "No estimate at this price");
  await planner.open("Enchanted Mycelium");
  await planner.enter("Your price", 1538);
  await says(planner.order, "about 26,000 (80%)");
});

test("a price over the limit warns without switching the approach", async ({ planner }) => {
  await planner.open("Enchanted Mycelium");
  await planner.enter("Your price", 1700);
  await says(planner.order, "is too much for this flip");
  await expect(planner.page.locator(".modes [data-state=checked]")).toContainText("Balanced (recommended)");
});

test("an NPC order has no chance of selling to show", async ({ planner }) => {
  await planner.open("Enchanted Ancient Claw");
  await says(planner.order, "about 7,000 (62%)", "+18.7M");
  await neverSays(planner.order, "Likely to sell");
});

test("a price that left its usual level since yesterday is pointed out", look, async ({ planner }) => {
  await planner.page.getByRole("checkbox", { name: "Usual margins only" }).uncheck();
  await expect(planner.row("Enchanted Raw Cod")).toContainText("Sell price 17% above usual");
  await planner.open("Enchanted Raw Cod");
  await says(planner.page.locator(".bar .alert"), "The lowest sell offer is 17% above usual, and that’s new since yesterday. Flips like this earned less.");
  await planner.expectGoodLook();
});

test("an item left alone gives that reason, not the change since yesterday", async ({ planner }) => {
  await planner.press(/Leave alone/);
  await planner.open("Precursor Gear");
  await says(planner.page.locator(".bar"), "Down 25% in a month");
  await neverSays(planner.page.locator(".bar"), "since yesterday");
});

test("notes name each risk, and items that moved 20% are left alone", look, async ({ planner }) => {
  await expect(planner.row("Sulphuric Coal")).toContainText("22% chance of nothing");
  await planner.choose("Highest profit");
  await expect(planner.row("Whale Bait")).toContainText("Loses if prices drop");
  await expect(planner.row("Refined Diamond")).toContainText("Under 500 trades an hour");
  await planner.press(/Leave alone/);
  await says(planner.page.locator(".grid"), "moved 20% or more recently");
  await expect(planner.row("Chimera I")).toContainText("Down 34% in a month");
  await expect(planner.row("Enchanted Slimeball")).toContainText("Down 33% in a month");

  const warning = planner.page.locator(".bar .alert");
  await planner.open("Chimera I");
  await says(warning, "Down 34% in a month. Plans that allowed items like this earned the same or less.");
  await planner.expectGoodLook();
  await planner.back();
  await planner.page.locator(".grid tr.row", { hasText: /Up \d+% in/ }).first().click();
  await says(warning, "earned less after a rise");
});

test("a full NPC limit is said once, not on every row", look, async ({ planner }) => {
  await expect(planner.page.locator(".grid tr.group", { hasText: "Next in line" })).toContainText("NPC flips here fit if you skip others that sell to an NPC.");
  await expect(planner.row("Fine Topaz Gemstone")).toBeVisible();
  await neverSays(planner.page.locator(".grid"), "Daily NPC limit used up");
  await planner.expectGoodLook();
});

test("any item can be placed, and the plan fits around it", look, async ({ planner }) => {
  await planner.open("Fine Topaz Gemstone");
  await says(planner.order.locator("xpath=../.."), "Not in the plan");
  await planner.expectGoodLook();
  await planner.press("I placed this");
  await expect(planner.page.getByRole("heading", { level: 1 })).toHaveText("Fine Topaz Gemstone");
  await says(planner.page.locator(".bar"), "In the plan");
  await neverSays(planner.page.locator(".bar"), "Next", "Previous");
  await planner.expectGoodLook();
  await planner.back();
  await says(planner.status, "1 of");
  await neverSays(planner.status, "over");
  // This one order fills the whole limit, so skipping others wouldn't help.
  await says(planner.page.locator(".grid"), "uses up the NPC limit");
  await neverSays(planner.page.locator(".grid"), "fit if you skip others");
});

test("fewer units can be typed before placing an order", look, async ({ planner }) => {
  await planner.open("Enchanted Ancient Claw");
  await planner.enter("Units", 1000);
  await says(planner.order, "The plan suggests 11,297", "29.3M", "about 620 (62%)");
  await planner.expectGoodLook();
  await planner.press("I placed this");
  await says(planner.status, "29.3M of 1.00B used");
  await planner.back();
  await expect(planner.row("Enchanted Ancient Claw").locator(".units")).toHaveText("1,000");
});

test("an item with no room left says so", look, async ({ planner }) => {
  await planner.enter("Order slots", 1);
  await planner.place("Enchanted Cactus Green");
  await planner.open("Fine Topaz Gemstone");
  await says(planner.order, "There’s no room for this");
  await neverSays(planner.order, "The most that fits");
  await expect(planner.page.getByRole("button", { name: "I placed this" })).toHaveCount(0);
  await planner.expectGoodLook();
});

test("the list still fits after updating prices", look, async ({ planner }) => {
  await planner.updatePrices();
  await planner.expectGoodLook();
});

test("the map explains each flip", look, async ({ planner }) => {
  await planner.view("Map");
  const mark = planner.page.locator(".map .mark:not(.out)").first();
  await expect(mark).toHaveAttribute("aria-label", /expected profit/);
  await mark.focus();
  await expect(planner.page.locator(".map-tip")).toContainText(/expected profit\s*Likely to get [\d,]+ of [\d,]+/);
  await planner.expectGoodLook();
});
