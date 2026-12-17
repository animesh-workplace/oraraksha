import { expect, test } from "@playwright/test";

const API_BASE = (process.env.E2E_API_BASE || "http://127.0.0.1:8004/api").replace(/\/$/, "");

test.describe.serial("OraRaksha UI user journey", () => {
  const createdProjectIds: number[] = [];

  test.afterEach(async ({ request }) => {
    while (createdProjectIds.length > 0) {
      const pid = createdProjectIds.pop()!;
      await request.delete(`${API_BASE}/projects/${pid}`).catch(() => {});
    }
  });

  test("01 - Wizard Step 1 renders cleanly with real controls", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/");
    await expect(page.getByPlaceholder("e.g. oral_cohort_batch_01")).toBeVisible();
    await expect(page.getByRole("button", { name: /Somatic Paired/i })).toBeVisible();
    await expect(page.getByRole("button", { name: /Download TSV template/i })).toBeVisible();

    const verifyBtn = page.getByRole("button", { name: /Verify & Continue/i });
    await expect(verifyBtn).toBeVisible();
    await expect(verifyBtn).toBeDisabled();

    // Fill analysis name and verify template download triggers valid response
    await page.getByPlaceholder("e.g. oral_cohort_batch_01").fill("ui_smoke_cohort");
    const [dlResp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/templates/samplesheet") && r.status() === 200),
      page.getByRole("button", { name: /Download TSV template/i }).click(),
    ]);
    const body = await dlResp.text();
    expect(body).toContain("patient_id\tsample_name\tsample_type\tfastq_path");
    expect(pageErrors).toEqual([]);
  });

  test("02 - My Analysis table displays created project and supports search", async ({ page, request }) => {
    const projName = `ui_e2e_${Date.now()}`;
    const createResp = await request.post(`${API_BASE}/projects`, {
      data: { name: projName, analysis_mode: "somatic_paired" },
    });
    expect(createResp.status()).toBe(201);
    const proj = await createResp.json();
    createdProjectIds.push(proj.id);

    await page.goto("/projects");
    await expect(page.getByRole("heading", { name: "My Analysis" })).toBeVisible();

    const searchInput = page.getByPlaceholder("Search name, workflow, status...");
    await expect(searchInput).toBeVisible();
    await searchInput.fill(projName);

    await expect(page.getByText(projName)).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Duration" })).toBeVisible();
  });

  test("03 - Project detail page opens from My Analysis row", async ({ page, request }) => {
    const projName = `ui_detail_${Date.now()}`;
    const createResp = await request.post(`${API_BASE}/projects`, {
      data: { name: projName, analysis_mode: "somatic_paired" },
    });
    expect(createResp.status()).toBe(201);
    const proj = await createResp.json();
    createdProjectIds.push(proj.id);

    await page.goto(`/projects/${proj.id}`);
    await expect(page.getByText(projName)).toBeVisible();
  });
});
