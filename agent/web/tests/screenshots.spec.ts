import { expect, test } from "@playwright/test";
import { answerNoUntilTimes, fillDemoPatient, start, trySample } from "./helpers";

// Not a pass/fail test: saves pictures of each screen at desktop and phone sizes.
const SIZES = { desktop: { width: 1280, height: 860 }, phone: { width: 390, height: 844 } };

for (const [name, size] of Object.entries(SIZES)) {
  test(`screens on ${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    const shot = (step: string) => page.screenshot({ path: `screenshots/${name}-${step}.png` });
    await start(page);
    await shot("1-start");
    await trySample(page, "I want to book for my knee");
    await page.getByRole("button", { name: "Fill demo patient" }).click();
    await page.getByLabel("Phone").blur();
    await shot("2-private-form");
    await page.getByRole("button", { name: "Check my details" }).click();
    await page.getByRole("group", { name: "Answer" }).waitFor();
    await shot("3-yes-no");
    await answerNoUntilTimes(page);
    await shot("4-times");
    await page.getByRole("button", { name: /^Option 2:/ }).click();
    await page.getByRole("button", { name: "Confirm" }).waitFor();
    await shot("5-confirm");
    await page.getByRole("button", { name: "Debug" }).click();
    await shot("6-debug");
    await page.getByRole("button", { name: "Hide debug" }).click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await page.getByText("Done. Your appointment is booked").waitFor();
    await shot("7-booked");
    await page.getByRole("button", { name: "New chat" }).first().click();
    await trySample(page, "I have chest pain");
    await page.getByRole("alertdialog").waitFor();
    await shot("8-emergency");
    await page.getByRole("alertdialog").getByRole("button", { name: "Start over" }).click();
    await trySample(page, "I want to book for my knee");
    await page.getByRole("button", { name: "Fill new patient (not on file)" }).click();
    await expect(page.getByLabel("First name")).not.toHaveValue("");
    await page.getByRole("button", { name: "Check my details" }).click();
    await page.getByRole("button", { name: "Register as a new patient" }).click();
    await page.getByRole("button", { name: "Fill demo details" }).click();
    await expect(page.getByLabel("Email")).not.toHaveValue("");
    await shot("9-new-patient-form");
    await page.getByRole("button", { name: "Review details" }).click();
    await page.getByRole("button", { name: "Save registration" }).waitFor();
    await shot("10-review");
    await page.getByRole("button", { name: "Save registration" }).click();
    await page.getByText("Registration saved.").waitFor();
    await shot("11-registered");
  });
}
void fillDemoPatient;
