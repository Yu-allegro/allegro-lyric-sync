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

## 4. Quantitative Layout & Density System (Microsoft Fluent 2 + IBM Carbon)

### 4px base grid and IBM Carbon spacing scale

Use the Fluent 2 **4px** unit for layout. Reserve optical exceptions of 2px, 6px and 10px for hairlines, icon-label spacing and dense chips. Use the named Operate panel gap to keep the editor compact.

| Token | Value | Component spacing | Layout spacing in Operate mode |
| --- | ---: | --- | --- |
| `--space-1` | 2px | Optical inset | |
| `--space-2` | 4px | Label gap | |
| `--space-2-5` | 6px | Icon to label | |
| `--space-3` | 8px | Control cluster | |
| `--space-3-5` | 10px | Dense chip inset | |
| `--space-4` | 12px | Toolbar groups | Dense card padding |
| `--space-5` | 16px | Component inset | Section spacing |
| `--space-6` | 24px | | Dialog padding |
| `--space-7` | 32px | | Outside Operate mode |
| `--space-8` | 40px | | Outside Operate mode |

Component spacing spans **2–16px**. Layout spacing spans **12–24px** in Operate mode. Use `--gap-panel` (10px) between the stacked editor panels and `--pad-card` (20px) on standard cards.

### Control height and toolbar alignment

| Token | Height | Use |
| --- | ---: | --- |
| `--control-h-sm` | 28px | WaveformTimeline, SubtitleTable toolbar and LineInspector header |
| `--control-h-md` | 32px | TopToolbar buttons, mode capsule and LineInspector text inputs |
| `--control-h-lg` | 38px | Hero and primary workflow calls to action |

Every button, select and input on a toolbar row must use the same height token and center alignment. Measure composite controls at the outer edge. The 32px mode capsule contains 28px tabs and the 28px nudge wells contain 22px buttons. Never mix raw `.preview-control` with `.btn-secondary-studio` on a bar. Use `.btn-toggle-studio` for pressed states.

### Typography and radius

| Type token | Size | Radius token | Radius |
| --- | ---: | --- | ---: |
| `--text-2xs` | 11px | `--radius-xs` | 6px |
| `--text-xs` | 12px | `--radius-sm` | 8px |
| `--text-sm` | 13px | `--radius-md` | 12px |
| `--text-md` | 14px | `--radius-lg` | 16px |
| `--text-lg` | 16px | `--radius-xl` | 20px |
| `--text-xl` | 20px | `--radius-dialog` | 24px |
| | | `--radius-pill` | 9999px |

Use the type scale in new and refactored components. Ad hoc fractional sizes such as 11.5px, 12.5px, 13.5px and 14.5px are prohibited.

### Timeline vertical space budget in Operate mode

| Viewport | TopToolbar | WaveformTimeline | SubtitleTable | LineInspector | Footer |
| --- | --- | --- | --- | --- | --- |
| 1280×800 | One row, ≤54px | ≤252px | ≥280px and ≥6 full rows | ≤116px | ≤30px |
| 1024×700 | ≤2 rows | ≤2 toolbar rows, ≤256px | ≥165px and ≥2 wrapped (≥3 single-line) full rows | | |

Keep horizontal overflow at zero (`overflowX = 0`) with all four tracks visible.

### UI review gate

Follow [desktop UI review](../.agents/skills/desktop-ui-review/SKILL.md) and run `node desktop/scripts/ui-review-capture.mjs --view edit` from the repository root. Inspect Standard Liquid Glass and 轻量渲染 (`body.perf-mode`) at 1024×700, 1280×800 and 1440×900. Check control heights, wrapping, full visible rows, horizontal overflow and solid bar backgrounds in lightweight mode.
