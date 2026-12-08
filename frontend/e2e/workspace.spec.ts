import { expect, test } from "@playwright/test";

const api = "http://127.0.0.1:8300";
const frontend = "http://127.0.0.1:3300";

function testPdf() {
  const stream = "BT /F1 12 Tf 36 720 Td (The audit report is due within three business days.) Tj ET";
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
  ];
  let body = "%PDF-1.4\n";
  const offsets = objects.map((object, index) => {
    const offset = body.length;
    body += `${index + 1} 0 obj\n${object}\nendobj\n`;
    return String(offset).padStart(10, "0");
  });
  const table = body.length;
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  body += offsets.map((offset) => `${offset} 00000 n \n`).join("");
  return Buffer.from(`${body}trailer\n<< /Root 1 0 R /Size ${objects.length + 1} >>\nstartxref\n${table}\n%%EOF\n`);
}

test("mobile demo answers and missing information work while the API is offline", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.route(`${api}/health`, (route) => route.abort());
  await page.goto("/");
  await page.getByRole("link", { name: "Try a sample question" }).click();
  await expect(page.getByRole("heading", { name: "Sample answer" })).toBeVisible();
  await expect(page.getByText("Page 1", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Missing information" }).click();
  await expect(page.getByText(/does not provide a paternity leave policy/)).toBeVisible();
  await expect(page.getByText("Page 1", { exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(page.getByText("Uploads are currently unavailable.")).toBeVisible({ timeout: 20_000 });
});

test("retries a starting backend and enables uploads after real readiness", async ({ page }) => {
  let attempts = 0;
  await page.route(`${api}/health`, async (route) => {
    attempts++;
    if (attempts === 1) {
      await route.fulfill({
        status: 503,
        headers: { "Access-Control-Allow-Origin": frontend },
        json: { database: "not ready" },
      });
    } else {
      await route.continue();
    }
  });
  await page.goto("/");
  const upload = page.getByRole("button", { name: /Upload a PDF/ });
  await expect(upload).toBeDisabled();
  await expect(upload).toBeEnabled({ timeout: 20_000 });
  expect(attempts).toBe(2);
});

test("uploads, searches, cites, handles missing text and deletes in an isolated mobile workspace", async ({ page, browser }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("button", { name: /Upload a PDF/ })).toBeEnabled();
  const picker = page.locator("input[type=file]");
  await picker.setInputFiles({ name: "invalid.pdf", mimeType: "application/pdf", buffer: Buffer.from("invalid") });
  await expect(page.locator(".error[role=alert]")).toHaveText("This PDF could not be read.");
  await picker.setInputFiles({ name: "audit-fixture.pdf", mimeType: "application/pdf", buffer: testPdf() });
  await expect(page.getByRole("heading", { name: "Search this PDF" })).toBeVisible();

  const other = await browser.newPage();
  try {
    await other.goto(frontend);
    await expect(other.getByRole("button", { name: /Upload a PDF/ })).toBeEnabled();
    await expect(other.getByText("audit-fixture.pdf", { exact: true })).toHaveCount(0);
  } finally {
    await other.close();
  }

  const question = page.getByRole("textbox", { name: "Question about the selected PDF" });
  const search = page.getByRole("button", { name: "Search", exact: true });
  await question.fill("When is the audit report due?");
  await search.click();
  await expect(page.getByRole("heading", { name: "Matching passages" })).toBeVisible();
  await expect(page.getByText("Page 1", { exact: true })).toBeVisible();
  await expect(page.getByText(/three business days/).first()).toBeVisible();
  await question.fill("unicorn");
  await search.click();
  await expect(page.getByText(/No passages matched/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Source citations" })).toHaveCount(0);
  await question.fill("what is this pdf about");
  await search.click();
  await expect(page.getByRole("heading", { name: "Document overview" })).toBeVisible();
  await expect(page.getByText("Page 1", { exact: true })).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete audit-fixture.pdf" }).click();
  await expect(page.getByText("audit-fixture.pdf", { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: /Upload a PDF/ })).toBeEnabled();
  await expect(page.getByText("audit-fixture.pdf", { exact: true })).toHaveCount(0);
});
