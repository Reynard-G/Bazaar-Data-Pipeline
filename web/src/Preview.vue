<script setup lang="ts">
import App from "./App.vue";
import { fetchPrices, moment, MOMENTS } from "./preview";
</script>

<template>
  <nav class="review" aria-label="Preview">
    <b>Preview</b>
    <label v-for="(label, value) in MOMENTS" :key="value"><input v-model="moment" type="radio" name="moment" :value />{{ label }}</label>
    <span>Example prices from Dec 21, 7:21 PM CT. The later ones are simulated from 20 real minutes on Dec 12.</span>
  </nav>
  <App :fetch-prices />
</template>

<style>
:root { --above: 26px; }
.review { display: flex; gap: 0 14px; height: var(--above); overflow: hidden; padding: 0 12px; background: #222; color: #ccc; font: 12px/26px sans-serif; white-space: nowrap; }
.review label { display: inline-flex; gap: 5px; align-items: center; cursor: pointer; }
.review input { margin: 0; accent-color: #fff; }
</style>
