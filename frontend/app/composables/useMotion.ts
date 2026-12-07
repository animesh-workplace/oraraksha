import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import Lenis from 'lenis'

let lenisInstance: Lenis | null = null
let tickerBound = false
let pluginsRegistered = false

export function prefersReducedMotion(): boolean {
  if (!import.meta.client) return true
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export function initSmoothScroll(): () => void {
  if (!import.meta.client) return () => {}
  if (!pluginsRegistered) {
    gsap.registerPlugin(ScrollTrigger)
    pluginsRegistered = true
  }

  if (prefersReducedMotion()) {
    return () => {}
  }

  if (!lenisInstance) {
    lenisInstance = new Lenis({
      duration: 1.05,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      smoothWheel: true,
    })

    lenisInstance.on('scroll', ScrollTrigger.update)

    if (!tickerBound) {
      gsap.ticker.add((time) => {
        lenisInstance?.raf(time * 1000)
      })
      gsap.ticker.lagSmoothing(0)
      tickerBound = true
    }
  }

  return () => {
    lenisInstance?.destroy()
    lenisInstance = null
    tickerBound = false
    ScrollTrigger.getAll().forEach((st) => st.kill())
  }
}

export function refreshScrollTriggers(): void {
  if (!import.meta.client || prefersReducedMotion()) return
  requestAnimationFrame(() => {
    ScrollTrigger.refresh()
  })
}

export function useRevealContext(rootRef: Ref<HTMLElement | null>, onSetup: (ctx: { gsap: typeof gsap; ScrollTrigger: typeof ScrollTrigger }) => void) {
  let ctx: gsap.Context | null = null

  onMounted(() => {
    if (!import.meta.client || !rootRef.value) return
    if (!pluginsRegistered) {
      gsap.registerPlugin(ScrollTrigger)
      pluginsRegistered = true
    }

    if (prefersReducedMotion()) {
      return
    }

    ctx = gsap.context(() => {
      onSetup({ gsap, ScrollTrigger })
    }, rootRef.value)
  })

  onBeforeUnmount(() => {
    ctx?.revert()
    ctx = null
  })
}
