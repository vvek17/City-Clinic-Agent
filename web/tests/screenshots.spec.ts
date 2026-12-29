import { test } from "@playwright/test";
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
    await page.getByRole("button", { name: "Start over" }).first().click();
    await trySample(page, "I have chest pain");
    await page.getByRole("alertdialog").waitFor();
    await shot("8-emergency");
  });
}
void fillDemoPatient;
