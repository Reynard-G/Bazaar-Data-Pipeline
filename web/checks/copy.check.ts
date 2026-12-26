import type { Page } from "@playwright/test";
import { expect, Planner, test } from "./planner";

/** Copies the price and the units, and checks the button never changes the size of its row. */
async function copyBoth(planner: Planner, result: "Copied" | "Failed") {
  await planner.page.clock.install();
  await planner.open("Enchanted Mycelium");
  for (const [index, value] of ["1538", "32791"].entries()) {
    const button = planner.order.locator(".copy").nth(index);
    const size = async () => [await button.locator("xpath=..").boundingBox(), await button.boundingBox()].map((box) => box!.height);
    const before = await size();
    await button.click();
    await expect(button).toHaveText(result);
    expect(await size()).toEqual(before);
    if (result === "Copied") expect(await paste(planner.page)).toBe(value);
    await planner.page.clock.fastForward(3000);
    await expect(button).toHaveText("Copy");
  }
}
async function paste(page: Page) {
  await page.evaluate(() => {
    const box = document.createElement("textarea");
    box.id = "paste";
    document.body.append(box);
    box.focus();
  });
  await page.keyboard.press("Control+v");
  const text = await page.locator("#paste").inputValue();
  await page.evaluate(() => document.getElementById("paste")!.remove());
  return text;
}
/** Browsers only offer the clipboard to secure pages, and http counts as secure only on this computer. */
async function openWithoutClipboard(planner: Planner) {
  await planner.page.route("http://planner.test/", (route) => route.fulfill({ path: "dist-preview/index.html" }));
  await planner.page.goto("http://planner.test/");
  await planner.ready();
  expect(await planner.page.evaluate(() => "clipboard" in navigator)).toBe(false);
}

test("copies on a secure page", async ({ planner, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await copyBoth(planner, "Copied");
});

test("copies on a page opened over http", async ({ planner }) => {
  await openWithoutClipboard(planner);
  await copyBoth(planner, "Copied");
});

test("says so when copying is blocked", async ({ planner }) => {
  await planner.page.addInitScript(() => void (document.execCommand = () => false));
  await openWithoutClipboard(planner);
  await copyBoth(planner, "Failed");
});
