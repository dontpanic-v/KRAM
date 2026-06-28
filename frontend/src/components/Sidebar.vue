<script setup>
import { ref, computed, onMounted, onUnmounted } from "vue";

const props = defineProps({
  conversations: Array,
  currentId: String,
  open: Boolean,
  user: Object,
  usage: Object,
});

const emit = defineEmits(["toggle", "new-chat", "select", "delete", "logout"]);

const menuOpen = ref(false);
const menuRef = ref(null);

const onClickOutside = (e) => {
  if (menuRef.value && !menuRef.value.contains(e.target)) menuOpen.value = false;
};
onMounted(() => window.addEventListener("click", onClickOutside, true));
onUnmounted(() => window.removeEventListener("click", onClickOutside, true));

const initial = computed(
  () => (props.user?.username || "?")[0].toUpperCase(),
);

const usagePercent = computed(() => {
  if (!props.usage?.limit || !props.usage?.spent) return null;
  return Math.min(100, (props.usage.spent / props.usage.limit) * 100);
});

const grouped = computed(() => {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const yesterday = new Date(today.getTime() - 86400000);
  const weekAgo = new Date(today.getTime() - 7 * 86400000);

  const buckets = {
    Today: [],
    Yesterday: [],
    "Previous 7 days": [],
    Older: [],
  };

  for (const c of props.conversations || []) {
    const d = new Date(c.updated_at);
    if (d >= today) buckets.Today.push(c);
    else if (d >= yesterday) buckets.Yesterday.push(c);
    else if (d >= weekAgo) buckets["Previous 7 days"].push(c);
    else buckets.Older.push(c);
  }

  const groups = [];
  for (const [label, items] of Object.entries(buckets)) {
    if (items.length > 0) groups.push({ label, items });
  }
  return groups;
});
</script>

<template>
  <aside
    class="shrink-0 flex flex-col border-r border-[var(--color-border)] bg-[var(--color-bg)] transition-[width] duration-200 overflow-hidden max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-40 max-md:shadow-xl"
    :class="open ? 'w-64' : 'w-0 md:w-12'"
  >
    <!-- Header -->
    <div
      class="h-12 flex items-center shrink-0"
      :class="open ? 'px-3 gap-2' : 'justify-center'"
    >
      <button
        @click="emit('toggle')"
        class="w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="3" y="3" width="18" height="18" rx="2" />
          <path d="M9 3v18" />
        </svg>
      </button>

      <button
        v-if="open"
        @click="emit('new-chat')"
        class="ml-auto w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
        title="New chat"
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M12 5v14M5 12h14" />
        </svg>
      </button>
    </div>

    <!-- Collapsed: new chat icon below toggle -->
    <div v-if="!open" class="flex flex-col items-center gap-1 mt-1">
      <button
        @click="emit('new-chat')"
        class="w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
        title="New chat"
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M12 5v14M5 12h14" />
        </svg>
      </button>
    </div>

    <!-- Expanded: conversation list -->
    <div v-if="open" class="flex-1 overflow-y-auto px-2 pb-3">
      <div v-for="group in grouped" :key="group.label" class="mt-4 first:mt-2">
        <p
          class="text-[0.6875rem] font-medium text-[var(--color-ink-faint)] px-2 mb-1 select-none"
        >
          {{ group.label }}
        </p>
        <div
          v-for="c in group.items"
          :key="c.id"
          class="group relative flex items-center"
        >
          <button
            @click="emit('select', c.id)"
            class="w-full text-left px-2.5 py-1.5 rounded-lg text-[0.8125rem] leading-[1.5] border-0 bg-transparent font-sans cursor-pointer truncate transition-colors duration-150"
            :class="
              c.id === currentId
                ? 'bg-[var(--color-surface)] text-[var(--color-ink)]'
                : 'text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)]'
            "
          >
            {{ c.title || "New chat" }}
          </button>
          <button
            @click.stop="emit('delete', c.id)"
            class="absolute right-1 w-6 h-6 flex items-center justify-center rounded bg-transparent border-0 cursor-pointer text-[var(--color-ink-faint)] hover:text-[#dc2626] opacity-0 group-hover:opacity-100 transition-opacity duration-150"
            title="Delete"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>

      <p
        v-if="grouped.length === 0"
        class="mt-6 text-center text-[0.75rem] text-[var(--color-ink-faint)]"
      >
        No conversations yet
      </p>
    </div>

    <!-- Collapsed: spacer to push avatar down -->
    <div v-if="!open" class="flex-1"></div>

    <!-- User section at bottom -->
    <div
      ref="menuRef"
      class="relative shrink-0 border-t border-[var(--color-border)]"
      :class="open ? 'px-3 py-2.5' : 'flex justify-center py-2.5'"
    >
      <!-- Popup menu -->
      <Transition name="menu">
        <div
          v-if="menuOpen"
          class="absolute bottom-full mb-1 left-2 right-2 min-w-[13rem] bg-[var(--color-surface)] border border-[var(--color-border)] rounded-xl shadow-lg overflow-hidden z-10"
          :class="!open && 'left-0 right-auto w-56'"
        >
          <div class="px-3.5 pt-3 pb-2">
            <p class="text-[0.8125rem] font-medium text-[var(--color-ink)] m-0 truncate">
              {{ user?.username }}
            </p>
          </div>

          <div class="px-3.5 pb-3">
            <div class="flex items-center gap-1.5 mb-1.5">
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.8"
                stroke-linecap="round"
                stroke-linejoin="round"
                class="text-[var(--color-ink-muted)] shrink-0"
              >
                <path d="M12 20V10M18 20V4M6 20v-4" />
              </svg>
              <span class="text-[0.75rem] font-medium text-[var(--color-ink-muted)]">Usage</span>
            </div>
            <p class="text-[0.8125rem] tabular-nums text-[var(--color-ink)] m-0">
              ${{ (usage?.spent ?? 0).toFixed(2) }}
              <template v-if="usage?.limit">
                <span class="text-[var(--color-ink-faint)]"> / ${{ usage.limit.toFixed(0) }}</span>
              </template>
            </p>
            <div
              v-if="usage?.limit"
              class="mt-1.5 h-1.5 rounded-full bg-[var(--color-border)] overflow-hidden"
            >
              <div
                class="h-full rounded-full transition-[width] duration-300"
                :class="usagePercent > 90 ? 'bg-[#dc2626]' : 'bg-brand'"
                :style="{ width: usagePercent + '%' }"
              ></div>
            </div>
          </div>

          <div class="border-t border-[var(--color-border)]">
            <button
              @click="menuOpen = false; emit('logout')"
              class="w-full text-left px-3.5 py-2.5 text-[0.8125rem] text-[var(--color-ink-muted)] bg-transparent border-0 font-sans cursor-pointer hover:bg-[var(--color-bg)] hover:text-[var(--color-ink)] transition-colors duration-150 flex items-center gap-2"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.8"
                stroke-linecap="round"
                stroke-linejoin="round"
              >
                <path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9" />
              </svg>
              Log out
            </button>
          </div>
        </div>
      </Transition>

      <!-- Avatar button -->
      <button
        @click.stop="menuOpen = !menuOpen"
        class="flex items-center gap-2.5 bg-transparent border-0 cursor-pointer p-0 w-full rounded-lg transition-colors duration-150"
        :class="open && 'hover:bg-[var(--color-surface)] -mx-1 px-1 py-1'"
      >
        <span
          class="w-7 h-7 rounded-full bg-brand text-white text-[0.75rem] font-semibold flex items-center justify-center shrink-0"
        >
          {{ initial }}
        </span>
        <span
          v-if="open"
          class="text-[0.8125rem] text-[var(--color-ink)] truncate"
        >
          {{ user?.username }}
        </span>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.menu-enter-from,
.menu-leave-to {
  opacity: 0;
  transform: translateY(4px);
}
.menu-enter-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}
.menu-leave-active {
  transition: opacity 0.1s ease, transform 0.1s ease;
}
</style>
