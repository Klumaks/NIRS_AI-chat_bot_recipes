import { test, expect } from "@playwright/test";

test("profile and credentials use the configured API in production mode", async ({ page }) => {
  const sent: { path: string; payload: unknown }[] = [];
  let active = true;
  let user = { user_id: "profile-api", role: "user", email: "api@example.test", display_name: null as string | null };
  await page.route("http://127.0.0.1:58999/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1", "");
    if (request.method() === "PATCH") sent.push({ path, payload: request.postDataJSON() });
    if (path === "/auth/me/credentials") {
      active = false;
      await route.fulfill({ status: 204 });
    } else if (path === "/auth/me" && active) {
      if (request.method() === "PATCH") user = { ...user, ...request.postDataJSON() };
      await route.fulfill({ json: user });
    } else if (path === "/chats") {
      await route.fulfill({ json: { items: [], total: 0 } });
    } else {
      await route.fulfill({ status: 401, json: { error: { code: "AUTH_REQUIRED", message: "Войдите" } } });
    }
  });
  await page.goto("/profile");
  await page.getByLabel("Ник", { exact: true }).fill("Имя из API");
  await page.getByRole("button", { name: "Сохранить профиль" }).click();
  await expect(page.getByRole("link", { name: "Мой профиль" })).toContainText("Имя из API");
  await page.getByLabel("Новый email").fill("next@example.test");
  await page.getByLabel("Текущий пароль").fill("Current123!");
  await page.getByRole("button", { name: "Обновить данные для входа" }).click();
  await expect(page).toHaveURL(/\/login\?credentials=updated$/);
  expect(sent).toEqual([
    { path: "/auth/me", payload: { display_name: "Имя из API" } },
    { path: "/auth/me/credentials", payload: { current_password: "Current123!", email: "next@example.test" } },
  ]);
});
test("disabled MSW uses configured API and never falls back on network/server errors", async ({
  page,
}) => {
  const requests: string[] = [];
  await page.route("http://127.0.0.1:58999/api/v1/**", async (route) => {
    requests.push(route.request().url());
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        request_id: "api-test",
        error: { code: "UNAVAILABLE", message: "Сервер временно недоступен" },
      }),
    });
  });
  await page.goto("/chat");
  await expect(page.getByRole("alert")).toContainText(
    "Сервер временно недоступен",
  );
  expect(requests).toContain("http://127.0.0.1:58999/api/v1/auth/me");
  await expect(
    page.getByRole("button", { name: "Демо · доступ и сценарии" }),
  ).toHaveCount(0);
  expect(
    await page.evaluate(
      async () => (await navigator.serviceWorker.getRegistrations()).length,
    ),
  ).toBe(0);
  await page.unroute("http://127.0.0.1:58999/api/v1/**");
  await page.route("http://127.0.0.1:58999/api/v1/**", (route) =>
    route.abort("connectionrefused"),
  );
  await page.getByRole("button", { name: "Попробовать снова" }).click();
  await expect(page.getByRole("alert")).toContainText("Сервис недоступен");
  await expect(
    page.getByRole("heading", { name: "Что приготовим сегодня?" }),
  ).toHaveCount(0);
});
