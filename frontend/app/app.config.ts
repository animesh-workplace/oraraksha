export default defineAppConfig({
  ui: {
    colors: {
      primary: 'slate',
      neutral: 'slate',
    },
    card: {
      slots: {
        root: 'rounded-[20px] bg-white/95 dark:bg-slate-900/95 ring-1 ring-slate-200/85 dark:ring-slate-800 shadow-[0_8px_28px_-16px_rgba(15,23,42,0.08)]',
      },
    },
    button: {
      slots: {
        base: 'rounded-[10px] font-medium tracking-[-0.01em] transition-all duration-150 cursor-pointer active:scale-[0.985]',
      },
    },
    input: {
      slots: {
        base: 'rounded-[10px]',
      },
    },
    badge: {
      slots: {
        base: 'rounded-[8px] font-medium',
      },
    },
  },
})
