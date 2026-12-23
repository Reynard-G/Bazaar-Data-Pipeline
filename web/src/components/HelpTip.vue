<script setup lang="ts">
import { PopoverAnchor, PopoverArrow, PopoverContent, PopoverPortal, PopoverRoot } from "reka-ui";
import { computed, ref, useId } from "vue";
import { helpFor, type Topic } from "../help";
import { quotes } from "../usePlanner";

const props = defineProps<{ topic: Topic }>();
const help = computed(() => helpFor(props.topic, quotes.value.fills));
const button = ref<HTMLButtonElement | null>(null), hovered = ref(false), pinned = ref(false), id = useId();
const open = computed({
  get: () => hovered.value || pinned.value,
  set: (value) => {
    pinned.value = value;
    if (!value) hovered.value = false;
  },
});
const hover = (event: PointerEvent, value: boolean) => event.pointerType === "mouse" && (hovered.value = value);
// Without this, pressing the button counts as clicking outside and the click then reopens it.
const keepOwnClick = (event: Event) => button.value?.contains(event.target as Node) && event.preventDefault();
</script>

<template>
  <PopoverRoot v-model:open="open">
    <PopoverAnchor as-child>
      <button ref="button" type="button" class="help" :aria-label="`Explain ${help.title}`" :aria-describedby="id" :aria-expanded="open" @click.stop="pinned = !pinned" @pointerenter="hover($event, true)" @pointerleave="hover($event, false)">?</button>
    </PopoverAnchor>
    <span :id hidden>{{ help.text.join(" ") }}</span>
    <PopoverPortal>
      <PopoverContent class="help-text" side="bottom" :side-offset="7" :collision-padding="10" @open-auto-focus.prevent @close-auto-focus.prevent @interact-outside="keepOwnClick">
        <b>{{ help.title }}</b>
        <p v-for="line in help.text" :key="line">{{ line }}</p>
        <PopoverArrow class="help-arrow" :width="12" :height="6" />
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style>
.help { position: relative; display: inline-grid; place-items: center; flex: none; width: 15px; height: 15px; margin-left: 5px; border: 1px solid currentColor; border-radius: 50%; color: var(--soft); font-size: 10px; font-weight: 700; line-height: 1; vertical-align: 1px; cursor: help; }
.help::after { content: ""; position: absolute; inset: -6px; }
.help:is(:hover, [aria-expanded=true]) { border-color: var(--accent); background: var(--accent); color: var(--on-accent); }
.help-text { z-index: 10; width: 280px; padding: 10px 12px; border: 1px solid var(--edge); border-radius: 4px; background: var(--page); color: var(--ink); box-shadow: 0 4px 14px rgb(0 0 0 / .16); font: 13px/1.45 system-ui, "Segoe UI", sans-serif; }
.help-text p { margin-top: 4px; }
.help-arrow { fill: var(--page); stroke: var(--edge); }
</style>
