<script setup lang="ts">
import Desk from "./Desk.vue";
import { load, status, type Answer } from "./usePlanner";

const { fetchPrices } = defineProps<{ fetchPrices: () => Promise<Answer> }>();
void load(fetchPrices);
</script>

<template>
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
.waiting { padding: 24px; }
.waiting p { max-width: 55ch; }
.waiting button { margin-top: 12px; }
</style>
