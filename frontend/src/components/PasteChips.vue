<script setup>
// Chips for pasted items waiting in the composer: preview, badge, and a
// remove button. Both the welcome and chat inputs render this same list.
defineProps({ items: { type: Array, required: true } });
defineEmits(["remove"]);
</script>

<template>
  <div v-if="items.length" class="flex flex-wrap gap-2 mb-2.5">
    <div
      v-for="p in items"
      :key="p.id"
      class="relative w-44 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] p-2.5"
    >
      <button
        @click="$emit('remove', p.id)"
        aria-label="Remove pasted text"
        class="absolute -top-2 -right-2 w-5 h-5 rounded-full flex items-center justify-center bg-[var(--color-surface)] border border-[var(--color-border)] text-[var(--color-ink-muted)] cursor-pointer transition-colors duration-150 hover:text-[var(--color-ink)] hover:border-brand/40"
      >
        <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round">
          <path d="M18 6L6 18M6 6l12 12" />
        </svg>
      </button>
      <p
        class="m-0 text-[0.5625rem] leading-[1.6] text-[var(--color-ink-faint)] line-clamp-5 break-words"
      >
        {{ p.preview }}
      </p>
      <span
        class="inline-block mt-2 px-1.5 py-px rounded border border-[var(--color-border)] text-[0.5625rem] font-semibold tracking-[0.08em] uppercase text-[var(--color-ink-faint)]"
      >
        Pasted
      </span>
    </div>
  </div>
</template>
