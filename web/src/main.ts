import { createApp } from "vue";
import "./base.css";

// The preview has its own build, so the live page never carries example prices.
if (import.meta.env.MODE === "preview") void import("./Preview.vue").then(({ default: Preview }) => createApp(Preview).mount("#app"));
else void Promise.all([import("./App.vue"), import("./live")]).then(([{ default: App }, { fetchPrices }]) => createApp(App, { fetchPrices }).mount("#app"));
