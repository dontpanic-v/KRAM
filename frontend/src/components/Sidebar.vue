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
      class="shrink-0"
      :class="open ? 'px-4 pt-4 pb-2' : 'h-12 flex items-center justify-center'"
    >
      <div v-if="open" class="flex items-center justify-between mb-4">
        <span class="text-[1.3125rem] font-bold tracking-tight text-[var(--color-ink)]">Kram</span>
        <div class="flex items-center gap-1">
          <button
            @click="emit('toggle')"
            class="w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2" /><path d="M9 3v18" />
            </svg>
          </button>
        </div>
      </div>

      <!-- New chat button -->
      <button
        v-if="open"
        @click="emit('new-chat')"
        class="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-[1rem] text-[var(--color-ink-muted)] bg-transparent border-0 font-sans cursor-pointer hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 5v14M5 12h14" />
        </svg>
        New chat
      </button>

      <!-- Collapsed toggle -->
      <button
        v-if="!open"
        @click="emit('toggle')"
        class="w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="18" height="18" rx="2" /><path d="M9 3v18" />
        </svg>
      </button>
    </div>

    <!-- Collapsed: new chat icon -->
    <div v-if="!open" class="flex flex-col items-center gap-1 mt-1">
      <button
        @click="emit('new-chat')"
        class="w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)] hover:bg-[var(--color-surface)] hover:text-[var(--color-ink)] transition-colors duration-150"
        title="New chat"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 5v14M5 12h14" />
        </svg>
      </button>
    </div>

    <!-- Conversation list -->
    <div v-if="open" class="flex-1 overflow-y-auto px-2 pb-3 mt-1">
      <p
        v-if="grouped.length > 0"
        class="text-[0.8125rem] font-medium text-[var(--color-ink-faint)] px-2.5 mb-1 mt-2 select-none uppercase tracking-[0.05em]"
      >
        Recents
      </p>
      <div v-for="group in grouped" :key="group.label" class="mt-3 first:mt-0">
        <p
          class="text-[0.8125rem] font-medium text-[var(--color-ink-faint)] px-2.5 mb-1 select-none"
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
            class="w-full text-left px-2.5 py-2 rounded-lg text-[0.9375rem] leading-[1.5] border-0 bg-transparent font-sans cursor-pointer truncate transition-colors duration-150"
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
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>

      <p
        v-if="grouped.length === 0"
        class="mt-6 text-center text-[0.9375rem] text-[var(--color-ink-faint)]"
      >
        No conversations yet
      </p>
    </div>

    <!-- Collapsed: spacer -->
    <div v-if="!open" class="flex-1"></div>

    <!-- User section — clean inline row like Claude -->
    <div
      ref="menuRef"
      class="relative shrink-0 border-t border-[var(--color-border)]"
      :class="open ? 'px-2 py-2' : 'flex justify-center py-2.5'"
    >
      <!-- Popup menu (only logout + usage) -->
      <Transition name="menu">
        <div
          v-if="menuOpen && open"
          class="absolute bottom-full mb-1.5 left-2 right-2 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-xl shadow-lg overflow-hidden z-10"
        >
          <div class="px-3.5 py-2.5 flex items-center justify-between">
            <span class="text-[0.875rem] text-[var(--color-ink-muted)]">Usage</span>
            <span class="text-[0.9375rem] tabular-nums text-[var(--color-ink)]">
              ${{ (usage?.spent ?? 0).toFixed(2) }}
              <template v-if="usage?.limit">
                <span class="text-[var(--color-ink-faint)]">/ ${{ usage.limit.toFixed(0) }}</span>
              </template>
            </span>
          </div>
          <div class="border-t border-[var(--color-border)]">
            <button
              @click="menuOpen = false; emit('logout')"
              class="w-full text-left px-3.5 py-2.5 text-[0.9375rem] text-[var(--color-ink-muted)] bg-transparent border-0 font-sans cursor-pointer hover:bg-[var(--color-bg)] hover:text-[var(--color-ink)] transition-colors duration-150 flex items-center gap-2"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9" />
              </svg>
              Log out
            </button>
          </div>
        </div>
      </Transition>

      <!-- Avatar row -->
      <button
        @click.stop="menuOpen = !menuOpen"
        class="flex items-center gap-2.5 bg-transparent border-0 cursor-pointer p-0 w-full rounded-lg transition-colors duration-150"
        :class="open && 'hover:bg-[var(--color-surface)] px-2 py-1.5'"
      >
        <span
          class="w-8 h-8 rounded-full bg-brand text-white text-[0.9375rem] font-semibold flex items-center justify-center shrink-0"
        >
          {{ initial }}
        </span>
        <template v-if="open">
          <div class="flex-1 min-w-0 text-left">
            <p class="text-[0.9375rem] font-medium text-[var(--color-ink)] m-0 truncate">{{ user?.username }}</p>
            <p class="text-[0.8125rem] text-[var(--color-ink-faint)] m-0">{{ user?.role || 'user' }}</p>
          </div>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" class="text-[var(--color-ink-faint)] shrink-0">
            <path d="M7 15l5 5 5-5M7 9l5-5 5 5" />
          </svg>
        </template>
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
