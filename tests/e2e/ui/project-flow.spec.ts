import { gzipSync } from "node:zlib";
import { expect, test, type APIRequestContext } from "@playwright/test";

const API_BASE = (process.env.E2E_API_BASE || "http://127.0.0.1:8004/api").replace(/\/$/, "");

function makeFastqGz(sample: string): Buffer {
  const seq = "ACGT".repeat(15);
  const qual = "I".repeat(60);
  const text = `@${sample}_r1/1\n${seq}\n+\n${qual}\n@${sample}_r2/1\n${seq}\n+\n${qual}\n`;
  return gzipSync(Buffer.from(text, "ascii"));
}

async function uploadFile(request: APIRequestContext, pid: number, filename: string, data: Buffer) {
  const init = await request.post(`${API_BASE}/projects/${pid}/uploads/init`, {
    data: { filename, total_size: data.length },
  });
  expect(init.status()).toBe(201);
  const { upload_id } = await init.json();

  const patch = await request.patch(`${API_BASE}/projects/${pid}/uploads/${upload_id}?chunk_index=0`, {
    data,
    headers: { "Content-Type": "application/octet-stream" },
  });
  expect(patch.status()).toBe(200);

  const comp = await request.post(`${API_BASE}/projects/${pid}/uploads/${upload_id}/complete?kind=auto`);
  expect(comp.status()).toBe(200);
}

async function createStartedProject(request: APIRequestContext, name: string): Promise<number> {
  const createResp = await request.post(`${API_BASE}/projects`, {
    data: { name, analysis_mode: "somatic_paired" },
  });
  expect(createResp.status()).toBe(201);
  const proj = await createResp.json();
  const pid: number = proj.id;

  for (const fn of ["U1T_R1.fastq.gz", "U1T_R2.fastq.gz", "U1N_R1.fastq.gz", "U1N_R2.fastq.gz"]) {
    await uploadFile(request, pid, fn, makeFastqGz(fn));
  }

  const ssResp = await request.post(`${API_BASE}/projects/${pid}/uploads/sheet/samplesheet`, {
    multipart: {
      file: {
        name: "samplesheet.tsv",
        mimeType: "text/tab-separated-values",
        buffer: Buffer.from("tumor_id\tnormal_id\nU1T\tU1N\n", "utf-8"),
      },
    },
  });
  expect(ssResp.status()).toBe(200);

  const startResp = await request.post(`${API_BASE}/projects/${pid}/start`, {
    data: { mode: "fresh", retention_policy: "keep_all" },
  });
  expect(startResp.status()).toBe(200);
  return pid;
}

test.describe.serial("OraRaksha UI user journey", () => {
  const createdProjectIds: number[] = [];

  test.afterEach(async ({ request }) => {
    while (createdProjectIds.length > 0) {
      const pid = createdProjectIds.pop()!;
      await request.post(`${API_BASE}/projects/${pid}/stop`).catch(() => {});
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

  test("02 - My Analysis table displays started project and supports search", async ({ page, request }) => {
    const projName = `ui_e2e_${Date.now()}`;
    const pid = await createStartedProject(request, projName);
    createdProjectIds.push(pid);

    await page.goto("/projects");
    await expect(page.getByRole("heading", { name: "My Analysis" })).toBeVisible();

    const searchInput = page.getByPlaceholder("Search name, workflow, status...");
    await expect(searchInput).toBeVisible();
    await searchInput.fill(projName);

    await expect(page.getByText(projName)).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Duration" })).toBeVisible();
  });

  test("03 - Project detail page opens with project name", async ({ page, request }) => {
    const projName = `ui_detail_${Date.now()}`;
    const createResp = await request.post(`${API_BASE}/projects`, {
      data: { name: projName, analysis_mode: "somatic_paired" },
    });
    expect(createResp.status()).toBe(201);
    const proj = await createResp.json();
    createdProjectIds.push(proj.id);

    await page.goto(`/projects/${proj.id}`);
    await expect(page.getByRole("heading", { name: projName })).toBeVisible();
  });
});
