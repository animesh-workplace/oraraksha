<script setup lang="ts">
import type { DagEdge, DagNode } from "~/components/WorkflowLinkerGraph.vue";
import { useLicenseStatus } from "@/composables/useLicenseStatus";

useSeoMeta({
  title: "OraRaksha — Oral Cancer Sequencing & Variant Explorer | BRIC-NIBMG",
  description:
    "Run somatic and germline oral cancer sequencing workflows, inspect MultiQC/MapInsights QC, and explore prioritized variants in OraRaksha by BRIC-NIBMG.",
  ogTitle: "OraRaksha — Oral Cancer Sequencing & Variant Explorer | BRIC-NIBMG",
  ogDescription:
    "Run somatic and germline oral cancer sequencing workflows and explore prioritized variants in OraRaksha by BRIC-NIBMG.",
  ogUrl: "https://research.nibmg.ac.in/oraraksha/",
});

useHead({
  link: [{ rel: "canonical", href: "https://research.nibmg.ac.in/oraraksha/" }],
  script: [
    {
      type: "application/ld+json",
      innerHTML: JSON.stringify({
        "@context": "https://schema.org",
        "@type": "WebApplication",
        name: "OraRaksha — Oral Cancer Sequencing & Variant Explorer",
        applicationCategory: "ScienceApplication",
        description:
          "Oral cancer whole-exome and genome sequencing pipeline and interactive variant explorer at BRIC-NIBMG.",
        url: "https://research.nibmg.ac.in/oraraksha/",
        publisher: {
          "@type": "Organization",
          name: "National Institute of Biomedical Genomics (BRIC-NIBMG)",
          url: "https://www.nibmg.ac.in",
        },
      }),
    },
  ],
});

interface VerifyFileRow {
  row: number;
  patient_id: string;
  sample_name: string;
  sample_type: string;
  fastq_path: string;
  filename: string;
  size_mb: number;
  ok: boolean;
  message: string;
}

interface VerifySampleCard {
  sampleName: string;
  sampleType: string;
  fileCount: number;
  sizeMb: number;
  ok: boolean;
}

interface VerifyPatientGroup {
  patientId: string;
  tumor: VerifySampleCard[];
  normal: VerifySampleCard[];
}

interface VerifyResponse {
  ok: boolean;
  errors: string[];
  rows: VerifyFileRow[];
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
const showBedUpload = ref(false);
const activeProjectId = ref<number | null>(null);
const verifying = ref(false);
const starting = ref(false);
const actionError = ref("");
const verifyResult = ref<VerifyResponse | null>(null);
const { licenseStatus } = useLicenseStatus();

// Stepper state
const currentStep = ref<1 | 2 | 3>(1);
const stepLabels = ["Workflow & Files", "Verification", "Launch"];

const verificationSamples = computed(() => {
  const samples = new Map<string, VerifySampleCard & { patientId: string }>();
  for (const row of verifyResult.value?.rows ?? []) {
    const key = `${row.patient_id}\u0000${row.sample_type}\u0000${row.sample_name}`;
    const sample = samples.get(key) ?? {
      patientId: row.patient_id,
      sampleName: row.sample_name,
      sampleType: row.sample_type,
      fileCount: 0,
      sizeMb: 0,
      ok: true,
    };
    sample.fileCount++;
    sample.sizeMb += row.size_mb;
    sample.ok = sample.ok && row.ok;
    samples.set(key, sample);
  }
  return [...samples.values()];
});

const verificationPatients = computed<VerifyPatientGroup[]>(() => {
  const patients = new Map<string, VerifyPatientGroup>();
  for (const sample of verificationSamples.value) {
    const patient = patients.get(sample.patientId) ?? {
      patientId: sample.patientId,
      tumor: [],
      normal: [],
    };
    const card = {
      sampleName: sample.sampleName,
      sampleType: sample.sampleType,
      fileCount: sample.fileCount,
      sizeMb: sample.sizeMb,
      ok: sample.ok,
    };
    if (sample.sampleType === "normal") patient.normal.push(card);
    else patient.tumor.push(card);
    patients.set(sample.patientId, patient);
  }
  return [...patients.values()].sort((a, b) =>
    a.patientId.localeCompare(b.patientId),
  );
});

const tumorSampleCount = computed(
  () =>
    verificationSamples.value.filter((sample) => sample.sampleType === "tumor")
      .length,
);
const normalSampleCount = computed(
  () =>
    verificationSamples.value.filter((sample) => sample.sampleType === "normal")
      .length,
);
const matchedPairCount = computed(
  () =>
    verificationPatients.value.filter(
      (patient) => patient.tumor.length && patient.normal.length,
    ).length,
);
const visiblePatientIds = computed(() =>
  verificationPatients.value.slice(0, 3).map((patient) => patient.patientId),
);

function readLabel(filename: string) {
  const match = filename.match(/(?:^|[._-])R?([12])(?:[._-]|$)/i);
  return match ? `R${match[1]}` : "—";
}

function formatFileSize(sizeMb: number) {
  return sizeMb >= 1024
    ? `${(sizeMb / 1024).toFixed(1)} GB`
    : `${sizeMb.toFixed(1)} MB`;
}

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
    const blob = new Blob([text], {
      type: "text/tab-separated-values;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (e: any) {
    actionError.value =
      e?.message || "Could not download sample sheet template";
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

function toggleBedUpload() {
  if (showBedUpload.value) {
    bedFile.value = null;
    verifyResult.value = null;
    showBedUpload.value = false;
    return;
  }
  showBedUpload.value = true;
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

function handleStepNext() {
  if (currentStep.value === 1) {
    if (!sheetFile.value) {
      actionError.value = "Please provide a sample sheet";
      return;
    }
    verifyInputs().then(() => {
      if (verifyResult.value) {
        currentStep.value = 2;
      }
    });
  } else if (currentStep.value === 2) {
    currentStep.value = 3;
  }
}

function prevStep() {
  if (currentStep.value > 1) currentStep.value--;
}

function goToStep(n: 1 | 2 | 3) {
  // Only allow going to previous steps or next if current is valid
  if (
    n <= currentStep.value ||
    (currentStep.value === 1 && n === 2 && sheetFile.value) ||
    (currentStep.value === 2 && n === 3)
  ) {
    currentStep.value = n;
  }
}

function onKeydown(e: KeyboardEvent) {
  if (
    e.target instanceof HTMLInputElement ||
    e.target instanceof HTMLTextAreaElement
  )
    return;
  if (e.key === "ArrowRight") {
    if (currentStep.value < 3) currentStep.value++;
  }
  if (e.key === "ArrowLeft") {
    if (currentStep.value > 1) currentStep.value--;
  }
}

async function startWorkflow() {
  if (!activeProjectId.value || !verifyResult.value?.ok) return;

  // License check
  if (
    licenseStatus.value.state !== "valid" &&
    licenseStatus.value.state !== "offline"
  ) {
    window.dispatchEvent(new CustomEvent("open-license-modal"));
    return;
  }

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

onMounted(() => {
  window.addEventListener("keydown", onKeydown);
});
onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <div class="w-full">
    <section
      class="rounded-[24px] border border-slate-200 bg-slate-50 p-5 text-slate-900 shadow-xl dark:border-slate-700/80 dark:bg-gradient-to-br dark:from-slate-900 dark:via-slate-800 dark:to-indigo-950 dark:text-white md:p-8"
    >
      <div class="min-h-[70vh] flex flex-col">
        <!-- Stepper Header -->
        <div class="mb-6 flex items-center justify-between">
          <div>
            <h1
              class="text-2xl font-bold tracking-tight text-slate-900 dark:text-white"
            >
              New Sequencing Analysis
            </h1>
            <p class="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
              {{
                currentStep === 2
                  ? "Verify uploaded files, sample pairing, and FASTQ data integrity."
                  : "Choose a workflow and upload the files for analysis."
              }}
            </p>
          </div>
        </div>

        <!-- Numbered steps with their labels directly underneath -->
        <div class="mb-7 grid grid-cols-3">
          <div
            v-for="(label, idx) in stepLabels"
            :key="label"
            class="relative flex min-w-0 flex-col items-center gap-2"
          >
            <div
              v-if="idx < stepLabels.length - 1"
              class="absolute left-1/2 top-5 h-0.5 w-full transition-colors duration-300"
              :class="
                idx + 1 < currentStep
                  ? 'bg-emerald-500'
                  : 'bg-slate-200 dark:bg-slate-700'
              "
            />
            <div
              class="relative z-10 flex h-10 w-10 items-center justify-center rounded-full font-mono text-sm font-bold transition-[background-color,color,box-shadow] duration-300"
              :class="
                idx + 1 < currentStep
                  ? 'bg-emerald-500 text-white'
                  : idx + 1 === currentStep
                    ? 'bg-slate-900 text-white ring-4 ring-slate-900/10 shadow-md dark:bg-white dark:text-slate-900 dark:ring-white/20'
                    : 'bg-slate-200 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
              "
              :aria-current="idx + 1 === currentStep ? 'step' : undefined"
            >
              <UIcon
                v-if="idx + 1 < currentStep"
                name="i-lucide-check"
                class="h-4 w-4"
              />
              <span v-else>{{ idx + 1 }}</span>
            </div>
            <span
              class="relative z-10 max-w-full px-1 text-center text-[11px] leading-tight sm:text-xs"
              :class="
                idx + 1 === currentStep
                  ? 'font-semibold text-slate-900 dark:text-white'
                  : 'font-medium text-slate-500 dark:text-slate-400'
              "
              >{{ label }}</span
            >
          </div>
        </div>

        <!-- Error Alert -->
        <div class="mb-4" v-if="actionError">
          <UAlert
            color="error"
            variant="subtle"
            :title="actionError"
            class="rounded-[14px] border border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-200"
          />
        </div>

        <!-- Step Content -->
        <div class="flex-1">
          <!-- Step 1: Workflow Selection & File Upload -->
          <div v-if="currentStep === 1" class="space-y-6 animate-fade-in">
            <!-- Analysis Name -->
            <UCard
              class="border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900"
            >
              <template #header>
                <div
                  class="flex items-center gap-2.5 text-slate-900 dark:text-white"
                >
                  <span
                    class="inline-flex h-6 w-6 items-center justify-center rounded-[8px] bg-slate-100 font-mono text-[11px] font-bold text-slate-700 dark:bg-white/15 dark:text-slate-100"
                    >1</span
                  >
                  <span class="font-semibold text-[15px]"
                    >Workflow &amp; Input Files</span
                  >
                </div>
              </template>

              <div class="space-y-6">
                <div class="max-w-xl space-y-2">
                  <label
                    for="analysis-name-input"
                    class="flex items-center gap-2 text-sm font-semibold text-slate-700 dark:text-white/90"
                  >
                    <span>Analysis Name</span>
                    <span
                      class="rounded-[8px] bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                      >Optional</span
                    >
                  </label>
                  <UInput
                    id="analysis-name-input"
                    v-model="projectName"
                    size="lg"
                    placeholder="e.g. oral_cohort_batch_01"
                    class="w-full"
                    :ui="{
                      base: 'bg-white text-slate-900 placeholder:text-slate-400 dark:bg-slate-950 dark:text-white dark:placeholder:text-slate-400',
                    }"
                  />
                </div>

                <!-- Workflow Selection Cards -->
                <div>
                  <div
                    class="flex items-center justify-between gap-3 border-b border-slate-200 pb-2 text-sm font-semibold text-slate-900 dark:border-slate-700 dark:text-slate-100 mb-3"
                  >
                    Select Workflow
                  </div>
                  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <!-- Somatic Paired -->
                    <button
                      type="button"
                      class="workflow-option pastel-card-indigo group relative overflow-hidden rounded-[18px] px-4 pt-3 pb-0 text-center flex flex-col justify-between min-h-[164px] cursor-pointer transition-[border-color,box-shadow,background-color] duration-300 ease-out"
                      :class="
                        analysisMode === 'somatic_paired'
                          ? 'workflow-option--selected border-slate-700 dark:border-slate-300 ring-4 ring-slate-700/40 dark:ring-slate-400/35'
                          : 'border-slate-300 hover:border-slate-500 dark:border-slate-600/70 dark:hover:border-slate-400'
                      "
                      @click="
                        analysisMode = 'somatic_paired';
                        verifyResult = null;
                      "
                    >
                      <span
                        v-if="analysisMode === 'somatic_paired'"
                        class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
                      >
                        <UIcon name="i-lucide-check" class="h-2.5 w-2.5" />
                        Selected
                      </span>
                      <div class="relative z-10 px-1">
                        <div
                          class="text-[15px] font-bold tracking-tight text-slate-900 dark:text-slate-100"
                        >
                          Somatic Paired
                        </div>
                        <p
                          class="mt-0.5 text-[11.5px] leading-snug text-slate-700 dark:text-slate-300"
                        >
                          Mutect2 paired calling with matched tumor &amp; normal
                        </p>
                      </div>
                      <div
                        class="relative mt-2 h-[72px] w-full text-left pointer-events-none select-none"
                      >
                        <div
                          class="absolute left-1 bottom-0 w-[66%] rounded-t-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-2.5 transition-transform duration-300 ease-out group-hover:-translate-x-1"
                        >
                          <div
                            class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100"
                          >
                            <span
                              class="h-1.5 w-1.5 rounded-full bg-amber-500"
                            />
                            Tumor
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
                          class="absolute right-1 bottom-0 w-[60%] rounded-t-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-2.5 transition-transform duration-300 ease-out group-hover:translate-x-1"
                        >
                          <div
                            class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100"
                          >
                            <span class="h-1.5 w-1.5 rounded-full bg-sky-500" />
                            Normal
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

                    <!-- Somatic Tumor-Only -->
                    <button
                      type="button"
                      class="workflow-option pastel-card-sky group relative overflow-hidden rounded-[18px] px-4 pt-3 pb-0 text-center flex flex-col justify-between min-h-[164px] cursor-pointer transition-[border-color,box-shadow,background-color] duration-300 ease-out"
                      :class="
                        analysisMode === 'somatic_tumoronly'
                          ? 'workflow-option--selected border-slate-700 dark:border-slate-300 ring-4 ring-slate-700/40 dark:ring-slate-400/35'
                          : 'border-slate-300 hover:border-slate-500 dark:border-slate-600/70 dark:hover:border-slate-400'
                      "
                      @click="
                        analysisMode = 'somatic_tumoronly';
                        verifyResult = null;
                      "
                    >
                      <span
                        v-if="analysisMode === 'somatic_tumoronly'"
                        class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
                      >
                        <UIcon name="i-lucide-check" class="h-2.5 w-2.5" />
                        Selected
                      </span>
                      <div class="relative z-10 px-1">
                        <div
                          class="text-[15px] font-bold tracking-tight text-slate-900 dark:text-slate-100"
                        >
                          Somatic Tumor-Only
                        </div>
                        <p
                          class="mt-0.5 text-[11.5px] leading-snug text-slate-700 dark:text-slate-300"
                        >
                          Single-sample Mutect2 filtered against gnomAD
                        </p>
                      </div>
                      <div
                        class="relative mt-2 h-[72px] w-full text-left pointer-events-none select-none"
                      >
                        <div
                          class="absolute left-3 bottom-2 w-[52%] rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-2 -rotate-2 transition-transform duration-300 ease-out group-hover:rotate-0"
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
                              <span
                                class="h-1.5 w-1.5 rounded-full bg-teal-500"
                              />
                              BWA-MEM
                            </div>
                            <div class="flex items-center gap-1.5">
                              <span
                                class="h-1.5 w-1.5 rounded-full bg-sky-500"
                              />
                              Mutect2
                            </div>
                            <div class="flex items-center gap-1.5">
                              <span
                                class="h-1.5 w-1.5 rounded-full bg-emerald-500"
                              />
                              ANNOVAR
                            </div>
                          </div>
                        </div>
                        <div
                          class="absolute right-3 bottom-3 w-[48%] rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-2 rotate-2 transition-transform duration-300 ease-out group-hover:rotate-0"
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
                  </div>
                </div>

                <!-- Input Files -->
                <section class="space-y-3">
                  <div
                    class="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-2 dark:border-slate-700"
                  >
                    <div>
                      <h2
                        class="text-sm font-semibold text-slate-900 dark:text-white"
                      >
                        Input Files
                      </h2>
                      <p
                        class="mt-0.5 text-xs text-slate-500 dark:text-slate-400"
                      >
                        Sample sheet required · target BED optional
                      </p>
                    </div>
                    <UButton
                      variant="outline"
                      color="neutral"
                      size="sm"
                      :icon="showBedUpload ? 'i-lucide-x' : 'i-lucide-plus'"
                      class="text-xs"
                      @click="toggleBedUpload"
                      btn-press-bounce
                    >
                      {{
                        showBedUpload
                          ? "Remove target BED"
                          : "Add target BED (optional)"
                      }}
                    </UButton>
                  </div>

                  <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div
                      class="space-y-2.5 rounded-[18px] border border-emerald-200 bg-emerald-100/60 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/50"
                      :class="showBedUpload ? '' : 'md:col-span-2'"
                    >
                      <div
                        class="flex flex-wrap items-start justify-between gap-3"
                      >
                        <div>
                          <h3
                            class="text-sm font-semibold text-slate-800 dark:text-slate-100"
                          >
                            Sample Sheet
                          </h3>
                          <p
                            class="mt-0.5 text-[11.5px] text-slate-600 dark:text-slate-400"
                          >
                            Required columns:
                            <code
                              class="font-mono text-slate-700 dark:text-slate-300"
                              >patient_id, sample_name, sample_type,
                              fastq_path</code
                            >
                          </p>
                        </div>
                        <UButton
                          variant="outline"
                          color="neutral"
                          size="xs"
                          icon="i-lucide-file-spreadsheet"
                          class="shrink-0"
                          @click="downloadTemplate"
                          btn-press-bounce
                          >Download TSV template</UButton
                        >
                      </div>
                      <ClientOnly>
                        <FilePondField
                          tone="mint"
                          accept=".tsv,.csv,.txt"
                          title='Drop sample sheet or <span class="filepond--label-action">Browse</span>'
                          subtitle="TSV / CSV · Absolute host FASTQ paths"
                          @change="onSheetChanged"
                        />
                      </ClientOnly>
                    </div>

                    <div
                      v-if="showBedUpload"
                      class="space-y-2.5 rounded-[18px] border border-emerald-200 bg-emerald-100/60 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/50"
                    >
                      <div>
                        <h3
                          class="text-sm font-semibold text-slate-800 dark:text-slate-100"
                        >
                          Target Regions BED
                        </h3>
                        <p
                          class="mt-0.5 text-[11.5px] text-slate-600 dark:text-slate-400"
                        >
                          Optional capture panel intervals (.bed)
                        </p>
                      </div>
                      <ClientOnly>
                        <FilePondField
                          tone="mint"
                          accept=".bed"
                          title='Drop target.bed or <span class="filepond--label-action">Browse</span>'
                          subtitle="Optional · switches to targeted mode"
                          @change="onBedChanged"
                        />
                      </ClientOnly>
                    </div>
                  </div>
                </section>

                <!-- Verification action -->
                <div
                  class="flex justify-end border-t border-slate-200 pt-4 dark:border-slate-700"
                >
                  <UButton
                    size="md"
                    :loading="verifying"
                    icon="i-lucide-shield-check"
                    class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
                    @click="handleStepNext"
                    :disabled="!sheetFile || verifying"
                    btn-press-bounce
                  >
                    Verify &amp; Continue
                  </UButton>
                </div>
              </div>
            </UCard>
          </div>

          <!-- Step 2: Verification -->
          <div v-if="currentStep === 2" class="space-y-4 animate-fade-in">
            <UCard
              class="border border-slate-200 bg-white text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <template #header>
                <div
                  class="flex flex-wrap items-center justify-between gap-x-6 gap-y-3"
                >
                  <div class="flex items-center gap-3">
                    <span
                      class="inline-flex h-6 w-6 items-center justify-center rounded-[8px] bg-slate-100 font-mono text-[11px] font-bold text-slate-700 dark:bg-white/15 dark:text-slate-100"
                      >2</span
                    >
                    <h2 class="text-base font-bold">
                      File Verification &amp; Pairing Check
                    </h2>
                    <UBadge
                      v-if="verifyResult?.ok"
                      color="success"
                      variant="subtle"
                      class="gap-1"
                    >
                      <UIcon name="i-lucide-check" class="h-3 w-3" /> Verified
                    </UBadge>
                  </div>
                  <div class="flex flex-wrap items-center gap-2 text-xs">
                    <span class="font-semibold"
                      >{{ verifyResult?.counts?.fastqs ?? 0 }} FASTQs ({{
                        verifyResult?.counts?.samples ?? 0
                      }}
                      pairs)</span
                    >
                    <span
                      class="hidden h-4 w-px bg-slate-200 sm:block dark:bg-slate-700"
                    />
                    <span class="font-semibold"
                      >{{ verificationSamples.length }} Samples</span
                    >
                    <UBadge color="warning" variant="subtle"
                      >{{ tumorSampleCount }} Tumor</UBadge
                    >
                    <UBadge color="info" variant="subtle"
                      >{{ normalSampleCount }} Normal</UBadge
                    >
                    <span
                      class="hidden h-4 w-px bg-slate-200 sm:block dark:bg-slate-700"
                    />
                    <span class="font-semibold"
                      >{{ verifyResult?.counts?.patients ?? 0 }} Patients</span
                    >
                    <UBadge
                      v-for="patientId in visiblePatientIds"
                      :key="patientId"
                      color="neutral"
                      variant="subtle"
                      class="font-mono"
                      >{{ patientId }}</UBadge
                    >
                    <UBadge :color="verifyResult?.bed?.regions ? 'primary' : 'neutral'" variant="subtle">
                      {{
                        verifyResult?.bed?.regions
                          ? `(Custom BED) (${verifyResult.bed.regions} regions)`
                          : "(Default BED)"
                      }}
                    </UBadge>
                  </div>
                </div>
              </template>

              <div v-if="verifyResult?.errors?.length" class="space-y-2">
                <UAlert
                  v-for="(err, idx) in verifyResult.errors"
                  :key="idx"
                  color="error"
                  variant="subtle"
                  :title="err"
                  class="rounded-xl border border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-200"
                />
              </div>

              <div
                v-if="verifyResult?.ok"
                class="flex items-start gap-2.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
              >
                <UIcon
                  name="i-lucide-circle-check"
                  class="mt-0.5 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400"
                />
                <span>
                  All {{ verifyResult.rows.length }} FASTQ files validated
                  successfully.
                  <template v-if="analysisMode === 'somatic_paired'"
                    >{{ matchedPairCount }} matched tumor-normal pairs
                    identified, paths verified, file formats checked.</template
                  >
                  <template v-else
                    >Read pairs identified, paths verified, file formats
                    checked.</template
                  >
                </span>
              </div>

              <div
                class="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.75fr)_minmax(310px,0.9fr)]"
              >
                <!-- Verified FASTQ table -->
                <section
                  class="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900/50"
                >
                  <div
                    class="border-b border-slate-200 px-4 py-3 dark:border-slate-700"
                  >
                    <h3 class="text-sm font-bold">Verified FASTQ Files</h3>
                  </div>
                  <div class="max-h-[430px] overflow-auto">
                    <table class="w-full min-w-[760px] text-left text-xs">
                      <thead
                        class="sticky top-0 z-10 bg-slate-50 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                      >
                        <tr>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Row
                          </th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Patient
                          </th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Sample
                          </th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Type
                          </th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Read
                          </th>
                          <th class="px-3 py-2.5 font-semibold">File Path</th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Size
                          </th>
                          <th
                            class="whitespace-nowrap px-3 py-2.5 font-semibold"
                          >
                            Status
                          </th>
                        </tr>
                      </thead>
                      <tbody
                        class="divide-y divide-slate-100 dark:divide-slate-800"
                      >
                        <tr
                          v-for="r in verifyResult?.rows ?? []"
                          :key="r.row"
                          class="transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/60"
                        >
                          <td
                            class="px-3 py-2.5 text-slate-500 dark:text-slate-400"
                          >
                            {{ r.row }}
                          </td>
                          <td
                            class="px-3 py-2.5 font-medium text-slate-800 dark:text-slate-200"
                          >
                            {{ r.patient_id }}
                          </td>
                          <td
                            class="px-3 py-2.5 font-medium text-slate-900 dark:text-slate-100"
                          >
                            {{ r.sample_name }}
                          </td>
                          <td class="px-3 py-2.5">
                            <UBadge
                              :color="
                                r.sample_type === 'tumor' ? 'warning' : 'info'
                              "
                              variant="subtle"
                              size="xs"
                              >{{ r.sample_type || "?" }}</UBadge
                            >
                          </td>
                          <td
                            class="px-3 py-2.5 font-mono text-slate-600 dark:text-slate-300"
                          >
                            {{ readLabel(r.filename) }}
                          </td>
                          <td
                            class="max-w-[300px] truncate px-3 py-2.5 font-mono text-slate-700 dark:text-slate-300"
                            :title="r.fastq_path"
                          >
                            {{ r.fastq_path }}
                          </td>
                          <td
                            class="whitespace-nowrap px-3 py-2.5 text-slate-600 dark:text-slate-400"
                          >
                            {{ formatFileSize(r.size_mb) }}
                          </td>
                          <td class="px-3 py-2.5">
                            <UBadge
                              :color="r.ok ? 'success' : 'error'"
                              variant="subtle"
                              size="xs"
                            >
                              <UIcon
                                v-if="r.ok"
                                name="i-lucide-check"
                                class="mr-1 h-3 w-3"
                              />{{ r.ok ? "Verified" : r.message }}
                            </UBadge>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </section>

                <!-- Patient pairing and checks -->
                <aside class="space-y-3">
                  <section
                    class="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900/50"
                  >
                    <div class="mb-3">
                      <h3 class="text-sm font-bold">
                        Pairing &amp; Data Integrity
                      </h3>
                      <p
                        class="mt-0.5 text-xs text-slate-500 dark:text-slate-400"
                      >
                        {{
                          analysisMode === "somatic_paired"
                            ? "Matched Tumor-Normal cohorts detected"
                            : "Samples grouped by patient"
                        }}
                      </p>
                    </div>
                    <div
                      class="max-h-[360px] space-y-2 overflow-y-auto overscroll-contain pr-1"
                    >
                      <div
                        v-for="patient in verificationPatients"
                        :key="patient.patientId"
                        class="rounded-lg border border-slate-200 dark:border-slate-700"
                      >
                        <div
                          class="flex items-center justify-between gap-2 rounded-t-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/80"
                        >
                          <span class="text-xs font-semibold"
                            >Patient: {{ patient.patientId }}</span
                          >
                          <UBadge
                            :color="
                              patient.tumor.length && patient.normal.length
                                ? 'success'
                                : 'neutral'
                            "
                            variant="subtle"
                            size="xs"
                          >
                            {{
                              patient.tumor.length && patient.normal.length
                                ? "Complete Pair"
                                : analysisMode === "somatic_paired"
                                  ? "Pair Incomplete"
                                  : "Ready"
                            }}
                          </UBadge>
                        </div>
                        <div class="grid grid-cols-1 gap-2 p-2 sm:grid-cols-2">
                          <div
                            v-for="sample in patient.tumor"
                            :key="`tumor-${sample.sampleName}`"
                            class="rounded-md border border-slate-200 px-2.5 py-2 dark:border-slate-700"
                          >
                            <div class="truncate text-xs font-semibold">
                              Tumor: {{ sample.sampleName }}
                            </div>
                            <div
                              class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400"
                            >
                              {{ sample.fileCount }} files,
                              {{ formatFileSize(sample.sizeMb) }}
                            </div>
                          </div>
                          <div
                            v-for="sample in patient.normal"
                            :key="`normal-${sample.sampleName}`"
                            class="rounded-md border border-slate-200 px-2.5 py-2 dark:border-slate-700"
                          >
                            <div class="truncate text-xs font-semibold">
                              Normal: {{ sample.sampleName }}
                            </div>
                            <div
                              class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400"
                            >
                              {{ sample.fileCount }} files,
                              {{ formatFileSize(sample.sizeMb) }}
                            </div>
                          </div>
                          <div
                            v-if="
                              !patient.normal.length &&
                              analysisMode !== 'somatic_paired'
                            "
                            class="rounded-md border border-dashed border-slate-200 px-2.5 py-2 text-[11px] text-slate-500 dark:border-slate-700 dark:text-slate-400"
                          >
                            Normal sample not required
                          </div>
                        </div>
                      </div>
                    </div>
                  </section>
                </aside>
              </div>

              <div
                class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4 dark:border-slate-700"
              >
                <UButton
                  variant="outline"
                  color="neutral"
                  icon="i-lucide-chevron-left"
                  @click="prevStep"
                  btn-press-bounce
                  >Back</UButton
                >
                <span
                  class="hidden text-xs text-slate-500 dark:text-slate-400 sm:block"
                  >Step 2 of 3 · Review complete</span
                >
                <UButton
                  size="md"
                  icon="i-lucide-chevron-right"
                  trailing
                  class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
                  @click="handleStepNext"
                  :disabled="!verifyResult?.ok"
                  btn-press-bounce
                >
                  Continue to Launch
                </UButton>
              </div>
            </UCard>
          </div>

          <!-- Step 3: Workflow Preview & Retention + Launch -->
          <div
            v-if="currentStep === 3 && verifyResult?.ok"
            class="space-y-4 animate-fade-in"
          >
            <!-- Workflow DAG Preview -->
            <UCard
              class="border-slate-200 bg-white text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <template #header>
                <div
                  class="flex items-center gap-2.5 text-slate-900 dark:text-slate-100"
                >
                  <span
                    class="inline-flex h-6 w-6 items-center justify-center rounded-[8px] bg-slate-100 font-mono text-[11px] font-bold text-slate-700 dark:bg-white/15 dark:text-slate-100"
                    >3</span
                  >
                  <span class="font-semibold text-base">Workflow Preview</span>
                </div>
              </template>
              <WorkflowLinkerGraph
                :nodes="verifyResult.dag.nodes"
                :edges="verifyResult.dag.edges"
                preview-mode
              />
            </UCard>

            <!-- Retention Policy Selection -->
            <UCard
              class="border-slate-200 bg-white text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <template #header>
                <div
                  class="flex items-center gap-2.5 text-slate-900 dark:text-slate-100"
                >
                  <span class="font-semibold text-base"
                    >Intermediate File Retention</span
                  >
                </div>
              </template>
              <div class="space-y-4">
                <p class="-mt-2 text-xs text-slate-500 dark:text-slate-400">
                  Choose which intermediate data files to keep after pipeline
                  completion.
                </p>
                <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <button
                    v-for="opt in retentionOptions"
                    :key="opt.value"
                    type="button"
                    class="workflow-option relative overflow-hidden text-left rounded-[18px] p-4 pb-3 cursor-pointer flex flex-col justify-between gap-3 transition-[border-color,box-shadow] duration-300 ease-out"
                    :class="[
                      opt.tone,
                      retentionPolicy === opt.value
                        ? 'workflow-option--selected border-slate-700 dark:border-slate-300 ring-4 ring-slate-700/40 dark:ring-slate-400/35 shadow-lg dark:shadow-lg'
                        : 'border-slate-300 hover:border-slate-500 dark:border-slate-600/70 dark:hover:border-slate-400',
                    ]"
                    @click="retentionPolicy = opt.value"
                  >
                    <div>
                      <div
                        class="flex items-center justify-between gap-2 mb-1.5"
                      >
                        <span
                          class="inline-flex items-center gap-2 font-bold text-sm text-slate-900 dark:text-slate-100"
                        >
                          <UIcon
                            :name="opt.icon"
                            class="h-4 w-4 text-slate-700 dark:text-slate-200"
                          />
                          {{ opt.label }}
                        </span>
                        <span
                          v-if="retentionPolicy === opt.value"
                          class="inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2.5 py-0.5 text-[10px] font-semibold"
                        >
                          <UIcon name="i-lucide-check" class="h-3 w-3" /> Active
                        </span>
                        <span
                          v-else
                          class="rounded-full bg-white/70 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:bg-black/15 dark:text-slate-300"
                          >{{ opt.badge }}</span
                        >
                      </div>
                      <p
                        class="text-xs text-slate-700 dark:text-slate-300 leading-relaxed"
                      >
                        {{ opt.description }}
                      </p>
                    </div>
                    <div
                      class="rounded-xl bg-white/60 dark:bg-slate-900/50 border border-slate-900/10 dark:border-white/10 p-2.5 shadow-sm"
                    >
                      <div class="flex flex-wrap gap-1.5">
                        <span
                          v-for="tag in opt.kept"
                          :key="tag"
                          class="rounded-md bg-white/70 dark:bg-white/10 px-2 py-0.5 font-mono text-[10px] text-slate-700 dark:text-slate-200"
                          >{{ tag }}</span
                        >
                      </div>
                    </div>
                  </button>
                </div>
              </div>
            </UCard>

            <!-- Launch footer -->
            <div class="flex flex-wrap items-center justify-between gap-3">
              <UButton
                variant="outline"
                color="neutral"
                icon="i-lucide-chevron-left"
                @click="prevStep"
                btn-press-bounce
                >Back</UButton
              >
              <div class="flex flex-wrap items-center justify-end gap-4">
                <span class="text-xs text-slate-500 dark:text-slate-400">
                  Ready to launch · {{ verifyResult.counts.patients }} patients
                  · {{ verifyResult.counts.fastqs }} FASTQ files
                </span>
                <UButton
                  size="md"
                  :loading="starting"
                  icon="i-lucide-play"
                  class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
                  @click="startWorkflow"
                  btn-press-bounce
                >
                  Start Analysis
                </UButton>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
