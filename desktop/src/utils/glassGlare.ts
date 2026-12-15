let reducedMotionQuery: MediaQueryList | null = null

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false
  }
  if (!reducedMotionQuery) {
    reducedMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  }
  return reducedMotionQuery.matches
}

export function onGlassPointerMove(e: PointerEvent): void {
  if (prefersReducedMotion()) return
  const el = e.currentTarget as HTMLElement | null
  if (!el) return
  const rect = el.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  const gx = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100))
  const gy = Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100))
  el.style.setProperty('--gx', `${gx.toFixed(1)}%`)
  el.style.setProperty('--gy', `${gy.toFixed(1)}%`)
  el.style.setProperty('--glare-o', '1')
}

export function onGlassPointerLeave(e: PointerEvent): void {
  const el = e.currentTarget as HTMLElement | null
  if (!el) return
  el.style.setProperty('--glare-o', '0')
}
