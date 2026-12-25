/**
 * Light-dismiss fallback for `<dialog closedby="any">` in WebViews that do not
 * yet expose `HTMLDialogElement.prototype.closedBy`.
 */
export function attachDialogLightDismiss(dialog: HTMLDialogElement): () => void {
  if ('closedBy' in HTMLDialogElement.prototype) {
    return () => {}
  }

  const isOutside = (e: PointerEvent) => {
    const rect = dialog.getBoundingClientRect()
    return (
      e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom
    )
  }

  let pressedOutside = false
  const onDown = (e: PointerEvent) => {
    pressedOutside = dialog.open && isOutside(e)
  }
  const onUp = (e: PointerEvent) => {
    if (pressedOutside && dialog.open && dialog.getAttribute('closedby') !== 'none' && isOutside(e)) {
      dialog.close('')
    }
    pressedOutside = false
  }

  dialog.addEventListener('pointerdown', onDown)
  dialog.addEventListener('pointerup', onUp)
  return () => {
    dialog.removeEventListener('pointerdown', onDown)
    dialog.removeEventListener('pointerup', onUp)
  }
}
