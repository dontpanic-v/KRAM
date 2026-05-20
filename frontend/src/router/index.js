import { createRouter, createWebHistory } from "vue-router";
import { auth, checkAuth } from "@/auth";

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: "/",
      name: "home",
      component: () => import("../views/Chat.vue"),
    },
    {
      path: "/chat/:id",
      name: "chat",
      component: () => import("../views/Chat.vue"),
    },
    {
      path: "/login",
      name: "login",
      component: () => import("../views/Login.vue"),
    },
  ],
});

router.beforeEach(async (to) => {
  if (!auth.checked) await checkAuth();

  if (to.name === "login") {
    return auth.user ? { name: "home" } : true;
  }

  return auth.user ? true : { name: "login" };
});

export default router;
