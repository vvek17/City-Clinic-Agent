import { expect, type Page } from "@playwright/test";

export async function start(page: Page) {
  // Each test starts from the original made-up data.
  await page.request.post("/api/demo/reset");
  await page.goto("/");
  await expect(page.getByRole("log", { name: "Conversation" })).toContainText("What can I help you with today?");
}

export async function trySample(page: Page, text: string) {
  await page.getByRole("group", { name: "Try this" }).getByRole("button", { name: text }).click();
}

export async function fillDemoPatient(page: Page) {
  await expect(page.getByRole("heading", { name: "Patient details (local only)" })).toBeVisible();
  await page.getByRole("button", { name: "Fill demo patient" }).click();
  await expect(page.getByLabel("First name")).not.toHaveValue("");
  await page.getByRole("button", { name: "Check my details" }).click();
  await expect(page.getByRole("log")).toContainText("Thank you, you're verified.");
}

export async function answerNoUntilTimes(page: Page) {
  const times = page.getByRole("group", { name: "Available times" });
  for (let i = 0; i < 6 && !(await times.isVisible()); i++) {
    const no = page.getByRole("group", { name: "Answer" }).getByRole("button", { name: "No", exact: true });
    await expect(no).toBeEnabled();
    await no.click();
    await expect(page.getByRole("status")).toHaveCount(0);
  }
  await expect(times).toBeVisible();
}

export async function bookedCount(page: Page) {
  const response = await page.request.get("/api/demo/stats");
  return (await response.json()).booked_appointments as number;
}
