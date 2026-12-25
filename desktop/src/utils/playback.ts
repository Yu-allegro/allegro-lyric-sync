export const rates = [0.5, 0.75, 1, 1.25]

export function changeRate(current: number, step: number) {
  let index = rates.indexOf(current)
  if (index === -1) index = rates.indexOf(1)
  return rates[Math.min(rates.length - 1, Math.max(0, index + step))]
}

export function readPlayback() {
  try {
    const saved = JSON.parse(localStorage.getItem('allegro.playback') || '{}')
    return { rate: rates.includes(saved.rate) ? Number(saved.rate) : 1, light: saved.light === true }
  } catch {
    return { rate: 1, light: false }
  }
}
