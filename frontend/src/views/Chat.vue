<script setup>
import { ref, nextTick, watch, onMounted, onUnmounted } from "vue";
import { useRouter, useRoute } from "vue-router";
import { marked } from "marked";
import DOMPurify from "dompurify";
import PasteChips from "@/components/PasteChips.vue";
import Sidebar from "@/components/Sidebar.vue";
import { auth, logout as doLogout } from "@/auth";

const router = useRouter();
const route = useRoute();
const baseUrl = import.meta.env.VITE_API_URL;

const conversations = ref([]);
const currentConversationId = ref(null);
const isMobile = ref(window.innerWidth < 768);
const sidebarOpen = ref(!isMobile.value);

function onResize() { isMobile.value = window.innerWidth < 768; }
onMounted(() => window.addEventListener("resize", onResize));
onUnmounted(() => window.removeEventListener("resize", onResize));
const usage = ref(null);

// The one place that knows what a dead session means: forget the stale user
// and send the app back to login. Every authenticated fetch below routes
// through this on a 401 so a session that died between page load and the
// user's first action (e.g. a Secure cookie that never actually persisted)
// surfaces immediately instead of silently failing until sendMessage.
function handleAuthFailure() {
  auth.user = null;
  router.push({ name: "login" });
}

async function fetchConversations() {
  try {
    const resp = await fetch(`${baseUrl}/api/conversations`, {
      credentials: "include",
    });
    if (resp.status === 401) return handleAuthFailure();
    if (resp.ok) conversations.value = await resp.json();
  } catch {
    /* best-effort */
  }
}

async function fetchUsage() {
  try {
    const resp = await fetch(`${baseUrl}/api/usage`, {
      credentials: "include",
    });
    if (resp.status === 401) return handleAuthFailure();
    if (resp.ok) usage.value = await resp.json();
  } catch {
    /* best-effort */
  }
}

async function loadConversation(id) {
  try {
    const resp = await fetch(`${baseUrl}/api/conversations/${id}`, {
      credentials: "include",
    });
    if (resp.status === 401) {
      handleAuthFailure();
      return false;
    }
    if (!resp.ok) return false;
    const data = await resp.json();
    currentConversationId.value = id;
    // Render in stable server order, keyed by each row's real database id so
    // the v-for tracks identity (not list position) across re-fetches/polls.
    // The sort is belt-and-suspenders in case the API ever returns rows out
    // of order — the backend already orders by (created_at, id).
    const ordered = data.messages
      .slice()
      .sort((a, b) => (a.id ?? 0) - (b.id ?? 0));
    messages.value = ordered.map((m, i) => ({
      id: m.id ?? `loaded-${i}`,
      role: m.role,
      content: m.content,
      sources: m.sources || [],
      usage: m.usage || null,
      toolGroups: [],
      toolsExpanded: false,
      researching: false,
      researchStart: null,
      researchSeconds: null,
      timestamp: null,
    }));
    await nextTick();
    if (mc.value) mc.value.scrollTop = mc.value.scrollHeight;
    return true;
  } catch {
    return false;
  }
}

async function selectConversation(id) {
  if (id === currentConversationId.value) return;
  // Background any in-flight stream (it keeps generating + saving server-side),
  // then open the chosen conversation and resume its stream if still live.
  abortActiveStream();
  if (await loadConversation(id)) {
    router.replace({ name: "chat", params: { id } });
    if (isMobile.value) sidebarOpen.value = false;
    resumePending(id);
  }
}

function newChat() {
  // Background any in-flight stream — it finishes and saves on its own, and is
  // waiting for you (live or complete) when you reopen that conversation.
  abortActiveStream();
  currentConversationId.value = null;
  messages.value = [];
  userInput.value = "";
  pastedItems.value = [];
  inputError.value = "";
  router.replace({ name: "home" });
}

async function deleteConversation(id) {
  try {
    await fetch(`${baseUrl}/api/conversations/${id}`, {
      method: "DELETE",
      credentials: "include",
    });
    conversations.value = conversations.value.filter((c) => c.id !== id);
    if (currentConversationId.value === id) newChat();
  } catch {
    /* best-effort */
  }
}

marked.setOptions({ breaks: true });

const KHMER_DIGITS = "០១២៣៤៥៦៧៨៩";
const khmerToArabic = (s) =>
  s.replace(/[០-៩]/g, (c) => KHMER_DIGITS.indexOf(c));

const KHMER_LETTERS = "កខគឃងចឆជឈញដឋឌឍណតថទធនបផពភមយរលវសហឡអ";
const khmerLetterToLatin = (c) => {
  const i = KHMER_LETTERS.indexOf(c);
  return i >= 0 && i < 26 ? String.fromCharCode(97 + i) : c;
};

function preprocessKhmer(src) {
  return src
    .replace(/^([០-៩]+)\.\s/gm, (_, d) => khmerToArabic(d) + ". ")
    .replace(/^([កខគឃងចឆជឈញដឋឌឍណតថទធនបផពភមយរលវសហឡអ])\.\s/gm,
      (_, c) => khmerLetterToLatin(c) + ". ")
    .replace(/^(#{1,6})\s*([០-៩]+)\.\s/gm,
      (_, hashes, d) => hashes + " " + khmerToArabic(d) + ". ");
}

const renderMarkdown = (src) => DOMPurify.sanitize(marked(preprocessKhmer(src)));

const messages = ref([]);
const userInput = ref("");
const mc = ref(null);
const isLoading = ref(false);
const wi = ref(null);
const ci = ref(null);

const INPUT_MAX_PX = 240;

const autoResize = (el) => {
  if (!el) return;
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, INPUT_MAX_PX) + "px";
  el.style.overflowY = el.scrollHeight > INPUT_MAX_PX ? "auto" : "hidden";
};

const onInput = (e) => autoResize(e.target);

const resetInputHeights = async () => {
  await nextTick();
  autoResize(wi.value);
  autoResize(ci.value);
};

watch(userInput, () => {
  autoResize(wi.value);
  autoResize(ci.value);
  inputError.value = "";
});

// Long pastes fold into a chip instead of flooding the input. The model
// still receives the full text; the screen never has to lay it out.
const PASTE_FOLD_CHARS = 1000;
const MESSAGE_MAX_CHARS = 200_000;
const pastedItems = ref([]);
const inputError = ref("");

// collapse before slicing, or a newline-heavy paste previews as blank
const pastePreview = (text) => text.replace(/\s+/g, " ").trim().slice(0, 220);

const onPaste = (e) => {
  const text = e.clipboardData?.getData("text/plain") || "";
  if (text.length <= PASTE_FOLD_CHARS) return;
  e.preventDefault();
  // Standard paste semantics replace the selection; folding to a chip
  // must not resurrect text the user meant to overwrite.
  const { selectionStart, selectionEnd, value } = e.target;
  if (selectionStart !== selectionEnd) {
    userInput.value = value.slice(0, selectionStart) + value.slice(selectionEnd);
  }
  inputError.value = "";
  pastedItems.value.push({
    id: Date.now() + Math.random(),
    text,
    preview: pastePreview(text),
  });
};

const removePasted = (id) => {
  pastedItems.value = pastedItems.value.filter((p) => p.id !== id);
  inputError.value = "";
};

// The viewport never chases the stream. The one scroll happens at send
// time: the question slides to the top of the screen and the rest of the
// viewport is reserved for the answer, which fills downward into it.
const turnMinPx = ref(0);

const placeQuestion = async (id) => {
  await nextTick();
  const c = mc.value;
  const el = document.getElementById("m-" + id);
  if (!c || !el) return;
  // Reserve: viewport minus the question itself, its offset, and the gap.
  turnMinPx.value = Math.max(0, c.clientHeight - el.offsetHeight - 92);
  await nextTick(); // the reserved min-height must land before we measure
  const top =
    el.getBoundingClientRect().top - c.getBoundingClientRect().top + c.scrollTop;
  c.scrollTo({ top: top - 16, behavior: "smooth" });
};

// Start typing anywhere and the keystroke lands in the input bar — focusing
// during keydown means the character itself still gets inserted.
const onGlobalKeydown = (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key.length !== 1) return; // printable keys only
  const tag = document.activeElement?.tagName;
  if (tag === "TEXTAREA" || tag === "INPUT") return;
  const el = ci.value || wi.value;
  if (el && !el.disabled) el.focus();
};

async function awaitPendingResponse(convId) {
  const msgs = messages.value;
  if (!msgs.length) return;
  const last = msgs[msgs.length - 1];
  // A finalized assistant turn always carries usage — that, not the presence
  // of text, is the reliable "this turn is done" signal. (Relying on order
  // here is now safe: the backend returns messages in deterministic order.)
  if (last.role === "assistant" && last.usage) return;

  // Ensure there's an assistant bubble to fill
  let assistantIdx = msgs.length - 1;
  if (last.role === "user") {
    messages.value.push({
      id: "pending-" + Date.now(),
      role: "assistant",
      content: "",
      sources: [],
      usage: null,
      toolGroups: [],
      toolsExpanded: false,
      researching: false,
      researchStart: null,
      researchSeconds: null,
      timestamp: null,
    });
    assistantIdx = messages.value.length - 1;
  }

  isLoading.value = true;
  for (let attempt = 0; attempt < 60; attempt++) {
    await new Promise((r) => setTimeout(r, 1000));
    if (currentConversationId.value !== convId) break;
    try {
      const resp = await fetch(`${baseUrl}/api/conversations/${convId}`, {
        credentials: "include",
      });
      if (!resp.ok) break;
      const data = await resp.json();
      const lastMsg = data.messages[data.messages.length - 1];
      if (lastMsg && lastMsg.role === "assistant") {
        const msg = messages.value[assistantIdx];
        if (lastMsg.content) msg.content = lastMsg.content;
        msg.sources = lastMsg.sources || [];
        msg.usage = lastMsg.usage || null;
        if (lastMsg.usage) break;
      }
    } catch {
      break;
    }
  }
  isLoading.value = false;
}

onMounted(async () => {
  window.addEventListener("keydown", onGlobalKeydown);
  fetchConversations();
  fetchUsage();
  const routeId = route.params.id;
  if (routeId) {
    const ok = await loadConversation(routeId);
    if (!ok) router.replace({ name: "home" });
    else resumePending(routeId);
  }
});
onUnmounted(() => {
  window.removeEventListener("keydown", onGlobalKeydown);
  stopTicker();
});

// --- streaming engine -------------------------------------------------------
// A generation streams into a message OBJECT captured by reference (never a
// list position), so the user can navigate away and the tokens never land in
// the wrong conversation. activeController tracks the current foreground stream
// so navigating away can abort the client read — the server keeps generating
// and saving on its own (decoupled background thread), so nothing is lost.
let activeController = null;
const NARRATION_MAX = 400;

function freshAssistantPlaceholder() {
  return {
    id: "pending-" + Date.now(),
    role: "assistant",
    content: "",
    sources: [],
    usage: null,
    toolGroups: [],
    toolsExpanded: false,
    researching: false,
    researchStart: null,
    researchSeconds: null,
    timestamp: null,
  };
}

// Wipe an existing message's streamed fields so a resume replay rebuilds it
// cleanly (the server replays the whole turn from the beginning).
function resetStreamedFields(m) {
  m.content = "";
  m.sources = [];
  m.toolGroups = [];
  m.toolsExpanded = false;
  m.researching = false;
  m.researchStart = null;
  m.researchSeconds = null;
  m.isError = false;
  m.usage = null;
}

function toolStartOn(msg, event) {
  const step = {
    toolId: event.tool_id,
    tool: event.tool,
    label: (toolLabels[event.tool] || ["Working"])[0],
    input: event.input || {},
    status: "running",
    startTick: tick.value,
    summary: null,
  };
  const groups = msg.toolGroups;
  const current = groups[groups.length - 1];
  if (groupStarters.has(event.tool) || !current) {
    groups.push({
      label: step.label,
      tool: event.tool,
      input: step.input,
      status: "running",
      steps: [step],
    });
  } else {
    current.steps.push(step);
    current.status = "running";
  }
}

function toolDoneOn(msg, event) {
  for (const group of msg.toolGroups) {
    const step = group.steps.find((s) => s.toolId === event.tool_id);
    if (step) {
      step.status = event.is_error ? "error" : "done";
      step.summary = event.summary;
      if (group.steps.every((s) => s.status !== "running"))
        group.status = "done";
      break;
    }
  }
}

// Apply one parsed SSE event to a target assistant message. ctx carries the
// per-stream narration buffer ({ pending }); hooks.onConversationId fires when
// a brand-new conversation gets its id.
function applyStreamEvent(event, msg, ctx, hooks = {}) {
  switch (event.type) {
    case "conversation_id":
      hooks.onConversationId?.(event.conversation_id);
      break;
    case "sources":
      msg.sources = event.sources;
      break;
    case "content":
      // Text mid-research is buffered: short bursts are narration for the
      // research card; past NARRATION_MAX we treat it as the real answer.
      if (msg.researching) {
        ctx.pending += event.text;
        if (ctx.pending.length > NARRATION_MAX) {
          msg.researching = false;
          msg.content += ctx.pending;
          ctx.pending = "";
        }
      } else {
        msg.content += event.text;
      }
      break;
    case "tool_start": {
      // Text gathered before a tool call is research narration, not the
      // answer — fold it into the card and clear the stage.
      const note = (msg.content + ctx.pending).trim();
      if (note) msg.toolGroups.push({ note, status: "done", steps: [] });
      msg.content = "";
      ctx.pending = "";
      if (!msg.researchStart) msg.researchStart = Date.now();
      msg.researching = true;
      toolStartOn(msg, event);
      break;
    }
    case "tool_done":
      toolDoneOn(msg, event);
      msg.synthTick = tick.value;
      if (msg.researchStart)
        msg.researchSeconds = Math.max(
          1,
          Math.round((Date.now() - msg.researchStart) / 1000),
        );
      break;
    case "usage":
      msg.usage = {
        input_tokens: event.input_tokens,
        output_tokens: event.output_tokens,
        cache_read: event.cache_read_input_tokens || 0,
        cache_write: event.cache_creation_input_tokens || 0,
      };
      break;
    case "done":
      msg.researching = false;
      msg.content += ctx.pending; // a short final answer may sit in the buffer
      ctx.pending = "";
      break;
    case "error":
      msg.researching = false;
      msg.toolGroups.forEach((g) => {
        if (g.status === "running") g.status = "error";
        g.steps.forEach((s) => {
          if (s.status === "running") s.status = "error";
        });
      });
      {
        // Append, never assign: a mid-run failure must not destroy the partial
        // answer already on screen. Only an answerless message is a pure error.
        const notice = `Error: ${event.message}`;
        msg.isError = !msg.content;
        msg.content = msg.content ? `${msg.content}\n\n*${notice}*` : notice;
      }
      break;
  }
}

// Read an SSE response body, invoking onEvent for each parsed `data:` frame.
async function consumeSSE(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop();
    for (const frame of frames) {
      if (!frame.startsWith("data: ")) continue;
      onEvent(JSON.parse(frame.slice(6)));
    }
  }
}

// Background the foreground stream: abort the client read (the server keeps
// generating + saving) and free the composer so a new chat is usable.
function abortActiveStream() {
  if (activeController) {
    const c = activeController;
    activeController = null; // clear first so the aborted stream's finally is a no-op
    c.abort();
  }
  isLoading.value = false;
  stopTicker();
}

// Reconnect to an in-flight generation for convId and stream its remaining
// tokens straight into the on-screen message. Falls back to the database poll
// when nothing is live (already finished, or running on another worker).
async function resumePending(convId) {
  const msgs = messages.value;
  if (!msgs.length) return;
  const last = msgs[msgs.length - 1];
  if (last.role === "assistant" && last.usage) return; // already finalized

  let target;
  if (last.role === "assistant") {
    target = last;
  } else {
    msgs.push(freshAssistantPlaceholder());
    target = msgs[msgs.length - 1];
  }

  const controller = new AbortController();
  activeController = controller;
  isLoading.value = true;
  startTicker();
  const ctx = { pending: "" };
  let live = false;
  try {
    const resp = await fetch(`${baseUrl}/api/chat/stream/${convId}/live`, {
      credentials: "include",
      signal: controller.signal,
    });
    if (!resp.ok) throw new Error("resume unavailable");
    await consumeSSE(resp, (event) => {
      if (event.type === "idle") return; // nothing generating right now
      if (!live) {
        // First live event: discard the partial the DB load placed here and
        // let the replay rebuild the turn, so content is never double-printed.
        live = true;
        resetStreamedFields(target);
      }
      applyStreamEvent(event, target, ctx);
    });
  } catch {
    /* fall through to the poll fallback below */
  } finally {
    if (activeController === controller) {
      activeController = null;
      isLoading.value = false;
      stopTicker();
    }
  }

  // Nothing was streaming live and the user didn't navigate away — use the
  // existing DB poll so a just-finished or cross-worker answer still resolves.
  if (!live && !controller.signal.aborted) {
    await awaitPendingResponse(convId);
  }
}

async function sendMessage() {
  if (!userInput.value.trim() && pastedItems.value.length === 0) return;
  if (isLoading.value) return;

  const userMessage = userInput.value.trim();
  const attachments = pastedItems.value.map((p) => ({
    preview: p.preview,
    text: p.text,
    expanded: false,
  }));
  // What the model sees: pasted material first, the typed question after.
  const fullMessage = [...attachments.map((a) => a.text), userMessage]
    .filter(Boolean)
    .join("\n\n");

  // The backend rejects oversized messages with a bare 422; catching it
  // here turns that into an explanation the user can act on.
  if (fullMessage.length > MESSAGE_MAX_CHARS) {
    inputError.value = `Message is ${fullMessage.length.toLocaleString()} characters; the limit is ${MESSAGE_MAX_CHARS.toLocaleString()}. Remove or shorten a pasted item.`;
    return;
  }
  inputError.value = "";

  const userMsgId = Date.now().toString();
  messages.value.push({
    id: userMsgId,
    role: "user",
    content: userMessage,
    attachments,
    fullContent: fullMessage,
    timestamp: new Date().toISOString(),
  });

  // The assistant turn goes in immediately — its reserved min-height is
  // what gives the question room to slide to the top of the screen.
  messages.value.push({
    id: (Date.now() + 1).toString(),
    role: "assistant",
    content: "",
    sources: [],
    toolGroups: [],
    toolsExpanded: false,
    researching: false,
    researchStart: null,
    researchSeconds: null,
    usage: null,
    timestamp: new Date().toISOString(),
  });
  const assistantMsg = messages.value[messages.value.length - 1];

  userInput.value = "";
  pastedItems.value = [];
  const controller = new AbortController();
  activeController = controller;
  isLoading.value = true;
  startTicker();
  await resetInputHeights();

  placeQuestion(userMsgId);

  const ctx = { pending: "" };

  try {
    const body = { message: fullMessage };
    if (currentConversationId.value) {
      body.conversation_id = currentConversationId.value;
    }

    const response = await fetch(`${baseUrl}/api/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(body),
      signal: controller.signal,
    });

    if (response.status === 401) {
      handleAuthFailure();
      return;
    }
    if (!response.ok) throw new Error(`Server error: ${response.status}`);

    await consumeSSE(response, (event) =>
      applyStreamEvent(event, assistantMsg, ctx, {
        onConversationId: (id) => {
          // Adopt the new conversation's URL only if the user is still on the
          // screen they sent from (a fresh "New chat"). If they've navigated
          // away, leave their view alone — the answer keeps saving server-side.
          if (controller.signal.aborted) return;
          if (currentConversationId.value == null && route.params.id == null) {
            currentConversationId.value = id;
            router.replace({ name: "chat", params: { id } });
          }
        },
      }),
    );
  } catch {
    if (controller.signal.aborted) return; // backgrounded — the server saves
    const errorText = "Sorry, I could not reach the server. Please try again";
    assistantMsg.researching = false;
    assistantMsg.toolGroups.forEach((g) => {
      if (g.status === "running") g.status = "error";
      g.steps.forEach((s) => {
        if (s.status === "running") s.status = "error";
      });
    });
    assistantMsg.isError = !assistantMsg.content;
    assistantMsg.content = assistantMsg.content
      ? `${assistantMsg.content}\n\n*${errorText}*`
      : errorText;
  } finally {
    if (activeController === controller) {
      activeController = null;
      isLoading.value = false;
      stopTicker();
    }
    fetchConversations();
    fetchUsage();
  }
}

// Status verbs per phase: the original word leads, then the entertaining
// variants rotate in while the phase runs long.
const toolLabels = {
  law_index: ["Browsing law", "Scanning sections", "Checking the index"],
  law_read: ["Reading law", "Studying provisions", "Reviewing articles"],
  list_laws: ["Checking database", "Reviewing laws", "Scanning legal corpus"],
};

const SYNTH_LABELS = [
  "Synthesizing",
  "Composing the answer",
  "Connecting the provisions",
  "Drafting the response",
];

// The ticker that drives word rotation — one beat every 2.6 seconds while
// a response streams. Each step remembers the beat it started on, so its
// rotation always begins at the original word.
const tick = ref(0);
let tickTimer = null;
const startTicker = () => {
  tick.value = 0;
  tickTimer = setInterval(() => tick.value++, 2600);
};
const stopTicker = () => {
  clearInterval(tickTimer);
  tickTimer = null;
};

const groupStarters = new Set([
  "list_laws",
  "law_index",
]);

const isToolsRunning = (msg) =>
  msg.toolGroups?.some((g) => g.status === "running") || false;

const runningStep = (msg) => {
  const running = (msg.toolGroups || []).find((g) => g.status === "running");
  return running?.steps.find((s) => s.status === "running") || null;
};

// Live detail shown beside the verb: the query being searched, the domain
// being read, or the machine being looked up.
const phaseDetail = (msg) => {
  const step = runningStep(msg);
  if (!step) return "";
  const inp = step.input || {};
  if (step.tool === "law_index" || step.tool === "law_read")
    return inp.law_name || "";
  return "";
};

const toolsSummaryLabel = (msg) => {
  const groups = msg.toolGroups || [];
  const step = runningStep(msg);
  if (step) {
    const labels = toolLabels[step.tool] || ["Working"];
    return labels[(tick.value - (step.startTick || 0)) % labels.length];
  }
  if (msg.researching)
    return SYNTH_LABELS[(tick.value - (msg.synthTick || 0)) % SYNTH_LABELS.length];

  const hasLaw = groups.some(
    (g) => g.tool === "law_index" || g.tool === "law_read",
  );
  const hasInventory = groups.some((g) => g.tool === "list_laws");

  if (!hasLaw && !hasInventory) return "Researched";
  return hasLaw ? "Searched legal texts" : "Checked database";
};

const sessionCost = ref(0);
const sessionSaved = ref(0);
watch(messages, () => {
  let cost = 0;
  let noCacheCost = 0;
  for (const m of messages.value) {
    if (!m.usage) continue;
    const cr = m.usage.cache_read || 0;
    const cw = m.usage.cache_write || 0;
    const uncached = m.usage.input_tokens;
    const out = m.usage.output_tokens;
    cost += (uncached * 1.00 + cw * 2.00 + cr * 0.10 + out * 5.00) / 1_000_000;
    noCacheCost += ((uncached + cw + cr) * 1.00 + out * 5.00) / 1_000_000;
  }
  sessionCost.value = cost;
  sessionSaved.value = Math.max(0, noCacheCost - cost);
}, { deep: true });

const handleLogout = async () => {
  await doLogout();
  router.push({ name: "login" });
};

const greeting = (() => {
  const h = new Date().getHours();
  const name = auth.user?.username;
  const time = h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  return name ? `${time}, ${name}` : time;
})();

const suggestions = [
  {
    label: "My landlord won't return my deposit. What does the law say?",
    icon: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-4 0h4",
  },
  {
    label: "I got fired without notice. What are my rights?",
    icon: "M21 13.255A23.931 23.931 0 0112 15c-3.183 0-6.22-.62-9-1.745M16 6V4a2 2 0 00-2-2h-4a2 2 0 00-2 2v2m4 6h.01M5 20h14a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z",
  },
  {
    label: "What are the conditions to file for divorce in Cambodia?",
    icon: "M4.318 6.318a4.5 4.5 0 000 6.364L12 20.364l7.682-7.682a4.5 4.5 0 00-6.364-6.364L12 7.636l-1.318-1.318a4.5 4.5 0 00-6.364 0z",
  },
  {
    label: "Someone stole my motorbike. What penalties do they face?",
    icon: "M12 9v2m0 4h.01M5.07 19H19a2 2 0 001.75-2.96l-6.93-12a2 2 0 00-3.5 0l-6.93 12A2 2 0 005.07 19z",
  },
];
</script>

<template>
  <div
    class="font-sans antialiased h-dvh overflow-hidden bg-[var(--color-bg)] text-[var(--color-ink)] flex"
  >
    <Sidebar
      :conversations="conversations"
      :currentId="currentConversationId"
      :open="sidebarOpen"
      :user="auth.user"
      :usage="usage"
      @toggle="sidebarOpen = !sidebarOpen"
      @new-chat="newChat"
      @select="selectConversation"
      @delete="deleteConversation"
      @logout="handleLogout"
    />
    <div
      v-if="sidebarOpen && isMobile"
      class="fixed inset-0 z-30 bg-black/30"
      @click="sidebarOpen = false"
    ></div>

    <div class="flex-1 min-w-0 flex flex-col">
      <!-- Nav bar — always visible -->
      <nav
        class="shrink-0 h-11 sm:h-12 flex items-center justify-between px-2 sm:px-6 border-b border-[var(--color-border)]"
      >
        <div class="flex items-center gap-2 text-brand">
          <button
            @click="sidebarOpen = !sidebarOpen"
            class="md:hidden w-8 h-8 flex items-center justify-center rounded-lg bg-transparent border-0 cursor-pointer text-[var(--color-ink-muted)]"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
          <span class="poly-mini-static shrink-0"></span>
          <span
            class="text-[0.9375rem] font-bold tracking-[0.12em] uppercase text-[var(--color-ink)] hidden sm:inline"
          >
            Kram
          </span>
        </div>
        <span
          v-if="sessionCost > 0"
          class="text-[0.8125rem] text-[var(--color-ink-faint)] tabular-nums"
        >
          ${{ sessionCost.toFixed(4) }}
          <span v-if="sessionSaved > 0" class="text-emerald-400 hidden sm:inline">(-${{ sessionSaved.toFixed(4) }})</span>
        </span>
      </nav>

      <!-- Content area -->
        <div
          v-if="messages.length === 0"
          key="welcome"
          class="flex-1 flex flex-col bg-[var(--color-bg)]"
        >
          <div
            class="flex-1 flex flex-col items-center justify-center px-4 sm:px-6 pb-10 sm:pb-20 w-full max-w-[40rem] mx-auto"
          >
          <h1
            class="flex items-center gap-2.5 font-normal tracking-[-0.015em] leading-[1.2] text-[clamp(1.75rem,3vw,2.4rem)] text-[var(--color-ink)] mb-6"
          >
            <span class="poly-loader shrink-0"></span>
            {{ greeting }}
          </h1>

          <div
            class="w-full bg-[var(--color-surface)] border border-[var(--color-border)] rounded-2xl p-4 pb-2.5 transition-colors duration-150 focus-within:border-brand"
          >
            <PasteChips :items="pastedItems" @remove="removePasted" />
            <p
              v-if="inputError"
              class="m-0 mb-2 text-[0.875rem] leading-[1.5] text-[#dc2626]"
            >
              {{ inputError }}
            </p>
            <textarea
              ref="wi"
              v-model="userInput"
              @input="onInput"
              @paste="onPaste"
              @keydown.enter.exact.prevent="sendMessage"
              :disabled="isLoading"
              placeholder="How can I help you today?"
              rows="3"
              class="block w-full bg-transparent resize-none outline-none border-0 font-sans text-[1.125rem] leading-[1.65] text-[var(--color-ink)] placeholder:text-[var(--color-ink-muted)] max-h-[15rem] overflow-y-hidden"
            ></textarea>
            <div
              class="flex items-center justify-between mt-2.5 pt-2 border-t border-[var(--color-border)]"
            >
              <span
                class="text-[0.8125rem] tracking-[0.02em] select-none text-[var(--color-ink-faint)] hidden sm:inline"
              >
                Kram · Cambodian Legal Intelligence
              </span>
              <button
                @click="sendMessage"
                :disabled="isLoading"
                class="w-[1.875rem] h-[1.875rem] rounded-full flex items-center justify-center shrink-0 ml-auto bg-brand text-white border-0 cursor-pointer transition-colors duration-[120ms] hover:bg-brand-dim disabled:opacity-35 disabled:cursor-not-allowed"
              >
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2.5"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            </div>
          </div>

          <div class="flex gap-2 flex-wrap justify-center mt-4 max-sm:flex-col max-sm:items-stretch">
            <button
              v-for="s in suggestions"
              :key="s.label"
              @click="userInput = s.label"
              class="flex items-center gap-1.5 px-3 sm:px-3.5 py-1.5 rounded-full border border-[var(--color-border)] bg-transparent font-sans text-[0.875rem] sm:text-[0.9375rem] cursor-pointer text-[var(--color-ink-muted)] transition-colors duration-[120ms] hover:border-brand hover:text-[var(--color-ink)] text-left"
            >
              <svg
                width="13"
                height="13"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.8"
                stroke-linecap="round"
                stroke-linejoin="round"
              >
                <path :d="s.icon" />
              </svg>
              {{ s.label }}
            </button>
          </div>
        </div>
      </div>

      <div v-else key="chat" class="flex-1 min-h-0 flex flex-col bg-[var(--color-bg)]">
        <div class="flex-1 overflow-y-auto px-3 sm:px-6 py-4 sm:py-8" ref="mc">
          <TransitionGroup
            name="msg"
            tag="div"
            class="max-w-[44rem] mx-auto flex flex-col gap-5 sm:gap-7"
          >
            <div
              v-for="msg in messages"
              :key="msg.id"
              :id="'m-' + msg.id"
              class="flex"
              :class="msg.role === 'user' ? 'justify-end' : 'justify-start'"
              :style="
                msg.role === 'assistant' &&
                msg.id === messages[messages.length - 1]?.id
                  ? { minHeight: turnMinPx + 'px' }
                  : null
              "
            >
              <template v-if="msg.role === 'user'">
                <div class="flex flex-col items-end gap-1.5 max-w-[85%] sm:max-w-[68%]">
                  <!-- Pasted text folds into chips; click one to unfold it -->
                  <div
                    v-if="msg.attachments && msg.attachments.length"
                    class="flex flex-wrap gap-2 justify-end"
                  >
                    <button
                      v-for="(a, ai) in msg.attachments"
                      :key="ai"
                      @click="a.expanded = !a.expanded"
                      class="w-44 text-left rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-2.5 cursor-pointer font-sans transition-colors duration-150 hover:border-brand/40"
                    >
                      <p
                        class="m-0 text-[0.625rem] leading-[1.6] text-[var(--color-ink-faint)] line-clamp-5 break-words"
                      >
                        {{ a.preview }}
                      </p>
                      <span
                        class="inline-block mt-2 px-1.5 py-px rounded border border-[var(--color-border)] text-[0.625rem] font-semibold tracking-[0.08em] uppercase text-[var(--color-ink-faint)]"
                      >
                        Pasted
                      </span>
                    </button>
                  </div>
                  <template v-for="(a, ai) in msg.attachments" :key="'x-' + ai">
                    <div
                      v-if="a.expanded"
                      class="w-full max-h-64 overflow-y-auto rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-3 text-[0.875rem] leading-[1.6] text-[var(--color-ink-muted)] whitespace-pre-wrap break-words"
                    >{{ a.text }}</div>
                  </template>
                  <div
                    v-if="msg.content"
                    class="bg-brand text-white px-4 py-2.5 rounded-[1.125rem] rounded-br-[0.25rem] text-[1.0625rem] leading-[1.65]"
                  >
                    {{ msg.content }}
                  </div>
                </div>
              </template>

              <template v-else>
                <div class="max-w-full sm:max-w-[84%]">
                  <!-- Research activity — closed by default; the header
                       narrates live progress, click to see the step timeline -->
                  <div
                    v-if="msg.toolGroups && msg.toolGroups.length"
                    class="research-card mb-3"
                  >
                    <button
                      @click="msg.toolsExpanded = !msg.toolsExpanded"
                      class="inline-flex items-center gap-2.5 py-1.5 px-2 -ml-2 rounded-lg bg-transparent hover:bg-black/[0.04] text-left cursor-pointer border-0 font-sans transition-colors duration-150"
                    >
                      <span
                        v-if="msg.researching || isToolsRunning(msg)"
                        class="poly-mini shrink-0"
                      ></span>
                      <svg
                        v-else
                        class="w-[14px] h-[14px] text-brand shrink-0"
                        viewBox="0 0 24 24" fill="none"
                        stroke="currentColor" stroke-width="2"
                        stroke-linecap="round" stroke-linejoin="round"
                      >
                        <path d="M20 6L9 17l-5-5" />
                      </svg>

                      <span class="word-box">
                        <Transition name="word">
                          <span
                            :key="toolsSummaryLabel(msg)"
                            class="text-[1rem] font-medium whitespace-nowrap"
                            :class="msg.researching ? 'shimmer-text' : 'text-[var(--color-ink)]'"
                          >{{ toolsSummaryLabel(msg) }}</span>
                        </Transition>
                      </span>

                      <span
                        v-if="msg.researching && phaseDetail(msg)"
                        class="text-[0.9375rem] text-[var(--color-ink-faint)] truncate max-w-[15rem]"
                      >{{ phaseDetail(msg) }}</span>

                      <span
                        v-if="!msg.researching && msg.researchSeconds"
                        class="text-[0.875rem] text-[var(--color-ink-faint)] tabular-nums"
                      >{{ msg.researchSeconds }}s</span>

                      <svg
                        class="w-3 h-3 text-[var(--color-ink-faint)] shrink-0 transition-transform duration-200"
                        :class="{ 'rotate-90': msg.toolsExpanded }"
                        viewBox="0 0 24 24" fill="none"
                        stroke="currentColor" stroke-width="2.5"
                        stroke-linecap="round" stroke-linejoin="round"
                      >
                        <path d="M9 18l6-6-6-6" />
                      </svg>
                    </button>

                    <!-- Expanded: step timeline (CSS grid slide animation) -->
                    <div
                      class="tool-panel"
                      :class="{ expanded: msg.toolsExpanded }"
                    >
                      <div class="overflow-hidden">
                        <div class="pt-1.5 pb-1">
                          <div class="relative flex flex-col">
                            <div class="absolute left-[5px] top-2.5 bottom-2.5 w-px bg-[var(--color-border-soft)]"></div>

                            <template v-for="group in msg.toolGroups" :key="group">
                              <!-- narration the model wrote between tool calls -->
                              <div
                                v-if="group.note"
                                class="tool-step note pl-[22px] py-1 pr-2 text-[0.9375rem] leading-[1.6] text-[var(--color-ink-faint)]"
                                v-html="renderMarkdown(group.note)"
                              ></div>

                              <template v-for="step in group.steps" :key="step.toolId">
                                <div class="tool-step relative flex items-center gap-2 min-w-0 py-[3px] pl-[22px] text-[1rem] leading-[1.5]">
                                  <span class="absolute left-0 top-1/2 -translate-y-1/2 flex w-[11px] h-[11px] items-center justify-center rounded-full bg-[var(--color-bg)]">
                                    <span v-if="step.status === 'running'" class="node node-live"></span>
                                    <span v-else-if="step.status === 'done'" class="node node-done"></span>
                                    <span v-else class="node node-error"></span>
                                  </span>
                                  <span class="text-[var(--color-ink-mid)] shrink-0">{{ step.label }}</span>
                                  <span v-if="step.input.law_name" class="text-[var(--color-ink-faint)] truncate">{{ step.input.law_name }}</span>
                                </div>
                              </template>
                            </template>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  <Transition name="fold">
                  <div
                    v-if="msg.content"
                    class="msg-content m-0 text-[1.125rem] sm:text-[1.0625rem] leading-[1.75] text-[var(--color-ink)] [&_p]:mb-4 [&_p:last-child]:mb-0 [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:mb-4 [&_ol]:list-decimal [&_ol]:pl-5 [&_ol]:mb-4 [&_li]:mb-1 [&_strong]:font-semibold [&_h1]:text-[1.4375rem] [&_h1]:font-bold [&_h1]:mt-6 [&_h1]:mb-2 [&_h2]:text-[1.3125rem] [&_h2]:font-bold [&_h2]:mt-4 [&_h2]:mb-2 [&_h3]:text-[1.125rem] [&_h3]:font-bold [&_h3]:mt-3 [&_h3]:mb-1.5 [&_blockquote]:border-l-[3px] [&_blockquote]:border-brand/30 [&_blockquote]:pl-4 [&_blockquote]:text-[var(--color-ink-muted)] [&_blockquote]:my-4 [&_hr]:border-[var(--color-border-soft)] [&_hr]:my-4 [&_code]:bg-black/10 [&_code]:px-1 [&_code]:rounded [&_code]:font-mono [&_code]:text-[0.85em] [&_pre]:rounded-lg [&_pre]:p-3 sm:[&_pre]:p-4 [&_pre]:my-4 [&_pre]:overflow-x-auto [&_pre_code]:bg-transparent [&_pre_code]:p-0 [&_table]:w-full [&_table]:border-collapse [&_table]:my-4 [&_table]:text-[0.9375rem] [&_th]:bg-[var(--color-bg)] [&_th]:text-left [&_th]:font-semibold [&_th]:px-2 sm:[&_th]:px-3 [&_th]:py-2 [&_th]:border [&_th]:border-[var(--color-border-soft)] [&_td]:px-2 sm:[&_td]:px-3 [&_td]:py-2 [&_td]:border [&_td]:border-[var(--color-border-soft)]"
                    v-html="renderMarkdown(msg.content)"
                  ></div>
                  </Transition>

                  <!-- Polygon below the text — slides down as the stream grows -->
                  <div
                    v-if="
                      isLoading &&
                      !msg.researching &&
                      msg.id === messages[messages.length - 1]?.id
                    "
                    class="poly-wrap flex items-center py-2"
                  >
                    <span class="poly-loader"></span>
                  </div>

                  <details
                    v-if="msg.sources && msg.sources.length"
                    class="mt-3 pt-2.5 border-t border-[var(--color-border-soft)] group"
                  >
                    <summary
                      class="text-[0.8125rem] font-semibold tracking-[0.06em] uppercase text-[var(--color-ink-faint)] cursor-pointer select-none list-none flex items-center gap-1"
                    >
                      <svg
                        class="w-3 h-3 transition-transform duration-150 group-open:rotate-90"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2.5"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                      >
                        <path d="M9 18l6-6-6-6" />
                      </svg>
                      Sources ({{ msg.sources.length }})
                    </summary>
                    <ul class="list-none p-0 m-0 mt-1.5 flex flex-col gap-1">
                      <li
                        v-for="(src, idx) in msg.sources"
                        :key="idx"
                        class="text-[0.9375rem] leading-[1.5] text-[var(--color-ink-muted)]"
                      >
                        <template v-if="src.law_name">
                          <span
                            class="text-[0.8125rem] font-semibold uppercase tracking-[0.04em] text-[var(--color-ink-faint)] mr-1"
                            >Law</span
                          >
                          {{ src.law_name }} · {{ src.section_title }} ·
                          p.{{ src.page_number }}
                        </template>
                      </li>
                    </ul>
                  </details>

                  <div
                    v-if="msg.usage"
                    class="mt-1.5 flex items-center gap-2 sm:gap-3 flex-wrap text-[0.75rem] sm:text-[0.8125rem] text-[var(--color-ink-faint)] tabular-nums"
                  >
                    <span>{{ msg.usage.input_tokens.toLocaleString() }} in</span>
                    <span>{{ msg.usage.output_tokens.toLocaleString() }} out</span>
                    <span v-if="msg.usage.cache_read" class="text-emerald-400 hidden sm:inline">{{ msg.usage.cache_read.toLocaleString() }} cached</span>
                    <span v-if="msg.usage.cache_write" class="text-amber-400 hidden sm:inline">{{ msg.usage.cache_write.toLocaleString() }} written</span>
                    <span>${{ ((msg.usage.input_tokens * 1.00 + (msg.usage.cache_write || 0) * 2.00 + (msg.usage.cache_read || 0) * 0.10 + msg.usage.output_tokens * 5.00) / 1_000_000).toFixed(4) }}</span>
                  </div>

                  <div
                    v-if="
                      msg.content &&
                      !msg.isError &&
                      (!msg.sources || !msg.sources.length) &&
                      !(
                        isLoading &&
                        msg.id === messages[messages.length - 1]?.id
                      )
                    "
                    class="mt-2 text-[0.875rem] text-[var(--color-ink-faint)] italic"
                  >
                    Answered from general legal knowledge
                  </div>
                </div>
              </template>
            </div>
          </TransitionGroup>
        </div>

        <div class="shrink-0 px-3 sm:px-6 py-2 sm:py-3.5 pb-3 sm:pb-5 bg-[var(--color-bg)]">
          <div
            class="w-full max-w-[44rem] mx-auto bg-[var(--color-surface)] border border-[var(--color-border-soft)] max-sm:border-[var(--color-border)] rounded-2xl px-3.5 py-2.5 sm:py-3 transition-colors duration-150 focus-within:border-brand"
          >
            <PasteChips :items="pastedItems" @remove="removePasted" />
            <p
              v-if="inputError"
              class="m-0 mb-2 text-[0.875rem] leading-[1.5] text-[#dc2626]"
            >
              {{ inputError }}
            </p>
            <div class="flex items-end gap-2">
              <textarea
                ref="ci"
                v-model="userInput"
                @input="onInput"
                @paste="onPaste"
                @keydown.enter.exact.prevent="sendMessage"
                placeholder="Ask about Cambodian law..."
                rows="1"
                class="block flex-1 min-h-[1.75rem] bg-transparent resize-none outline-none border-0 font-sans text-[1.125rem] leading-[1.65] text-[var(--color-ink)] placeholder:text-[var(--color-ink-muted)] max-h-[15rem] overflow-y-hidden"
              ></textarea>
              <button
                @click="sendMessage"
                :disabled="isLoading"
                class="w-8 h-8 rounded-full flex items-center justify-center shrink-0 bg-brand text-white border-0 cursor-pointer transition-colors duration-[120ms] hover:bg-brand-dim disabled:opacity-35 disabled:cursor-not-allowed"
              >
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2.5"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Polygon loader — a brand-colored shape that morphs hexagon, diamond,
   triangle while spinning, waiting for the first token */
.poly-wrap {
  animation: fade-in 0.5s ease;
}
.poly-loader {
  width: 28px;
  height: 28px;
  background: linear-gradient(
    135deg,
    var(--color-brand-soft) 0%,
    var(--color-brand) 55%,
    var(--color-brand-deep) 100%
  );
  clip-path: polygon(50% 0%, 93% 25%, 93% 75%, 50% 100%, 7% 75%, 7% 25%);
  animation:
    poly-morph 3.6s ease-in-out infinite,
    poly-spin 8s linear infinite,
    poly-breathe 3.6s ease-in-out infinite;
}
@keyframes poly-morph {
  0%,
  100% {
    clip-path: polygon(50% 0%, 93% 25%, 93% 75%, 50% 100%, 7% 75%, 7% 25%);
  }
  33% {
    clip-path: polygon(50% 0%, 100% 50%, 100% 50%, 50% 100%, 0% 50%, 0% 50%);
  }
  66% {
    clip-path: polygon(50% 0%, 100% 100%, 100% 100%, 50% 100%, 0% 100%, 0% 100%);
  }
}
@keyframes poly-spin {
  to {
    transform: rotate(360deg);
  }
}
@keyframes poly-breathe {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

/* Static polygon for the nav bar — no animation */
.poly-mini-static {
  display: inline-block;
  width: 14px;
  height: 14px;
  background: linear-gradient(
    135deg,
    var(--color-brand-soft) 0%,
    var(--color-brand) 55%,
    var(--color-brand-deep) 100%
  );
  clip-path: polygon(50% 0%, 93% 25%, 93% 75%, 50% 100%, 7% 75%, 7% 25%);
}

/* The same polygon, scaled down: the status mark on the research row */
.poly-mini {
  display: inline-block;
  width: 14px;
  height: 14px;
  background: linear-gradient(
    135deg,
    var(--color-brand-soft) 0%,
    var(--color-brand) 55%,
    var(--color-brand-deep) 100%
  );
  clip-path: polygon(50% 0%, 93% 25%, 93% 75%, 50% 100%, 7% 75%, 7% 25%);
  animation:
    poly-morph 3.6s ease-in-out infinite,
    poly-spin 8s linear infinite,
    poly-breathe 3.6s ease-in-out infinite;
}

/* Research card */
.research-card {
  animation: fade-in 0.3s ease;
}
@keyframes fade-in {
  from { opacity: 0; transform: translateY(4px); }
  to   { opacity: 1; transform: translateY(0); }
}

/* Header label while researching — a light band sweeps across the text */
.shimmer-text {
  color: transparent;
  background: linear-gradient(
      90deg,
      var(--color-ink-mid) 0%,
      var(--color-ink-mid) 38%,
      var(--color-ink-faint) 50%,
      var(--color-ink-mid) 62%,
      var(--color-ink-mid) 100%
    )
    0 0 / 200% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  animation: shimmer 2.2s linear infinite;
}
@keyframes shimmer {
  from { background-position: 200% 0; }
  to   { background-position: -200% 0; }
}

/* Status verbs flip vertically as they rotate. Old and new words overlap
   in one grid cell, so the row never shows a blank gap mid-flip. */
.word-box {
  display: inline-grid;
}
.word-box > * {
  grid-area: 1 / 1;
}
.word-enter-from {
  opacity: 0;
  transform: translateY(8px);
}
.word-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}
.word-enter-active,
.word-leave-active {
  transition:
    opacity 0.3s ease,
    transform 0.3s ease;
}

/* Narration notes inside the timeline */
.note {
  max-width: 60ch;
}
.note :deep(p) {
  margin: 0 0 0.375rem;
}
.note :deep(p:last-child) {
  margin-bottom: 0;
}
.note :deep(strong) {
  font-weight: 600;
  color: var(--color-ink-muted);
}

/* Timeline nodes — the running one pings like a radar blip */
.node {
  width: 7px;
  height: 7px;
  border-radius: 9999px;
}
.node-done {
  background: var(--color-brand);
  opacity: 0.5;
}
.node-error {
  background: #dc2626;
}
.node-live {
  background: var(--color-brand);
  animation: node-ping 1.5s cubic-bezier(0, 0, 0.2, 1) infinite;
}
@keyframes node-ping {
  0% {
    box-shadow: 0 0 0 0
      color-mix(in srgb, var(--color-brand) 30%, transparent);
  }
  70%,
  100% {
    box-shadow: 0 0 0 6px transparent;
  }
}

/* Tool panel expand/collapse — smooth slide using CSS grid */
.tool-panel {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 0.25s cubic-bezier(0.22, 1, 0.36, 1);
}
.tool-panel.expanded {
  grid-template-rows: 1fr;
}

/* Steps and notes fade in slowly as they appear */
.tool-step {
  animation: step-in 0.5s ease both;
}
@keyframes step-in {
  from { opacity: 0; transform: translateY(4px); }
  to   { opacity: 1; transform: translateY(0); }
}

/* Code blocks — blend with message, just monospace + indent */
.msg-content :deep(pre) {
  background: var(--color-surface-soft);
  color: var(--color-ink);
  padding: 0.75rem 1rem;
  border-radius: 0.375rem;
  border: 1px solid var(--color-border-soft);
  overflow-x: auto;
  white-space: pre-wrap;
  word-wrap: break-word;
}
.msg-content :deep(pre code) {
  background: transparent;
  padding: 0;
  font-size: 1rem;
  line-height: 1.6;
  color: inherit;
}
.msg-content :deep(code) {
  font-size: 1rem;
}

/* Inline links */
.msg-content :deep(a),
.note :deep(a) {
  color: var(--color-brand);
  text-decoration: underline;
  text-underline-offset: 2px;
  transition: color 120ms;
}
.msg-content :deep(a:hover),
.note :deep(a:hover) {
  color: var(--color-brand-dim);
}

/* Narration folding into the card — fade up instead of blinking out */
.fold-enter-from {
  opacity: 0;
}
.fold-enter-active {
  transition: opacity 0.45s ease;
}
.fold-leave-active {
  transition:
    opacity 0.5s ease,
    transform 0.5s cubic-bezier(0.22, 1, 0.36, 1);
}
.fold-leave-to {
  opacity: 0;
  transform: translateY(-10px);
}

/* Mixed Khmer/English — generous line-height for tall Khmer glyphs, soft wrap */
.msg-content {
  overflow-wrap: break-word;
  word-break: normal;
  line-break: loose;
}
.msg-content :deep(p),
.msg-content :deep(li),
.msg-content :deep(blockquote) {
  line-height: 1.9;
}
.msg-content :deep(h1),
.msg-content :deep(h2),
.msg-content :deep(h3) {
  line-height: 1.5;
}
.msg-content :deep(ol) {
  list-style-type: decimal;
}
.msg-content :deep(ol ol) {
  list-style-type: lower-alpha;
}

summary::-webkit-details-marker {
  display: none;
}

.msg-enter-from {
  opacity: 0;
  transform: translateY(6px);
}
.msg-enter-active {
  transition:
    opacity 0.18s ease,
    transform 0.18s cubic-bezier(0.22, 1, 0.36, 1);
}
</style>
