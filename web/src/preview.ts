// Stands in for the server until there is one. Delete this file and the bar in App.vue once live prices arrive.
import { ref, watch } from "vue";
import fills from "./fills.json";
import frozen from "./frozen.json";
import { movedMarket, type Market } from "./planner";
import moves from "./preview-moves.json";
import { load, receive, status, type Answer } from "./usePlanner";

const loaded = { ...frozen, fills, taxTimes: 1 } as unknown as Market, newer = movedMarket(loaded, moves, 20);
export const MOMENTS = { loaded: "Just loaded", later: "20 minutes later", stopped: "Updates stopped", derpy: "Derpy’s tax", loading: "Loading", failed: "Can’t load" };
/** Which moment of a session to show. */
export const moment = ref<keyof typeof MOMENTS>("loaded");
let failNext = false;

export async function fetchPrices(): Promise<Answer> {
  if (failNext) {
    failNext = false;
    throw new Error("Preview of a failed load");
  }
  return { market: moment.value === "derpy" ? { ...loaded, taxTimes: 4 } : loaded, now: loaded.taken + 1e4 };
}
watch(moment, async (chosen) => {
  if (chosen === "loading") return void (status.value = "loading");
  failNext = chosen === "failed";
  await load(fetchPrices);
  if (chosen === "later" || chosen === "stopped") receive({ market: chosen === "later" ? newer : loaded, now: newer.taken + 1e4 });
});
