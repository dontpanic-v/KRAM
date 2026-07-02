<script setup>
import { ref } from "vue";
import { useRouter } from "vue-router";
import { auth, checkAuth } from "@/auth";

const router = useRouter();
const username = ref("");
const password = ref("");
const error = ref("");
const loading = ref(false);

async function login() {
  if (!username.value.trim() || !password.value) return;
  loading.value = true;
  error.value = "";

  try {
    const baseUrl = import.meta.env.VITE_API_URL;
    const resp = await fetch(`${baseUrl}/api/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({
        username: username.value.trim(),
        password: password.value,
      }),
    });

    if (!resp.ok) {
      error.value = "Invalid username or password";
      return;
    }

    // The login response body alone doesn't prove the browser kept the
    // session cookie (e.g. a Secure cookie silently fails to persist over
    // plain HTTP, or a proxy/tracking-prevention layer strips it). Re-check
    // via a real cookie-authenticated request before trusting we're in.
    const confirmedUser = await checkAuth();
    if (!confirmedUser) {
      error.value =
        "Signed in, but the browser didn't keep the session. Check that the site is loaded over HTTPS and cookies aren't blocked.";
      return;
    }
    router.push("/");
  } catch {
    error.value = "Could not reach the server";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div
    class="font-sans antialiased h-dvh overflow-hidden bg-[var(--color-bg)] text-[var(--color-ink)]"
  >
    <div class="h-dvh flex flex-col">
      <div class="shrink-0 px-7 pt-6">
        <div class="flex items-center gap-2.5">
          <span class="poly-logo shrink-0"></span>
          <span
            class="text-[1.0625rem] font-bold tracking-[0.12em] uppercase text-[var(--color-ink)]"
          >
            Kram
          </span>
        </div>
      </div>

      <div
        class="flex-1 flex flex-col items-center justify-center px-5 sm:px-6 pb-16 sm:pb-24"
      >
        <div class="w-full max-w-[22rem]">
          <h1
            class="text-[clamp(1.6rem,3vw,2rem)] font-normal tracking-[-0.01em] leading-[1.25] text-[var(--color-ink)] mb-1.5"
          >
            Welcome to Kram (ក្រម)
          </h1>
          <p class="text-[1.0625rem] text-[var(--color-ink-muted)] mb-7">
            Cambodian Legal Intelligence
          </p>

          <form @submit.prevent="login" class="flex flex-col gap-3">
            <input
              v-model="username"
              type="text"
              placeholder="Username"
              autocomplete="username"
              :disabled="loading"
              class="w-full h-12 px-3.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] text-[1.125rem] text-[var(--color-ink)] placeholder:text-[var(--color-ink-muted)] outline-none transition-colors duration-150 focus:border-brand disabled:opacity-50"
            />
            <input
              v-model="password"
              type="password"
              placeholder="Password"
              autocomplete="current-password"
              :disabled="loading"
              @keydown.enter.prevent="login"
              class="w-full h-12 px-3.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] text-[1.125rem] text-[var(--color-ink)] placeholder:text-[var(--color-ink-muted)] outline-none transition-colors duration-150 focus:border-brand disabled:opacity-50"
            />

            <p
              v-if="error"
              class="text-[0.9375rem] leading-[1.5] text-[#dc2626] m-0"
            >
              {{ error }}
            </p>

            <button
              type="submit"
              :disabled="loading || !username.trim() || !password"
              class="w-full h-12 rounded-lg bg-brand text-white font-medium text-[1.125rem] border-0 cursor-pointer transition-colors duration-150 hover:bg-brand-dim disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {{ loading ? "Signing in..." : "Sign in" }}
            </button>
          </form>

          <p
            class="mt-8 text-center text-[0.8125rem] tracking-[0.02em] text-[var(--color-ink-faint)]"
          >
            Kram · Cambodian Legal Intelligence
          </p>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.poly-logo {
  width: 22px;
  height: 22px;
  background: linear-gradient(
    135deg,
    var(--color-brand-soft) 0%,
    var(--color-brand) 55%,
    var(--color-brand-deep) 100%
  );
  clip-path: polygon(50% 0%, 93% 25%, 93% 75%, 50% 100%, 7% 75%, 7% 25%);
}
</style>
