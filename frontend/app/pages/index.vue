<script setup lang="ts">
import type { DagEdge, DagNode } from "~/components/WorkflowLinkerGraph.vue";

interface VerifyResponse {
  ok: boolean;
  errors: string[];
  rows: Array<{
    row: number;
    patient_id: string;
    sample_name: string;
    sample_type: string;
    fastq_path: string;
    filename: string;
    size_mb: number;
    ok: boolean;
    message: string;
  }>;
  bed: { ok: boolean; message: string; regions: number };
  counts: { fastqs: number; samples: number; patients: number };
  dag: { nodes: DagNode[]; edges: DagEdge[] };
}

const router = useRouter();
const projectName = ref("");
const analysisMode = ref<"somatic_paired" | "somatic_tumoronly" | "germline">(
  "somatic_paired",
);
const retentionPolicy = ref<"keep_all" | "keep_final_and_bams" | "final_only">(
  "keep_final_and_bams",
);

const sheetFile = ref<File | null>(null);
const bedFile = ref<File | null>(null);
const activeProjectId = ref<number | null>(null);
const verifying = ref(false);
const starting = ref(false);
const actionError = ref("");
const verifyResult = ref<VerifyResponse | null>(null);

const retentionOptions = [
  {
    value: "keep_final_and_bams" as const,
    label: "Final Outputs + BAMs",
    badge: "Recommended",
    tone: "pastel-card-mint",
    icon: "i-lucide-layers",
    kept: ["BAM + BAI", "Rare CSV", "MultiQC", "PDF"],
    description:
      "Drops trimmed FASTQs & raw VCFs; keeps IGV BAM viewer, rare CSVs, MultiQC, MapInsights & PDFs.",
  },
  {
    value: "keep_all" as const,
    label: "Keep All Files",
    badge: "Full Archive",
    tone: "pastel-card-indigo",
    icon: "i-lucide-hard-drive",
    kept: ["Trimmed FQ", "BAM + BAI", "Raw VCF", "All Reports"],
    description:
      "Retains trimmed FASTQs, BAMs, unfiltered/filtered VCFs, ANNOVAR intermediates & reports.",
  },
  {
    value: "final_only" as const,
    label: "Final Outputs Only",
    badge: "Minimal Disk",
    tone: "pastel-card-sky",
    icon: "i-lucide-sparkles",
    kept: ["Rare CSV", "MultiQC", "MapInsights", "PDF"],
    description:
      "Deletes trimmed FASTQs, BAMs & raw VCFs after completion; keeps PDFs, rare CSVs, MultiQC & MapInsights.",
  },
];

const templateUrl = computed(
  () => `${useApiBase()}/templates/samplesheet?mode=${analysisMode.value}`,
);

async function downloadTemplate() {
  try {
    const text = await apiFetch<string>("/templates/samplesheet", {
      query: { mode: analysisMode.value },
    });
    const filename = `samplesheet_${analysisMode.value}.tsv`;
    const tauri = (window as any).__TAURI__;
    if (tauri?.core?.invoke) {
      await tauri.core.invoke("save_text_file", {
        defaultName: filename,
        content: text,
      });
      return;
    }
    const blob = new Blob([text], { type: "text/tab-separated-values;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (e: any) {
    actionError.value = e?.message || "Could not download sample sheet template";
  }
}

function onSheetChanged(f: File | null) {
  sheetFile.value = f;
  verifyResult.value = null;
}

function onBedChanged(f: File | null) {
  bedFile.value = f;
  verifyResult.value = null;
}

async function verifyInputs() {
  actionError.value = "";
  if (!sheetFile.value) {
    actionError.value = "Please drop or select a sample sheet (TSV or CSV).";
    return;
  }
  verifying.value = true;
  try {
    if (!activeProjectId.value) {
      const name =
        projectName.value.trim() ||
        `run_${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "_")}`;
      const created = await apiFetch<{ id: number }>("/projects", {
        method: "POST",
        body: JSON.stringify({ name, analysis_mode: analysisMode.value }),
      });
      activeProjectId.value = created.id;
    }
    const fd = new FormData();
    fd.append("analysis_mode", analysisMode.value);
    fd.append("samplesheet", sheetFile.value);
    if (bedFile.value) fd.append("bed_file", bedFile.value);

    verifyResult.value = await apiFetch<VerifyResponse>(
      `/projects/${activeProjectId.value}/verify`,
      {
        method: "POST",
        body: fd,
      },
    );
  } catch (e: any) {
    actionError.value = e?.message || "Verification failed";
  } finally {
    verifying.value = false;
  }
}

async function startWorkflow() {
  if (!activeProjectId.value || !verifyResult.value?.ok) return;
  starting.value = true;
  actionError.value = "";
  try {
    await apiFetch(`/projects/${activeProjectId.value}/start`, {
      method: "POST",
      body: JSON.stringify({
        mode: "fresh",
        retention_policy: retentionPolicy.value,
      }),
    });
    await router.push(`/projects/${activeProjectId.value}`);
  } catch (e: any) {
    actionError.value = e?.message || "Could not launch workflow";
  } finally {
    starting.value = false;
  }
}
</script>

<template>
  <div class="space-y-8">
    <!-- Header -->
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1
          class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white"
        >
          New Sequencing Analysis
        </h1>
        <p class="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Choose a workflow, drop your host-path sample sheet &amp; BED file,
          verify inputs, and monitor live progress.
        </p>
      </div>
      <UButton
        variant="outline"
        color="neutral"
        size="sm"
        icon="i-lucide-file-spreadsheet"
        class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro"
        @click="downloadTemplate"
      >
        Download Sample Sheet Template
      </UButton>
    </div>

    <UAlert
      v-if="actionError"
      color="error"
      variant="subtle"
      :title="actionError"
      class="rounded-[14px]"
    />

    <!-- Step 1: Workflow Cards & FilePond Inputs -->
    <UCard>
      <template #header>
        <div class="flex items-center gap-2.5">
          <span
            class="inline-flex h-6 w-6 items-center justify-center rounded-[8px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-mono text-[11px] font-bold"
          >
            1
          </span>
          <span class="font-semibold text-[15px] text-slate-900 dark:text-white"
            >Workflow &amp; Input Files</span
          >
        </div>
      </template>

      <div class="space-y-6">
        <div class="max-w-xl space-y-2">
          <label
            for="analysis-name-input"
            class="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200"
          >
            <span>Analysis Name</span>
            <span
              class="rounded-[8px] bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-500 dark:text-slate-400"
            >
              Optional
            </span>
          </label>
          <UInput
            id="analysis-name-input"
            v-model="projectName"
            size="lg"
            placeholder="e.g. oral_cohort_batch_01"
            class="w-full"
          />
        </div>

        <!-- Single-Select Workflow Cards (Compact Pastel + Floating UI Preview Style) -->
        <div>
          <div
            class="text-sm font-semibold text-slate-800 dark:text-slate-200 mb-2.5"
          >
            Select Workflow
          </div>
          <div class="grid grid-cols-1 md:grid-cols-6 gap-4">
            <!-- Card 1: Somatic Paired (Periwinkle Indigo) -->
            <button
              type="button"
              class="pastel-card-indigo card-lift group relative overflow-hidden rounded-[20px] pt-4 px-4 pb-0 text-center flex flex-col justify-between min-h-[196px] cursor-pointer border-2 transition-all md:col-span-2"
              :class="
                analysisMode === 'somatic_paired'
                  ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                  : 'border-white/75 dark:border-slate-700/60 shadow-sm hover:shadow-md'
              "
              @click="
                analysisMode = 'somatic_paired';
                verifyResult = null;
              "
            >
              <span
                v-if="analysisMode === 'somatic_paired'"
                class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
              >
                <UIcon name="i-lucide-check" class="h-2.5 w-2.5" /> Selected
              </span>
              <div class="relative z-10 px-1">
                <div
                  class="text-[15px] font-bold tracking-tight text-slate-900 dark:text-white"
                >
                  Somatic Paired
                </div>
                <p
                  class="mt-0.5 text-[11.5px] text-slate-700/85 dark:text-slate-300 leading-snug"
                >
                  Mutect2 paired calling with matched tumor &amp; normal
                </p>
              </div>
              <div
                class="relative mt-3 h-[96px] w-full text-left pointer-events-none select-none"
              >
                <div
                  class="absolute left-1 bottom-0 w-[66%] rounded-t-xl bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-md p-2.5 transition-transform duration-200 group-hover:-translate-y-1"
                >
                  <div
                    class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100"
                  >
                    <span class="h-1.5 w-1.5 rounded-full bg-amber-500" /> Tumor
                  </div>
                  <div
                    class="mt-1.5 space-y-1 font-mono text-[9px] text-slate-500"
                  >
                    <div
                      class="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 truncate"
                    >
                      P1_T_R1.fastq.gz
                    </div>
                    <div
                      class="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 truncate"
                    >
                      P1_T_R2.fastq.gz
                    </div>
                  </div>
                </div>
                <div
                  class="absolute right-1 bottom-0 w-[60%] rounded-t-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-lg p-2.5 translate-y-1.5 transition-transform duration-200 group-hover:translate-y-0"
                >
                  <div
                    class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100"
                  >
                    <span class="h-1.5 w-1.5 rounded-full bg-sky-500" /> Normal
                  </div>
                  <div
                    class="mt-1 font-mono text-[9px] text-slate-500 space-y-1"
                  >
                    <div
                      class="rounded bg-sky-50 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300 px-1.5 py-0.5 truncate"
                    >
                      P1_N_paired.bam
                    </div>
                    <div
                      class="text-[8.5px] text-teal-600 dark:text-teal-400 font-semibold"
                    >
                      Mutect2 + PoN
                    </div>
                  </div>
                </div>
              </div>
            </button>

            <!-- Card 2: Somatic Tumor-Only (Sky Blue) -->
            <button
              type="button"
              class="pastel-card-sky card-lift group relative overflow-hidden rounded-[20px] pt-4 px-4 pb-0 text-center flex flex-col justify-between min-h-[196px] cursor-pointer border-2 transition-all col-span-2"
              :class="
                analysisMode === 'somatic_tumoronly'
                  ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                  : 'border-white/75 dark:border-slate-700/60 shadow-sm hover:shadow-md'
              "
              @click="
                analysisMode = 'somatic_tumoronly';
                verifyResult = null;
              "
            >
              <span
                v-if="analysisMode === 'somatic_tumoronly'"
                class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
              >
                <UIcon name="i-lucide-check" class="h-2.5 w-2.5" /> Selected
              </span>
              <div class="relative z-10 px-1">
                <div
                  class="text-[15px] font-bold tracking-tight text-slate-900 dark:text-white"
                >
                  Somatic Tumor-Only
                </div>
                <p
                  class="mt-0.5 text-[11.5px] text-slate-700/85 dark:text-slate-300 leading-snug"
                >
                  Single-sample Mutect2 filtered against gnomAD
                </p>
              </div>
              <div
                class="relative mt-3 h-[96px] w-full text-left pointer-events-none select-none"
              >
                <div
                  class="absolute left-3 bottom-2 w-[52%] -rotate-2 rounded-xl bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-md p-2 transition-transform duration-200 group-hover:rotate-0 group-hover:-translate-y-1"
                >
                  <div
                    class="text-[9.5px] font-bold text-slate-800 dark:text-slate-100 mb-1"
                  >
                    Pipeline
                  </div>
                  <div
                    class="space-y-0.5 text-[9px] text-slate-600 dark:text-slate-300 font-mono"
                  >
                    <div class="flex items-center gap-1.5">
                      <span class="h-1.5 w-1.5 rounded-full bg-teal-500" />
                      BWA-MEM
                    </div>
                    <div class="flex items-center gap-1.5">
                      <span class="h-1.5 w-1.5 rounded-full bg-sky-500" />
                      Mutect2
                    </div>
                    <div class="flex items-center gap-1.5">
                      <span class="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                      ANNOVAR
                    </div>
                  </div>
                </div>
                <div
                  class="absolute right-3 bottom-3 w-[48%] rotate-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-lg p-2 transition-transform duration-200 group-hover:rotate-0 group-hover:-translate-y-1"
                >
                  <div
                    class="text-[9.5px] font-bold text-slate-800 dark:text-slate-100 mb-1"
                  >
                    Filters
                  </div>
                  <div
                    class="space-y-0.5 text-[9px] font-mono text-sky-700 dark:text-sky-300"
                  >
                    <div># gnomAD AF</div>
                    <div># PASS only</div>
                    <div># exonic rare</div>
                  </div>
                </div>
              </div>
            </button>

            <!-- Card 3: Germline (Mint Green) -->
            <!-- <button
              type="button"
              class="pastel-card-mint card-lift group relative overflow-hidden rounded-[20px] pt-4 px-4 pb-0 text-center flex flex-col justify-between min-h-[196px] cursor-pointer border-2 transition-all"
              :class="
                analysisMode === 'germline'
                  ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                  : 'border-white/75 dark:border-slate-700/60 shadow-sm hover:shadow-md'
              "
              @click="
                analysisMode = 'germline';
                verifyResult = null;
              "
            >
              <span
                v-if="analysisMode === 'germline'"
                class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
              >
                <UIcon name="i-lucide-check" class="h-2.5 w-2.5" /> Selected
              </span>
              <div class="relative z-10 px-1">
                <div
                  class="text-[15px] font-bold tracking-tight text-slate-900 dark:text-white"
                >
                  Germline
                </div>
                <p
                  class="mt-0.5 text-[11.5px] text-slate-700/85 dark:text-slate-300 leading-snug"
                >
                  GATK4 HaplotypeCaller &amp; rare exonic calls
                </p>
              </div>
              <div
                class="relative mt-3 h-[96px] w-full text-left pointer-events-none select-none"
              >
                <div
                  class="absolute inset-x-1 bottom-0 rounded-t-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-lg overflow-hidden transition-transform duration-200 group-hover:-translate-y-1"
                >
                  <div
                    class="flex items-center justify-between px-2.5 py-1 bg-slate-50 dark:bg-slate-800/80 border-b border-slate-100 dark:border-slate-800 text-[8.5px] font-mono text-slate-500"
                  >
                    <span>Gene</span>
                    <span>Consequence</span>
                    <span>AF</span>
                  </div>
                  <div
                    class="divide-y divide-slate-100 dark:divide-slate-800 text-[9.5px] font-mono"
                  >
                    <div class="flex items-center justify-between px-2.5 py-1">
                      <span
                        class="font-semibold text-slate-800 dark:text-slate-100"
                        >TP53</span
                      >
                      <span class="text-amber-600 dark:text-amber-400"
                        >missense</span
                      >
                      <span class="text-slate-500">0.0002</span>
                    </div>
                    <div class="flex items-center justify-between px-2.5 py-1">
                      <span
                        class="font-semibold text-slate-800 dark:text-slate-100"
                        >NOTCH1</span
                      >
                      <span class="text-rose-600 dark:text-rose-400"
                        >stopgain</span
                      >
                      <span class="text-slate-500">0.0000</span>
                    </div>
                  </div>
                </div>
              </div>
            </button> -->
          </div>
        </div>

        <!-- FilePond Dropzones with Matching Pastel Tones -->
        <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div
            class="rounded-[18px] bg-white/90 dark:bg-slate-900/60 border border-slate-200/80 dark:border-slate-800 p-4 space-y-2.5"
          >
            <div>
              <div class="text-sm font-semibold text-slate-900 dark:text-white">
                Sample Sheet
              </div>
              <p class="text-[11.5px] text-slate-500 mt-0.5">
                Columns:
                <code class="font-mono text-slate-700 dark:text-slate-300"
                  >patient_id, sample_name, sample_type, fastq_path</code
                >
              </p>
            </div>
            <ClientOnly>
              <FilePondField
                tone="indigo"
                accept=".tsv,.csv,.txt"
                title='Drop sample sheet or <span class="filepond--label-action">Browse</span>'
                subtitle="TSV / CSV · Absolute host FASTQ paths"
                @change="onSheetChanged"
              />
            </ClientOnly>
          </div>

          <div
            class="rounded-[18px] bg-white/90 dark:bg-slate-900/60 border border-slate-200/80 dark:border-slate-800 p-4 space-y-2.5"
          >
            <div>
              <div
                class="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white"
              >
                <span>Target Regions BED</span>
                <span
                  class="rounded-[7px] bg-slate-100 dark:bg-slate-800 border border-slate-200/80 dark:border-slate-700 px-2 py-0.5 text-[10.5px] font-medium text-slate-500 dark:text-slate-400"
                >
                  Optional
                </span>
              </div>
              <p class="text-[11.5px] text-slate-500 mt-0.5">
                Capture panel intervals (<code
                  class="font-mono text-slate-700 dark:text-slate-300"
                  >.bed</code
                >)
              </p>
            </div>
            <ClientOnly>
              <FilePondField
                tone="sky"
                accept=".bed"
                title='Drop target.bed or <span class="filepond--label-action">Browse</span>'
                subtitle=".bed file · Skip for untargeted mode"
                @change="onBedChanged"
              />
            </ClientOnly>
          </div>
        </div>

        <div class="flex justify-end pt-1">
          <UButton
            size="md"
            :loading="verifying"
            icon="i-lucide-shield-check"
            class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
            @click="verifyInputs"
          >
            Verify Host Paths &amp; Build Workflow Preview
          </UButton>
        </div>
      </div>
    </UCard>

    <!-- Step 2: Verification Diagnostics -->
    <UCard v-if="verifyResult">
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2.5">
            <UBadge :color="verifyResult.ok ? 'success' : 'error'" size="sm"
              >2</UBadge
            >
            <span class="font-semibold"
              >File Verification &amp; Pairing Check</span
            >
          </div>
          <div class="flex items-center gap-2 text-xs font-mono">
            <UBadge color="neutral" variant="subtle"
              >{{ verifyResult.counts.fastqs }} FASTQs</UBadge
            >
            <UBadge color="neutral" variant="subtle"
              >{{ verifyResult.counts.samples }} Samples</UBadge
            >
            <UBadge color="primary" variant="subtle"
              >{{ verifyResult.counts.patients }} Patients</UBadge
            >
            <UBadge
              :color="verifyResult.bed.ok ? 'success' : 'error'"
              variant="subtle"
            >
              {{ verifyResult.bed.message }}
            </UBadge>
          </div>
        </div>
      </template>

      <div v-if="verifyResult.errors.length" class="mb-4 space-y-2">
        <UAlert
          v-for="(err, idx) in verifyResult.errors"
          :key="idx"
          color="error"
          variant="subtle"
          :title="err"
        />
      </div>

      <div
        class="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800"
      >
        <table class="w-full text-left text-xs">
          <thead
            class="bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
          >
            <tr>
              <th class="px-3 py-2">Row</th>
              <th class="px-3 py-2">Patient</th>
              <th class="px-3 py-2">Sample</th>
              <th class="px-3 py-2">Type</th>
              <th class="px-3 py-2">Host FASTQ Path</th>
              <th class="px-3 py-2">Size</th>
              <th class="px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody
            class="divide-y divide-slate-100 dark:divide-slate-800 font-mono"
          >
            <tr v-for="r in verifyResult.rows" :key="r.row">
              <td class="px-3 py-2 text-slate-400">{{ r.row }}</td>
              <td class="px-3 py-2 font-semibold">{{ r.patient_id }}</td>
              <td class="px-3 py-2">{{ r.sample_name }}</td>
              <td class="px-3 py-2">
                <UBadge
                  :color="r.sample_type === 'tumor' ? 'warning' : 'info'"
                  variant="subtle"
                  size="xs"
                >
                  {{ r.sample_type || "?" }}
                </UBadge>
              </td>
              <td class="px-3 py-2 max-w-[340px] truncate">
                {{ r.fastq_path }}
              </td>
              <td class="px-3 py-2 whitespace-nowrap">{{ r.size_mb }} MB</td>
              <td class="px-3 py-2">
                <UBadge
                  :color="r.ok ? 'success' : 'error'"
                  variant="subtle"
                  size="xs"
                >
                  {{ r.message }}
                </UBadge>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>

    <!-- Step 3: Pre-launch Flow Diagram & Single-Select Retention Cards -->
    <div v-if="verifyResult?.ok" class="space-y-4">
      <div class="flex items-center gap-2.5">
        <UBadge color="primary" size="sm">3</UBadge>
        <h2 class="font-semibold text-base">
          Workflow Preview &amp; Intermediate Retention
        </h2>
      </div>

      <WorkflowLinkerGraph
        :nodes="verifyResult.dag.nodes"
        :edges="verifyResult.dag.edges"
        preview-mode
      />

      <UCard>
        <div class="space-y-5">
          <div>
            <div class="text-sm font-semibold mb-3">
              Intermediate File Retention
            </div>
            <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
              <button
                v-for="opt in retentionOptions"
                :key="opt.value"
                type="button"
                class="card-lift relative overflow-hidden text-left rounded-[20px] p-5 pb-4 transition-all cursor-pointer border-2 flex flex-col justify-between gap-4"
                :class="[
                  opt.tone,
                  retentionPolicy === opt.value
                    ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                    : 'border-white/75 dark:border-slate-700/60 shadow-sm hover:shadow-md',
                ]"
                @click="retentionPolicy = opt.value"
              >
                <div>
                  <div class="flex items-center justify-between gap-2 mb-1.5">
                    <span
                      class="inline-flex items-center gap-2 font-bold text-sm text-slate-900 dark:text-white"
                    >
                      <UIcon
                        :name="opt.icon"
                        class="h-4 w-4 text-slate-800 dark:text-slate-100"
                      />
                      {{ opt.label }}
                    </span>
                    <span
                      v-if="retentionPolicy === opt.value"
                      class="inline-flex items-center gap-1 rounded-[8px] bg-slate-900 dark:bg-white text-white dark:text-slate-900 px-2.5 py-0.5 text-[10px] font-semibold"
                    >
                      <UIcon name="i-lucide-check" class="h-3 w-3" /> Active
                    </span>
                    <span
                      v-else
                      class="rounded-full bg-white/75 dark:bg-slate-900/60 px-2 py-0.5 text-[10px] font-medium text-slate-700 dark:text-slate-300"
                    >
                      {{ opt.badge }}
                    </span>
                  </div>
                  <p
                    class="text-xs text-slate-700/85 dark:text-slate-300 leading-relaxed"
                  >
                    {{ opt.description }}
                  </p>
                </div>
                <div
                  class="rounded-xl bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700/80 p-2.5 shadow-sm"
                >
                  <div class="flex flex-wrap gap-1.5">
                    <span
                      v-for="tag in opt.kept"
                      :key="tag"
                      class="rounded-md bg-slate-100 dark:bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-700 dark:text-slate-300"
                    >
                      {{ tag }}
                    </span>
                  </div>
                </div>
              </button>
            </div>
          </div>

          <div class="flex justify-end">
            <UButton
              size="md"
              :loading="starting"
              icon="i-lucide-play"
              class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
              @click="startWorkflow"
            >
              Start Analysis
            </UButton>
          </div>
        </div>
      </UCard>
    </div>
  </div>
</template>
