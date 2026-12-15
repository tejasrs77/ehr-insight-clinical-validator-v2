import { expect, test } from "@playwright/test";
import { randomUUID } from "node:crypto";

test("sign in, upload, cite, validate, review and sign out", async ({ page, request }) => {
  const password = process.env.EHR_E2E_PASSWORD;
  if (!password) throw new Error("Set EHR_E2E_PASSWORD for the synthetic administrator.");
  const patient = "test-" + randomUUID().slice(0, 8);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Username").fill(process.env.EHR_E2E_USER ?? "demo-admin");
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Workspace overview" })).toBeVisible();
  await page.screenshot({ path: "test-results/overview.png" });
  await page.getByRole("link", { name: "Patients" }).click();
  await page.getByLabel("Chart ID").fill(patient);
  await page.getByLabel("Display label").fill("Synthetic workflow " + patient);
  await page.getByRole("button", { name: "Create chart" }).click();
  await page.getByRole("link", { name: new RegExp("Synthetic workflow " + patient) }).click();
  await page.getByRole("link", { name: "Upload", exact: true }).click();
  await page.getByLabel("Source file").setInputFiles({
    name: "synthetic-labs.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Laboratory:\n2025-06-01 Lab: Potassium | 4.2 | mmol/L\n2025-06-01 Lab: Potassium | 4.7 | mmol/L"),
  });
  await page.getByRole("button", { name: "Upload and process" }).click();
  await expect(page.getByText("Document processed.")).toBeVisible();
  await page.getByRole("link", { name: "Open synthetic-labs.txt" }).click();
  await expect(page.getByText("Source 1")).toBeVisible();
  await page.getByRole("button", { name: "Run validation" }).click();
  await expect(page.getByRole("heading", { name: "Validation report" })).toBeVisible();
  await expect(page.getByText("Conflicting laboratory")).toBeVisible();
  await page.getByRole("combobox", { name: "Decision" }).selectOption("rejected");
  await page.getByLabel("Reviewer notes").fill("Rejected because the synthetic values conflict.");
  await page.getByRole("button", { name: "Review decision" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Review saved.")).toBeVisible();
  await expect(page.getByText("Rejected", { exact: true })).toBeVisible();
  await page.screenshot({ path: "test-results/validation.png" });

  await page.goto("/patients/" + patient + "/timeline");
  await expect(page.getByRole("heading", { name: "Clinical timeline" })).toBeVisible();
  await page.getByLabel("Event type").selectOption("laboratory");
  await expect(page.getByRole("link", { name: /Potassium/ }).first()).toBeVisible();
  await page.getByRole("link", { name: "Ask about chart" }).click();
  await page.getByLabel("Chart question").fill("What potassium was recorded?");
  const answerResponse = page.waitForResponse((response) =>
    response.url().endsWith("/api/v1/chat") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await expect(page.getByText("Answered", { exact: true })).toBeVisible();
  const answer = await (await answerResponse).json();
  const expectedMode = process.env.EHR_E2E_EXPECT_MODE;
  if (expectedMode) expect(answer.mode).toBe(expectedMode);
  else expect(["extractive", "ollama_verified", "groq_verified"]).toContain(answer.mode);
  console.log("Synthetic chart answer mode:", answer.mode);
  await page.getByText("Source 1 · synthetic-labs.txt · Page 1").click();
  await expect(page.getByRole("link", { name: "Open source document" })).toBeVisible();
  await page.screenshot({ path: "test-results/assistant.png" });
  await page.getByLabel("Chart question").fill("What was the troponin result?");
  await page.getByRole("button", { name: "Ask assistant" }).click();
  await expect(page.getByText("I found insufficient chart evidence for this question.")).toBeVisible();
  await page.getByRole("link", { name: "Evaluation", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Evaluation results" })).toBeVisible();
  await expect(page.getByText(/synthetic cases|Run the local evaluation to populate this page[.]/)).toBeVisible();
  expect((await request.get("/api/v1/patients/" + patient)).status()).toBe(401);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});


test.describe("mobile workspace", () => {
  test.use({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

  test("navigation and controls stay within the mobile viewport", async ({ page }) => {
    const password = process.env.EHR_E2E_PASSWORD;
    if (!password) throw new Error("Set EHR_E2E_PASSWORD for the synthetic administrator.");
    const width = () => page.evaluate(() => document.documentElement.scrollWidth);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    expect(await width()).toBe(390);
    await page.getByLabel("Username").fill(process.env.EHR_E2E_USER ?? "demo-admin");
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).tap();
    await expect(page.getByRole("heading", { name: "Workspace overview" })).toBeVisible();
    expect(await width()).toBe(390);
    await page.getByRole("button", { name: "Dark mode" }).tap();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("link", { name: "Clinical assistant" }).tap();
    await expect(page.getByLabel("Patient chart")).toBeVisible();
    expect(await width()).toBe(390);
    await page.getByRole("button", { name: "Sign out" }).tap();
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });
});
