<script setup lang="ts">
import Desk from "./Desk.vue";
import { fetchPrices, moment, MOMENTS } from "./preview";
import { load, status } from "./usePlanner";

void load(fetchPrices);
</script>

<template>
  <!-- Review only: this bar goes away once live prices arrive. -->
  <nav class="review" aria-label="Preview">
    <b>Preview</b>
    <label v-for="(label, value) in MOMENTS" :key="value"><input v-model="moment" type="radio" name="moment" :value />{{ label }}</label>
    <span>Example prices from Dec 21, 7:21 PM CT. The later ones are simulated from 20 real minutes on Dec 12.</span>
  </nav>
  <Desk v-if="status === 'ready'" />
  <main v-else class="desk waiting">
    <p v-if="status === 'loading'" role="status">Loading prices…</p>
    <div v-else role="alert">
      <h1>Prices didn’t load</h1>
      <p>Check your connection, then try again. Any orders you saved are still in this browser.</p>
      <button type="button" class="press main" @click="load(fetchPrices)">Try again</button>
    </div>
  </main>
</template>

<style>
.review { display: flex; gap: 0 14px; height: 26px; overflow: hidden; padding: 0 12px; background: #222; color: #ccc; font: 12px/26px sans-serif; white-space: nowrap; }
.review label { display: inline-flex; gap: 5px; align-items: center; cursor: pointer; }
.review input { margin: 0; accent-color: #fff; }
.waiting { padding: 24px; }
.waiting p { max-width: 55ch; }
.waiting button { margin-top: 12px; }
</style>
