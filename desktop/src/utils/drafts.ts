import type { LyricProject } from '../types/project'

export interface Draft {
  savedAt: number
  base: string
  project: LyricProject
}

let connection: Promise<IDBDatabase> | undefined

function database() {
  if (connection) return connection
  const opening = new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('allegro-drafts', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('projects')
    const clear = () => {
      if (connection === opening) connection = undefined
    }
    request.onsuccess = () => {
      const db = request.result
      if (connection !== opening) {
        db.close()
        return
      }
      db.onclose = clear
      db.onversionchange = () => {
        db.close()
        clear()
      }
      resolve(db)
    }
    request.onerror = () => {
      clear()
      reject(request.error)
    }
    request.onblocked = () => {
      clear()
      reject(new Error('暂存数据库升级受阻'))
    }
  })
  connection = opening
  return opening
}

// An empty path holds the last alignment that has never been saved.
export async function draftFor(path: string, value?: Draft | null): Promise<Draft | undefined> {
  const key = path.replaceAll('\\', '/').toLowerCase()
  const db = await database()
  return new Promise((resolve, reject) => {
    const tx = db.transaction('projects', value === undefined ? 'readonly' : 'readwrite')
    const table = tx.objectStore('projects')
    const request = value === undefined ? table.get(key)
      : value === null ? table.delete(key) : table.put(value, key)
    tx.oncomplete = () => resolve(value === undefined ? request.result : undefined)
    tx.onabort = () => reject(tx.error)
  })
}
