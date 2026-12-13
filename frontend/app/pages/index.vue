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

// Stepper state
const currentStep = ref<1 | 2 | 3>(1);
const stepLabels = ['Workflow & Files', 'Verification', 'Launch'];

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

function handleStepNext() {
  if (currentStep.value === 1) {
    if (!sheetFile.value) {
      actionError.value = 'Please provide a sample sheet';
      return;
    }
    verifyInputs().then(() => {
      if (verifyResult.value?.ok) {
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
  if (n <= currentStep.value || (currentStep.value === 1 && n === 2 && sheetFile.value) || (currentStep.value === 2 && n === 3)) {
    currentStep.value = n;
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
  if (e.key === 'ArrowRight') {
    if (currentStep.value < 3) currentStep.value++;
  }
  if (e.key === 'ArrowLeft') {
    if (currentStep.value > 1) currentStep.value--;
  }
}

async function startWorkflow() {
  if (!activeProjectId.value || !verifyResult.value?.ok) return;

  // License check
  const { licenseStatus } = useLicenseStatus();
  if (licenseStatus.value.state !== 'valid' && licenseStatus.value.state !== 'offline') {
    window.dispatchEvent(new CustomEvent('open-license-modal'));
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
  window.addEventListener('keydown', onKeydown);
});
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <div class="min-h-screen bg-slate-50 dark:bg-slate-950">
    <!-- Blurred background overlay -->
    <div
      class="fixed inset-0 bg-slate-900/60 dark:bg-black/70 backdrop-blur-sm z-40"
      v-if="currentStep > 0"
      @click="currentStep = 1"
    />

    <!-- Stepper Container - 60vw, centered, no scroll -->
    <div class="fixed inset-0 z-50 flex items-start justify-center pt-10 px-4 pb-20 pointer-events-none">
      <div class="pointer-events-auto w-full max-w-[60vw] min-h-[calc(100vh-4rem)] flex flex-col">
        <!-- Stepper Header -->
        <div class="mb-6 flex items-center justify-between">
          <h1 class="text-2xl font-bold tracking-tight text-white">
            New Sequencing Analysis
          </h1>
          <UButton
            variant="outline"
            color="neutral"
            size="sm"
            icon="i-lucide-file-spreadsheet"
            class="h-9 px-3.5 rounded-[10px] text-[13px] btn-secondary-pro text-white border-white/30 hover:bg-white/10"
            @click="downloadTemplate"
            btn-press-bounce
          >
            Download Template
          </UButton>
        </div>

        <!-- Step Indicator -->
        <div class="mb-6 flex items-center gap-2">
          <template v-for="(label, idx) in stepLabels" :key="idx">
            <div class="flex items-center">
              <div
                class="relative flex h-10 w-10 items-center justify-center rounded-full font-mono text-sm font-bold transition-all"
                :class="[
                  idx + 1 < currentStep
                    ? 'bg-emerald-500 text-white'
                    : idx + 1 === currentStep
                    ? 'bg-white text-slate-900 ring-4 ring-white/30 shadow-lg'
                    : 'bg-white/20 text-white/60',
                ]"
              >
                <span v-if="idx + 1 < currentStep" class="text-[11px]">
                  <UIcon name="i-lucide-check" class="h-4 w-4" />
                </span>
                <span v-else>{{ idx + 1 }}</span>
              </div>
              <div
                v-if="idx < stepLabels.length - 1"
                class="hidden md:block h-1 w-16 mx-2 transition-colors"
                :class="idx + 1 < currentStep ? 'bg-emerald-500' : 'bg-white/20'"
              />
            </div>
          </template>
        </div>

        <!-- Step Labels -->
        <div class="mb-6 hidden md:flex items-center justify-between text-xs font-medium text-white/70">
          <span
            v-for="(label, idx) in stepLabels"
            :key="idx"
            class="w-1/3 text-center"
            :class="idx + 1 === currentStep ? 'text-white font-semibold' : ''"
          >
            {{ label }}
          </span>
        </div>

        <!-- Error Alert -->
        <div class="mb-4" v-if="actionError">
          <UAlert
            color="error"
            variant="subtle"
            :title="actionError"
            class="rounded-[14px] bg-red-500/20 border-red-500/30 text-white"
          />
        </div>

        <!-- Step Content -->
        <div class="flex-1 overflow-hidden">
          <!-- Step 1: Workflow Selection & File Upload -->
          <div v-if="currentStep === 1" class="space-y-6 animate-fade-in">
            <!-- Analysis Name -->
            <UCard class="bg-white/10 dark:bg-slate-900/50 border-white/20 dark:border-slate-700/50 backdrop-blur-lg">
              <template #header>
                <div class="flex items-center gap-2.5 text-white">
                  <span class="inline-flex h-6 w-6 items-center justify-center rounded-[8px] bg-white/20 font-mono text-[11px] font-bold">1</span>
                  <span class="font-semibold text-[15px]">Workflow &amp; Input Files</span>
                </div>
              </template>

              <div class="space-y-6">
                <div class="max-w-xl space-y-2">
                  <label for="analysis-name-input" class="flex items-center gap-2 text-sm font-semibold text-white/90">
                    <span>Analysis Name</span>
                    <span class="rounded-[8px] bg-white/10 px-2 py-0.5 text-[11px] font-medium text-white/60">Optional</span>
                  </label>
                  <UInput
                    id="analysis-name-input"
                    v-model="projectName"
                    size="lg"
                    placeholder="e.g. oral_cohort_batch_01"
                    class="w-full bg-white/5 border-white/20 text-white placeholder-white/40 focus:border-primary focus:ring-primary/20"
                  />
                </div>

                <!-- Workflow Selection Cards -->
                <div>
                  <div class="text-sm font-semibold text-white/90 mb-3">Select Workflow</div>
                  <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <!-- Somatic Paired -->
                    <button
                      type="button"
                      class="pastel-card-indigo card-lift group relative overflow-hidden rounded-[20px] pt-4 px-4 pb-0 text-center flex flex-col justify-between min-h-[196px] cursor-pointer border-2 transition-all"
                      :class="
                        analysisMode === 'somatic_paired'
                          ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                          : 'border-white/30 dark:border-slate-600/40 shadow-sm hover:shadow-md hover:border-white/50'
                      "
                      @click="analysisMode = 'somatic_paired'; verifyResult = null"
                    >
                      <span
                        v-if="analysisMode === 'somatic_paired'"
                        class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
                      >
                        <UIcon name="i-lucide-check" class="h-2.5 w-2.5" /> Selected
                      </span>
                      <div class="relative z-10 px-1">
                        <div class="text-[15px] font-bold tracking-tight text-white">Somatic Paired</div>
                        <p class="mt-0.5 text-[11.5px] text-white/80 leading-snug">Mutect2 paired calling with matched tumor &amp; normal</p>
                      </div>
                      <div class="relative mt-3 h-[96px] w-full text-left pointer-events-none select-none">
                        <div class="absolute left-1 bottom-0 w-[66%] rounded-t-xl bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-md p-2.5 transition-transform duration-200 group-hover:-translate-y-1">
                          <div class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100">
                            <span class="h-1.5 w-1.5 rounded-full bg-amber-500" /> Tumor
                          </div>
                          <div class="mt-1.5 space-y-1 font-mono text-[9px] text-slate-500">
                            <div class="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 truncate">P1_T_R1.fastq.gz</div>
                            <div class="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 truncate">P1_T_R2.fastq.gz</div>
                          </div>
                        </div>
                        <div class="absolute right-1 bottom-0 w-[60%] rounded-t-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-lg p-2.5 translate-y-1.5 transition-transform duration-200 group-hover:translate-y-0">
                          <div class="flex items-center gap-1.5 text-[10px] font-semibold text-slate-800 dark:text-slate-100">
                            <span class="h-1.5 w-1.5 rounded-full bg-sky-500" /> Normal
                          </div>
                          <div class="mt-1 font-mono text-[9px] text-slate-500 space-y-1">
                            <div class="rounded bg-sky-50 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300 px-1.5 py-0.5 truncate">P1_N_paired.bam</div>
                            <div class="text-[8.5px] text-teal-600 dark:text-teal-400 font-semibold">Mutect2 + PoN</div>
                          </div>
                        </div>
                      </div>
                    </button>

                    <!-- Somatic Tumor-Only -->
                    <button
                      type="button"
                      class="pastel-card-sky card-lift group relative overflow-hidden rounded-[20px] pt-4 px-4 pb-0 text-center flex flex-col justify-between min-h-[196px] cursor-pointer border-2 transition-all"
                      :class="
                        analysisMode === 'somatic_tumoronly'
                          ? 'border-slate-900/85 dark:border-white/85 ring-4 ring-slate-900/10 dark:ring-white/15 shadow-md'
                          : 'border-white/30 dark:border-slate-600/40 shadow-sm hover:shadow-md hover:border-white/50'
                      "
                      @click="analysisMode = 'somatic_tumoronly'; verifyResult = null"
                    >
                      <span
                        v-if="analysisMode === 'somatic_tumoronly'"
                        class="absolute top-2.5 right-2.5 inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2 py-0.5 text-[10px] font-semibold shadow-sm"
                      >
                        <UIcon name="i-lucide-check" class="h-2.5 w-2.5" /> Selected
                      </span>
                      <div class="relative z-10 px-1">
                        <div class="text-[15px] font-bold tracking-tight text-white">Somatic Tumor-Only</div>
                        <p class="mt-0.5 text-[11.5px] text-white/80 leading-snug">Single-sample Mutect2 filtered against gnomAD</p>
                      </div>
                      <div class="relative mt-3 h-[96px] w-full text-left pointer-events-none select-none">
                        <div class="absolute left-3 bottom-2 w-[52%] -rotate-2 rounded-xl bg-white/95 dark:bg-slate-900/95 border border-slate-200/80 dark:border-slate-700 shadow-md p-2 transition-transform duration-200 group-hover:rotate-0 group-hover:-translate-y-1">
                          <div class="text-[9.5px] font-bold text-slate-800 dark:text-slate-100 mb-1">Pipeline</div>
                          <div class="space-y-0.5 text-[9px] text-slate-600 dark:text-slate-300 font-mono">
                            <div class="flex items-center gap-1.5"><span class="h-1.5 w-1.5 rounded-full bg-teal-500" /> BWA-MEM</div>
                            <div class="flex items-center gap-1.5"><span class="h-1.5 w-1.5 rounded-full bg-sky-500" /> Mutect2</div>
                            <div class="flex items-center gap-1.5"><span class="h-1.5 w-1.5 rounded-full bg-emerald-500" /> ANNOVAR</div>
                          </div>
                        </div>
                        <div class="absolute right-3 bottom-3 w-[48%] rotate-2 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-lg p-2 transition-transform duration-200 group-hover:rotate-0 group-hover:-translate-y-1">
                          <div class="text-[9.5px] font-bold text-slate-800 dark:text-slate-100 mb-1">Filters</div>
                          <div class="space-y-0.5 text-[9px] font-mono text-sky-700 dark:text-sky-300">
                            <div># gnomAD AF</div>
                            <div># PASS only</div>
                            <div># exonic rare</div>
                          </div>
                        </div>
                      </div>
                    </button>
                  </div>
                </div>

                <!-- File Upload Dropzones -->
                <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div class="rounded-[18px] bg-white/10 dark:bg-slate-900/30 border border-white/20 dark:border-slate-700/50 p-4 space-y-2.5">
                    <div>
                      <div class="text-sm font-semibold text-white">Sample Sheet</div>
                      <p class="text-[11.5px] text-white/60 mt-0.5">Columns: <code class="font-mono text-white/80">patient_id, sample_name, sample_type, fastq_path</code></p>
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

                  <div class="rounded-[18px] bg-white/10 dark:bg-slate-900/30 border border-white/20 dark:border-slate-700/50 p-4 space-y-2.5">
                    <div>
                      <div class="flex items-center gap-2 text-sm font-semibold text-white">
                        <span>Target Regions BED</span>
                        <span class="rounded-[7px] bg-white/10 border border-white/20 px-2 py-0.5 text-[10.5px] font-medium text-white/60">Optional</span>
                      </div>
                      <p class="text-[11.5px] text-white/60 mt-0.5">Capture panel intervals (<code class="font-mono text-white/80">.bed</code>)</p>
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

                <!-- Verify Button -->
                <div class="flex justify-end pt-2">
                  <UButton
                    size="md"
                    :loading="verifying"
                    icon="i-lucide-shield-check"
                    class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
                    @click="handleStepNext"
                    btn-press-bounce
                  >
                    Verify &amp; Continue
                  </UButton>
                </div>
              </div>
            </UCard>
          </div>

          <!-- Step 2: Verification Results with Side Panel -->
          <div v-if="currentStep === 2" class="space-y-6 animate-fade-in">
            <UCard class="bg-white/10 dark:bg-slate-900/50 border-white/20 dark:border-slate-700/50 backdrop-blur-lg">
              <template #header>
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div class="flex items-center gap-2.5 text-white">
                    <UBadge :color="verifyResult?.ok ? 'success' : 'error'" size="sm">2</UBadge>
                    <span class="font-semibold">File Verification &amp; Pairing Check</span>
                  </div>
                  <div class="flex items-center gap-2 text-xs font-mono">
                    <UBadge color="neutral" variant="subtle" class="bg-white/10 text-white">{{ verifyResult?.counts.fastqs }} FASTQs</UBadge>
                    <UBadge color="neutral" variant="subtle" class="bg-white/10 text-white">{{ verifyResult?.counts.samples }} Samples</UBadge>
                    <UBadge color="primary" variant="subtle" class="bg-white/10 text-white">{{ verifyResult?.counts.patients }} Patients</UBadge>
                    <UBadge :color="verifyResult?.bed.ok ? 'success' : 'error'" variant="subtle">{{ verifyResult?.bed.message }}</UBadge>
                  </div>
                </div>
              </template>

              <div v-if="verifyResult?.errors?.length" class="mb-4 space-y-2">
                <UAlert v-for="(err, idx) in verifyResult.errors" :key="idx" color="error" variant="subtle" :title="err" class="rounded-[14px] bg-red-500/20 border-red-500/30 text-white" />
              </div>

              <div class="flex gap-4 h-[500px] min-h-[400px]">
                <!-- Main Table -->
                <div class="flex-1 min-w-0 overflow-hidden">
                  <div class="overflow-x-auto rounded-lg border border-white/20 dark:border-slate-700/50 h-full">
                    <table class="w-full text-left text-xs">
                      <thead class="bg-white/10 dark:bg-slate-800/50 text-white/70">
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
                      <tbody class="divide-y divide-white/10 dark:divide-slate-700/50 font-mono">
                        <tr v-for="r in verifyResult?.rows" :key="r.row" @click="openFilePanel(r)" class="cursor-pointer hover:bg-white/5">
                          <td class="px-3 py-2 text-white/50">{{ r.row }}</td>
                          <td class="px-3 py-2 font-semibold text-white">{{ r.patient_id }}</td>
                          <td class="px-3 py-2 text-white/90">{{ r.sample_name }}</td>
                          <td class="px-3 py-2">
                            <UBadge :color="r.sample_type === 'tumor' ? 'warning' : 'info'" variant="subtle" size="xs">{{ r.sample_type || "?" }}</UBadge>
                          </td>
                          <td class="px-3 py-2 max-w-[340px] truncate text-white/80">{{ r.fastq_path }}</td>
                          <td class="px-3 py-2 whitespace-nowrap text-white/70">{{ r.size_mb }} MB</td>
                          <td class="px-3 py-2">
                            <UBadge :color="r.ok ? 'success' : 'error'" variant="subtle" size="xs">{{ r.message }}</UBadge>
                          </td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>

                <!-- Side Panel for Workflow Files -->
                <USlideover v-model="showFilePanel" :open="showFilePanel" class="w-[380px] max-w-[90vw]" @close="closeFilePanel">
                  <template #header>
                    <div class="flex items-center justify-between w-full">
                      <span class="font-semibold text-white">Workflow Files</span>
                      <UButton variant="ghost" color="neutral" size="sm" icon="i-lucide-x" @click="closeFilePanel" class="text-white/70 hover:text-white" />
                    </div>
                  </template>
                  <div class="space-y-3 py-2" v-if="selectedFileRow">
                    <div class="px-4 pb-3 border-b border-white/10">
                      <p class="text-xs text-white/50 font-mono">{{ selectedFileRow.patient_id }} / {{ selectedFileRow.sample_name }}</p>
                      <p class="text-sm font-medium text-white truncate">{{ selectedFileRow.fastq_path }}</p>
                      <p class="text-xs text-white/60 mt-1">{{ selectedFileRow.size_mb }} MB • {{ selectedFileRow.message }}</p>
                    </div>
                    <div class="px-4 space-y-2">
                      <div class="text-xs font-semibold text-white/60 uppercase tracking-wide">Available Actions</div>
                      <UButton variant="outline" color="primary" class="w-full justify-start gap-2" icon="i-lucide-eye" @click="previewFile(selectedFileRow)" btn-press-bounce>Preview File</UButton>
                      <UButton variant="outline" color="neutral" class="w-full justify-start gap-2" icon="i-lucide-download" @click="downloadFile(selectedFileRow)" btn-press-bounce>Download</UButton>
                      <UButton variant="outline" color="neutral" class="w-full justify-start gap-2" icon="i-lucide-folder-open" @click="openInFileManager(selectedFileRow)" btn-press-bounce>Open in File Manager</UButton>
                    </div>
                  </div>
                  <div v-else class="flex-1 flex items-center justify-center text-white/50 text-sm">Click a row to view file details</div>
                </USlideover>
              </div>

              <!-- Navigation Buttons -->
              <div class="flex justify-between pt-4 border-t border-white/10">
                <UButton variant="outline" color="neutral" icon="i-lucide-chevron-left" @click="prevStep" btn-press-bounce>Back</UButton>
                <UButton
                  size="md"
                  icon="i-lucide-chevron-right"
                  class="h-10 px-5 rounded-[10px] text-[13px] btn-primary-pro"
                  @click="handleStepNext"
                  :disabled="!verifyResult?.ok"
                  btn-press-bounce
                >
                  Continue
                </UButton>
              </div>
            </UCard>
          </div>

          <!-- Step 3: Workflow Preview & Retention + Launch -->
          <div v-if="currentStep === 3 && verifyResult?.ok" class="space-y-6 animate-fade-in">
            <!-- Workflow DAG Preview -->
            <UCard class="bg-white/10 dark:bg-slate-900/50 border-white/20 dark:border-slate-700/50 backdrop-blur-lg">
              <template #header>
                <div class="flex items-center gap-2.5 text-white">
                  <UBadge color="primary" size="sm">3</UBadge>
                  <span class="font-semibold text-base">Workflow Preview</span>
                </div>
              </template>
              <WorkflowLinkerGraph :nodes="verifyResult.dag.nodes" :edges="verifyResult.dag.edges" preview-mode />
            </UCard>

            <!-- Retention Policy Selection -->
            <UCard class="bg-white/10 dark:bg-slate-900/50 border-white/20 dark:border-slate-700/50 backdrop-blur-lg">
              <template #header>
                <div class="flex items-center gap-2.5 text-white">
                  <span class="font-semibold text-base">Intermediate File Retention</span>
                </div>
              </template>
              <div class="space-y-5">
                <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <button
                    v-for="opt in retentionOptions"
                    :key="opt.value"
                    type="button"
                    class="card-lift relative overflow-hidden text-left rounded-[20px] p-5 pb-4 transition-all cursor-pointer border-2 flex flex-col justify-between gap-4"
                    :class="[
                      opt.tone,
                      retentionPolicy === opt.value
                        ? 'border-white/80 ring-4 ring-white/20 shadow-lg'
                        : 'border-white/30 dark:border-slate-600/40 shadow-sm hover:shadow-md hover:border-white/50',
                    ]"
                    @click="retentionPolicy = opt.value"
                  >
                    <div>
                      <div class="flex items-center justify-between gap-2 mb-1.5">
                        <span class="inline-flex items-center gap-2 font-bold text-sm text-white">
                          <UIcon :name="opt.icon" class="h-4 w-4 text-white/90" />
                          {{ opt.label }}
                        </span>
                        <span v-if="retentionPolicy === opt.value" class="inline-flex items-center gap-1 rounded-[8px] bg-white text-slate-900 px-2.5 py-0.5 text-[10px] font-semibold">
                          <UIcon name="i-lucide-check" class="h-3 w-3" /> Active
                        </span>
                        <span v-else class="rounded-full bg-white/10 px-2 py-0.5 text-[10px] font-medium text-white/70">{{ opt.badge }}</span>
                      </div>
                      <p class="text-xs text-white/70 leading-relaxed">{{ opt.description }}</p>
                    </div>
                    <div class="rounded-xl bg-white/10 dark:bg-slate-900/50 border border-white/20 p-2.5 shadow-sm">
                      <div class="flex flex-wrap gap-1.5">
                        <span v-for="tag in opt.kept" :key="tag" class="rounded-md bg-white/10 px-2 py-0.5 font-mono text-[10px] text-white/80">{{ tag }}</span>
                      </div>
                    </div>
                  </button>
                </div>

                <!-- Launch Button -->
                <div class="flex justify-end pt-4 border-t border-white/10">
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
            </UCard>

            <!-- Navigation -->
            <div class="flex justify-start">
              <UButton variant="outline" color="neutral" icon="i-lucide-chevron-left" @click="prevStep" btn-press-bounce>Back</UButton>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- License Activation Modal Trigger -->
    <Teleport to="body">
      <LicenseActivationModal v-if="showLicenseModal" @close="showLicenseModal = false" />
    </Teleport>
  </div>
</template>
