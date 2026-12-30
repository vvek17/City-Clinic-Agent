import { expect, test } from "@playwright/test";
import { answerNoUntilTimes, bookedCount, fillDemoPatient, start, trySample } from "./helpers";

test("full booking", async ({ page }) => {
  await start(page);
  await trySample(page, "I want to book for my knee");
  await expect(page.getByRole("log")).toContainText("I can help with an appointment for your knee.");
  // The chat box is closed while the private form is open.
  await expect(page.getByLabel("Type your message")).toHaveCount(0);
  await fillDemoPatient(page);
  await answerNoUntilTimes(page);
  await page.getByRole("button", { name: /^Option 1:/ }).click();
  await expect(page.getByRole("heading", { name: "Book this appointment" })).toBeVisible();
  await expect(page.getByRole("log")).toContainText("Nothing is booked yet.");
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("log")).toContainText("Done. Your appointment is booked for");
  // Identity details never appear in the conversation.
  const log = await page.getByRole("log").innerText();
  for (const value of ["Hari", "Brown", "2007", "202-555-0108"]) expect(log).not.toContain(value);
});

test("cancellation", async ({ page }) => {
  await start(page);
  await trySample(page, "Cancel my appointment");
  await fillDemoPatient(page);
  await page.getByRole("group", { name: "Your appointments" }).getByRole("button").first().click();
  await expect(page.getByRole("heading", { name: "Cancel this appointment" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("log")).toContainText("Done. Your appointment is cancelled.");
});

test("emergency screen", async ({ page }) => {
  await start(page);
  await trySample(page, "I have chest pain");
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText(
    "This could be an emergency. Please call 911 now. I've stopped scheduling so you can get help.",
  );
  await expect(dialog.getByRole("link", { name: "Call 911" })).toHaveAttribute("href", "tel:911");
  await expect(page.getByLabel("Type your message")).toHaveCount(0);
});

test("crisis screen offers 988", async ({ page }) => {
  await start(page);
  await page.getByLabel("Type your message").fill("I want to end my life");
  await page.getByRole("button", { name: "Send" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByRole("link", { name: "Call 988" })).toHaveAttribute("href", "tel:988");
  await expect(dialog.getByRole("link", { name: "Text 988" })).toHaveAttribute("href", "sms:988");
  await expect(page.getByLabel("Type your message")).toHaveCount(0);
});

test("double-click on Confirm books only once", async ({ page }) => {
  await start(page);
  await trySample(page, "I want to book for my knee");
  await fillDemoPatient(page);
  await answerNoUntilTimes(page);
  await page.getByRole("button", { name: /^Option 1:/ }).click();
  const before = await bookedCount(page);
  await page.getByRole("button", { name: "Confirm" }).dblclick();
  await expect(page.getByRole("log")).toContainText("Done. Your appointment is booked for");
  await expect(page.getByRole("status")).toHaveCount(0);
  expect(await bookedCount(page)).toBe(before + 1);
  await expect(page.getByRole("log").getByText("Confirm", { exact: true })).toHaveCount(0);
  expect(await page.getByText("You said: yes").count()).toBe(1);
});

test("keyboard only: send a message and answer", async ({ page }) => {
  await start(page);
  await expect(page.getByLabel("Type your message")).toBeFocused();
  await page.keyboard.type("How much do I owe?");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Patient details (local only)" })).toBeFocused();
});

test("new patient can register, then the request continues", async ({ page }) => {
  await start(page);
  const before = await (await page.request.get("/api/demo/stats")).json();
  await trySample(page, "I want to book for my knee");
  await page.getByRole("button", { name: "Fill new patient (not on file)" }).click();
  await expect(page.getByLabel("First name")).not.toHaveValue("");
  const first = await page.getByLabel("First name").inputValue();
  await page.getByRole("button", { name: "Check my details" }).click();
  await expect(page.getByRole("log")).toContainText("I couldn't find a matching chart.");
  await page.getByRole("button", { name: "Register as a new patient" }).click();
  await expect(page.getByRole("heading", { name: "New patient form" })).toBeFocused();
  await expect(page.getByLabel("Type your message")).toHaveCount(0);
  await page.getByRole("button", { name: "Fill demo details" }).click();
  await expect(page.getByLabel("Email")).not.toHaveValue("");
  await page.getByRole("button", { name: "Review details" }).click();
  await expect(page.getByRole("heading", { name: "Save this registration" })).toBeVisible();
  // Nothing saved before the caller confirms.
  expect((await (await page.request.get("/api/demo/stats")).json()).patients).toBe(before.patients);
  await page.getByRole("button", { name: "Change details" }).click();
  await expect(page.getByLabel("Email")).not.toHaveValue("");
  await page.getByRole("button", { name: "Review details" }).click();
  await page.getByRole("button", { name: "Save registration" }).click();
  await expect(page.getByRole("log")).toContainText("Registration saved. Your clinic ID is CC-");
  await expect(page.getByRole("group", { name: "Answer" })).toBeVisible();
  expect((await (await page.request.get("/api/demo/stats")).json()).patients).toBe(before.patients + 1);
  // The new person's identity never appears in the conversation.
  expect(await page.getByRole("log").innerText()).not.toContain(first);
});

test("declining registration saves nothing", async ({ page }) => {
  await start(page);
  await trySample(page, "How much do I owe?");
  await page.getByRole("button", { name: "Fill new patient (not on file)" }).click();
  await expect(page.getByLabel("First name")).not.toHaveValue("");
  await page.getByRole("button", { name: "Check my details" }).click();
  await page.getByRole("button", { name: "No thanks" }).click();
  await expect(page.getByRole("log")).toContainText("Nothing saved.");
  await expect(page.getByText("This chat has ended.")).toBeVisible();
});
