<script setup lang="ts">
import Desk from "./Desk.vue";
import { moment } from "./usePlanner";

const moments = [["loaded", "Just loaded"], ["later", "20 minutes later"], ["stopped", "Updates stopped"], ["derpy", "Derpy’s tax"]] as const;
</script>

<template>
  <!-- Review only: this bar goes away once live prices arrive. -->
  <nav class="review" aria-label="Preview">
    <b>Preview</b>
    <label v-for="[value, label] in moments" :key="value"><input v-model="moment" type="radio" name="moment" :value />{{ label }}</label>
    <span>Example prices from Dec 21, 7:21 PM CT. The later ones are simulated from 20 real minutes on Dec 12.</span>
  </nav>
  <Desk />
</template>

<style>
.review { display: flex; gap: 0 14px; height: 26px; overflow: hidden; padding: 0 12px; background: #222; color: #ccc; font: 12px/26px sans-serif; white-space: nowrap; }
.review label { display: inline-flex; gap: 5px; align-items: center; cursor: pointer; }
.review input { margin: 0; accent-color: #fff; }
</style>
