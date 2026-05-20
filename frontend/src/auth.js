import { reactive } from "vue";

export const auth = reactive({
  user: null,
  checked: false,
});

export async function checkAuth() {
  try {
    const baseUrl = import.meta.env.VITE_API_URL;
    const resp = await fetch(`${baseUrl}/api/me`, { credentials: "include" });
    if (resp.ok) {
      auth.user = await resp.json();
    } else {
      auth.user = null;
    }
  } catch {
    auth.user = null;
  }
  auth.checked = true;
  return auth.user;
}

export async function logout() {
  try {
    const baseUrl = import.meta.env.VITE_API_URL;
    await fetch(`${baseUrl}/api/logout`, {
      method: "POST",
      credentials: "include",
    });
  } catch {
    /* best-effort */
  }
  auth.user = null;
}
