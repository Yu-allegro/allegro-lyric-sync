export const downloadableModels = [
  { id: 'omni', name: 'omniASR-CTC-300M', license: 'Apache-2.0', detail: 'Meta · 所有模式的歌词对齐' },
  { id: 'owsm', name: 'OWSM CTC v4 1B', license: 'CC BY 4.0', detail: 'ESPnet · 完整模式的锚点定位，下载后自动转为约 1.9 GiB 轻量权重，分享时请注明来源' },
  { id: 'separator', name: 'BS-PolarFormer', license: 'MIT', detail: '人声分离 · 含 MSST 源码，权重来自 hunterhogan 仓库' },
  { id: 'pitch', name: 'RMVPE', license: 'MIT', detail: '可选音高分析 · 按 lj1995 权重仓库标注' },
  { id: 'qwen', name: 'Qwen3-ForcedAligner-0.6B', license: 'Apache-2.0', detail: 'Qwen · 可选的低置信行校准' },
  { id: 'mms', name: 'MMS Karaoke', license: 'CC BY-NC-SA 4.0', detail: 'NextFire · 日语歌唱校准，仅限非商业使用，分享改编需相同方式共享' },
] as const

export const modelCredits = [
  ...downloadableModels,
  { id: 'fcpe', name: 'FCPE', license: 'MIT', detail: '备用音高分析 · 按 torchfcpe 项目标注' },
] as const
