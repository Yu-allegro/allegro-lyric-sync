import { afterEach, expect, it, vi } from 'vitest'
import { attachDialogLightDismiss } from './dialogFallback'

afterEach(() => vi.unstubAllGlobals())

function setup(closedby = 'any') {
  vi.stubGlobal('HTMLDialogElement', class {})
  const dialog = Object.assign(new EventTarget(), {
    open: true,
    close: vi.fn(),
    getAttribute: (name: string) => name === 'closedby' ? closedby : null,
    getBoundingClientRect: () => ({ left: 10, top: 10, right: 20, bottom: 20 }),
  })
  const dispose = attachDialogLightDismiss(dialog as unknown as HTMLDialogElement)
  function gesture(start = 0) {
    dialog.dispatchEvent(Object.assign(new Event('pointerdown'), { clientX: start, clientY: 15 }))
    dialog.dispatchEvent(Object.assign(new Event('pointerup'), { clientX: 0, clientY: 15 }))
  }
  return { close: dialog.close, gesture, dispose }
}

it('respects closedby=none', () => {
  const { gesture, close } = setup('none')
  gesture()
  expect(close).not.toHaveBeenCalled()
})

it('dismisses outside clicks only until disposed', () => {
  const { gesture, close, dispose } = setup()
  gesture()
  expect(close).toHaveBeenCalledOnce()
  dispose()
  gesture()
  expect(close).toHaveBeenCalledOnce()
})

it('ignores drags from inside to outside', () => {
  const { gesture, close } = setup()
  gesture(15)
  expect(close).not.toHaveBeenCalled()
})
