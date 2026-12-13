export interface FileViewerState {
  // View 1: Node File Browser
  browserOpen: boolean
  browserFiles: FileEntry[]
  browserFilter: string
  browserFilterKind: 'all' | 'fastq' | 'bam' | 'table' | 'html' | 'pdf' | 'other'
  browserSelectedPath: string | null
  browserExpandedGroups: Set<string>

  // View 2: Full-Area File Viewer
  viewerOpen: boolean
  viewerPath: string | null
  viewerKind: 'fastq' | 'bam' | 'table' | 'html' | 'pdf' | 'other'
  viewerContent: any // varies by kind
  viewerLoading: boolean
  viewerError: string | null
  viewerFullscreen: boolean
  viewerHistory: string[] // for prev/next navigation
  viewerHistoryIndex: number

  // Shared
  projectId: number
  projectDir: string | null
}

export interface FileEntry {
  path: string
  name: string
  kind: 'fastq' | 'bam' | 'table' | 'html' | 'pdf' | 'other'
  size?: number
  mtime?: number
}

export interface FileGroup {
  label: string
  kind: FileEntry['kind']
  files: FileEntry[]
}

export function useFileViewer() {
  const state = reactive<FileViewerState>({
    browserOpen: false,
    browserFiles: [],
    browserFilter: '',
    browserFilterKind: 'all',
    browserSelectedPath: null,
    browserExpandedGroups: new Set(),

    viewerOpen: false,
    viewerPath: null,
    viewerKind: 'other',
    viewerContent: null,
    viewerLoading: false,
    viewerError: null,
    viewerFullscreen: false,
    viewerHistory: [],
    viewerHistoryIndex: -1,

    projectId: 0,
    projectDir: null,
  })

  function getFileKind(path: string): FileEntry['kind'] {
    const low = path.toLowerCase()
    if (low.endsWith('.fastq.gz') || low.endsWith('.fastq') || low.endsWith('.fq.gz') || low.endsWith('.fq')) return 'fastq'
    if (low.endsWith('.bam')) return 'bam'
    if (low.endsWith('.csv') || low.endsWith('.tsv') || low.endsWith('.vcf') || low.endsWith('.vcf.gz') || low.endsWith('.bed') || low.endsWith('.maf')) return 'table'
    if (low.endsWith('.html')) return 'html'
    if (low.endsWith('.pdf')) return 'pdf'
    return 'other'
  }

  function groupFiles(files: FileEntry[]): FileGroup[] {
    const groups: Record<string, FileEntry[]> = {}
    for (const f of files) {
      if (!groups[f.kind]) groups[f.kind] = []
      groups[f.kind].push(f)
    }
    const kindOrder: FileEntry['kind'][] = ['fastq', 'bam', 'table', 'html', 'pdf', 'other']
    const kindLabels: Record<FileEntry['kind'], string> = {
      fastq: 'FASTQ Files',
      bam: 'BAM Files',
      table: 'Table Files (CSV/TSV/VCF/BED)',
      html: 'HTML Reports',
      pdf: 'PDF Documents',
      other: 'Other Files',
    }
    return kindOrder
      .filter(k => groups[k]?.length)
      .map(k => ({
        label: kindLabels[k],
        kind: k,
        files: groups[k].sort((a, b) => a.name.localeCompare(b.name)),
      }))
  }

  function filteredFiles(): FileEntry[] {
    let result = state.browserFiles
    if (state.browserFilter) {
      const q = state.browserFilter.toLowerCase()
      result = result.filter(f => f.name.toLowerCase().includes(q))
    }
    if (state.browserFilterKind !== 'all') {
      result = result.filter(f => f.kind === state.browserFilterKind)
    }
    return result
  }

  function filteredGroups(): FileGroup[] {
    const files = filteredFiles()
    return groupFiles(files)
  }

  async function openBrowser(projectId: number, projectDir: string | null, files: string[]) {
    state.projectId = projectId
    state.projectDir = projectDir
    state.browserFiles = files.map(path => ({
      path,
      name: path.split('/').pop() || path,
      kind: getFileKind(path),
    }))
    state.browserFilter = ''
    state.browserFilterKind = 'all'
    state.browserSelectedPath = null
    state.browserExpandedGroups.clear()
    for (const g of groupFiles(state.browserFiles)) {
      state.browserExpandedGroups.add(g.kind)
    }
    state.browserOpen = true
  }

  function closeBrowser() {
    state.browserOpen = false
    state.browserFiles = []
    state.browserSelectedPath = null
    state.viewerHistory = []
    state.viewerHistoryIndex = -1
  }

  function toggleGroup(kind: FileEntry['kind']) {
    if (state.browserExpandedGroups.has(kind)) {
      state.browserExpandedGroups.delete(kind)
    } else {
      state.browserExpandedGroups.add(kind)
    }
  }

  function isGroupExpanded(kind: FileEntry['kind']) {
    return state.browserExpandedGroups.has(kind)
  }

  async function openViewer(path: string, orderedPaths?: string[]) {
    const kind = getFileKind(path)
    state.viewerPath = path
    state.viewerKind = kind
    state.viewerLoading = true
    state.viewerError = null
    state.viewerContent = null
    state.viewerOpen = true

    const list = orderedPaths?.length
      ? orderedPaths
      : (state.viewerHistory.includes(path)
          ? state.viewerHistory
          : filteredGroups().flatMap(g => g.files.map(f => f.path)))
    if (list.length) {
      state.viewerHistory = list
      const idx = list.indexOf(path)
      state.viewerHistoryIndex = idx >= 0 ? idx : 0
    } else {
      state.viewerHistory = [path]
      state.viewerHistoryIndex = 0
    }

    try {
      const apiBase = useApiBase()
      switch (kind) {
        case 'fastq': {
          const res = await $fetch<any>(`${apiBase}/projects/${state.projectId}/preview/fastq`, {
            query: { path, offset: 0, limit: 100 },
          })
          state.viewerContent = res
          break
        }
        case 'bam': {
          const res = await $fetch<any>(`${apiBase}/projects/${state.projectId}/preview/bam`, {
            query: { path, offset: 0, limit: 100 },
          })
          state.viewerContent = res
          break
        }
        case 'table': {
          const res = await $fetch<{ columns: string[]; rows: Record<string, string>[]; total_rows: number }>(
            `${apiBase}/projects/${state.projectId}/preview/table`,
            { query: { path, limit: 200 } }
          )
          state.viewerContent = res
          break
        }
        case 'html': {
          // HTML is loaded via iframe, just mark ready
          state.viewerContent = { url: `${apiBase}/projects/${state.projectId}/files/${path}` }
          break
        }
        case 'pdf': {
          state.viewerContent = { url: `${apiBase}/projects/${state.projectId}/files/${path}` }
          break
        }
        default: {
          state.viewerContent = { url: `${apiBase}/projects/${state.projectId}/files/${path}` }
        }
      }
    } catch (e: any) {
      state.viewerError = e?.message || 'Failed to load file preview'
    } finally {
      state.viewerLoading = false
    }
  }

  function closeViewer() {
    state.viewerOpen = false
    state.viewerPath = null
    state.viewerContent = null
    state.viewerError = null
    state.viewerFullscreen = false
  }

  function closeAll() {
    closeViewer()
    closeBrowser()
  }

  function canGoPrev() {
    return state.viewerHistoryIndex > 0
  }

  function canGoNext() {
    return state.viewerHistoryIndex < state.viewerHistory.length - 1
  }

  function goPrev() {
    if (canGoPrev()) {
      state.viewerHistoryIndex--
      const p = state.viewerHistory[state.viewerHistoryIndex]
      state.browserSelectedPath = p
      openViewer(p)
    }
  }

  function goNext() {
    if (canGoNext()) {
      state.viewerHistoryIndex++
      const p = state.viewerHistory[state.viewerHistoryIndex]
      state.browserSelectedPath = p
      openViewer(p)
    }
  }

  function toggleFullscreen() {
    state.viewerFullscreen = !state.viewerFullscreen
  }

  async function downloadFile(path: string) {
    const apiBase = useApiBase()
    window.open(`${apiBase}/projects/${state.projectId}/files/${path}`, '_blank')
  }

  async function openInFolder(path: string) {
    const tauri = (window as any).__TAURI__
    if (tauri?.core?.invoke) {
      try {
        await tauri.core.invoke('open_file_location', {
          projectDir: state.projectDir || '',
          relPath: path,
        })
      } catch (e: any) {
        console.error('open_file_location failed:', e?.message || e)
      }
      return
    }
    await downloadFile(path)
  }

  return {
    state,
    getFileKind,
    groupFiles,
    filteredFiles,
    filteredGroups,
    openBrowser,
    closeBrowser,
    toggleGroup,
    isGroupExpanded,
    openViewer,
    closeViewer,
    closeAll,
    canGoPrev,
    canGoNext,
    goPrev,
    goNext,
    toggleFullscreen,
    downloadFile,
    openInFolder,
  }
}