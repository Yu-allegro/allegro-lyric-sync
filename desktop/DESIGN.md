# DESIGN.md — Allegro Studio Glass (`desktop/`)

## 1. Visual Identity & Philosophy

**Allegro Studio Glass** pairs **Megurine Luka (巡音流歌)** signature sakura pink (`#ffbbcc`) with crystal-clear **Liquid Glass** optical refraction, Fresnel rim lighting, and precision audio-workbench ergonomics.

- **Mode**: Operate (task-first desktop workbench for audio alignment, waveform timing, and 4-track subtitle proofing).
- **Luka Sakura Palette**:
  - Signature Sakura Pink: `--luka` (`#ffbbcc`) — luminous aurora canvas, soft pills (`--accent-soft`), Fresnel specular rim sheen, and unplayed waveform bars.
  - Deep Rose-Berry Primary: `--accent` (`#bf3f6b`), `--accent-hover` (`#ae335e`), `--accent-active` (`#96284f`) — WCAG AA+ contrast (`> 5.0:1` with white ink) for primary capsules, sliding lens, and played waveform bars.
  - Warm Rose-Charcoal Ink: `--fg` (`#301a24`), `--fg-secondary` (`#684b58`), `--fg-muted` (`#765866`).
  - Complementary Semantics: sakura playhead `--pink` (`#d43d72`), studio mint `--mint` (`#3d9e86`), smoked dark rose-plum terminal (`#2a1922`).
- **Core Optical Stack**:
  1. **Luminous Sakura Aurora Backdrop**: multi-point `#ffbbcc` sakura mist, warm blush, and pearl light pools on `#app` (`#fff5f8`) so every translucent glass pane refracts soft rose depth.
  2. **Procedural SDF Convex Bevel Refraction (`LiquidGlassDefs.vue`)**: mathematically generated Signed-Distance-Field displacement maps (`#lg-refract-pill`, `#lg-refract-card`, `#lg-refract-dialog`) bend light smoothly along curved glass rims while leaving interior pixel displacement neutral (`128, 128`) so text stays razor sharp. Zero `feTurbulence`, zero resting CPU cost.
  3. **Physical Fresnel Specular Rims & Pointer Glare (`glassGlare.ts`)**: `::before` masked diagonal border sheen (`mask-composite: exclude`) + caustic top highlights + subtle pointer-tracking radial glare (`--gx`, `--gy`).

---

## 2. Surface Hierarchy

| Layer | Token / Class | Purpose |
| :--- | :--- | :--- |
| **Luka Aurora Canvas** | `--bg` (`#fff5f8`) + fixed multi-radial `#ffbbcc` sakura mesh | Chromatic backdrop behind floating glass chrome |
| **Floating Glass Dock** | `.glass-dock` (`--lg-bar-bg`, `blur(22px) saturate(1.9)`, `rounded-[20px]`) | Floating top navigation bar with full-capsule sliding lens |
| **Refractive Glass Card** | `.studio-card.studio-card-refract` (`--lg-card-bg`, `url(#lg-refract-card)`, `rounded-[22px]`) | Hero empty state and alignment setup cards (`01` / `02` / `03`) |
| **Dense Operate Glass Card** | `.studio-card.studio-card-dense` (`--lg-card-dense-bg`, `blur(18px) saturate(1.75)`) | High-frequency editing containers (`WaveformTimeline`, `SubtitleTable`, `LineInspector`) |
| **Recessed Glass Well** | `.lg-well` (`--lg-well-bg`, `blur(12px)`) | Timecode readout, micro-nudge pill clusters, summary previews |
| **Liquid Glass Lens & Capsule** | `.glass-lens`, `.glass-capsule` (`url(#lg-refract-pill)`) | Mode switcher active pill and floating drag-over hint capsule |
| **iOS 26 Liquid Glass Dialog** | `dialog.app-dialog` (`--lg-dialog-bg`, `url(#lg-refract-dialog)`, `rounded-[28px]`) | Modal dialogs with spring entry (`280ms`) and snappy exit (`160ms`) |
| **Smoked Rose Terminal** | `bg-[#2a1922]/88 backdrop-blur-xl` | Inference logs and `doctor` diagnostics output |

---

## 3. Motion, Swell & Operate-Mode Guardrails

- **Curves & Durations**:
  - `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`
  - `--ease-spring: cubic-bezier(0.22, 1.08, 0.36, 1)`
  - `--dur-fast: 160ms`, `--dur-med: 240ms`, `--dur-dialog: 280ms`
- **Hover Swell & Tactile Press**: `.btn-tactile` swells subtly on hover (`scale(1.022)`) under `@media (hover: hover) and (pointer: fine)` and compresses crisply (`scale(0.96)`) on `:active:not(:disabled)`.
- **Sliding Glass Lens**: Animates purely via GPU `transform: translateX(...) scaleX(...)` (zero layout thrash).
- **Reduced Motion**: `@media (prefers-reduced-motion: reduce)` disables hover swell, press scale, pointer glare, and progress shimmer, shortening dialog fades to `100ms`.
- **Operate-Mode Discipline**: Dense table rows (`SubtitleTable`) and waveform canvas drags remain instant and distortion-free (`studio-card-dense` keeps interior contrast high).
