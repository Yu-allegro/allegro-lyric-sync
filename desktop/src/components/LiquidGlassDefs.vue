<script setup lang="ts">
import { onMounted, ref } from 'vue'

const pillMap = ref('')
const cardMap = ref('')
const dialogMap = ref('')

function buildSdfBevelMap(width: number, height: number, radius: number, bevel: number): string {
  if (typeof document === 'undefined') return ''
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return ''

  const img = ctx.createImageData(width, height)
  const data = img.data
  const cx = (width - 1) / 2
  const cy = (height - 1) / 2
  const hx = width / 2
  const hy = height / 2
  const r = Math.min(radius, hx, hy)

  for (let y = 0; y < height; y++) {
    const dy = y - cy
    const sx = Math.abs(dy)
    const py = sx - (hy - r)
    const sySign = dy >= 0 ? 1 : -1

    for (let x = 0; x < width; x++) {
      const dx = x - cx
      const px = Math.abs(dx) - (hx - r)
      const sxSign = dx >= 0 ? 1 : -1

      const qx = Math.max(px, 0)
      const qy = Math.max(py, 0)
      const d = Math.hypot(qx, qy) + Math.min(Math.max(px, py), 0) - r

      let red = 128
      let green = 128

      if (d >= -bevel) {
        let nx = 0
        let ny = 0
        if (px > 0 || py > 0) {
          const len = Math.hypot(qx, qy) || 1
          nx = (sxSign * qx) / len
          ny = (sySign * qy) / len
        } else if (px > py) {
          nx = sxSign
        } else {
          ny = sySign
        }

        const u = Math.max(0, Math.min(1, (d + bevel) / bevel))
        const t = u * u
        red = Math.max(0, Math.min(255, Math.round(128 - nx * t * 120)))
        green = Math.max(0, Math.min(255, Math.round(128 - ny * t * 120)))
      }

      const idx = (y * width + x) * 4
      data[idx] = red
      data[idx + 1] = green
      data[idx + 2] = 128
      data[idx + 3] = 255
    }
  }

  ctx.putImageData(img, 0, 0)
  return canvas.toDataURL('image/png')
}

onMounted(() => {
  pillMap.value = buildSdfBevelMap(128, 64, 31, 14)
  cardMap.value = buildSdfBevelMap(128, 128, 22, 16)
  dialogMap.value = buildSdfBevelMap(128, 128, 28, 20)
})
</script>

<template>
  <svg
    aria-hidden="true"
    width="0"
    height="0"
    style="position: fixed; width: 0; height: 0; overflow: hidden; pointer-events: none;"
  >
    <defs>
      <filter
        id="lg-refract-pill"
        color-interpolation-filters="sRGB"
        x="0%"
        y="0%"
        width="100%"
        height="100%"
      >
        <feGaussianBlur in="SourceGraphic" stdDeviation="1.4" edgeMode="duplicate" result="blurred" />
        <feImage v-if="pillMap" :href="pillMap" preserveAspectRatio="none" result="map" />
        <feDisplacementMap
          v-if="pillMap"
          in="blurred"
          in2="map"
          scale="18"
          xChannelSelector="R"
          yChannelSelector="G"
          result="displaced"
        />
        <feColorMatrix
          :in="pillMap ? 'displaced' : 'blurred'"
          type="saturate"
          values="1.55"
        />
      </filter>

      <filter
        id="lg-refract-card"
        color-interpolation-filters="sRGB"
        x="0%"
        y="0%"
        width="100%"
        height="100%"
      >
        <feGaussianBlur in="SourceGraphic" stdDeviation="6" edgeMode="duplicate" result="blurred" />
        <feImage v-if="cardMap" :href="cardMap" preserveAspectRatio="none" result="map" />
        <feDisplacementMap
          v-if="cardMap"
          in="blurred"
          in2="map"
          scale="12"
          xChannelSelector="R"
          yChannelSelector="G"
          result="displaced"
        />
        <feColorMatrix
          :in="cardMap ? 'displaced' : 'blurred'"
          type="saturate"
          values="1.55"
        />
      </filter>

      <filter
        id="lg-refract-dialog"
        color-interpolation-filters="sRGB"
        x="0%"
        y="0%"
        width="100%"
        height="100%"
      >
        <feGaussianBlur in="SourceGraphic" stdDeviation="8" edgeMode="duplicate" result="blurred" />
        <feImage v-if="dialogMap" :href="dialogMap" preserveAspectRatio="none" result="map" />
        <feDisplacementMap
          v-if="dialogMap"
          in="blurred"
          in2="map"
          scale="16"
          xChannelSelector="R"
          yChannelSelector="G"
          result="displaced"
        />
        <feColorMatrix
          :in="dialogMap ? 'displaced' : 'blurred'"
          type="saturate"
          values="1.6"
        />
      </filter>
    </defs>
  </svg>
</template>
