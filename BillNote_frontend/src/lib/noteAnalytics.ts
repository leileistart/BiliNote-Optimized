/**
 * 类型 / 深度选择埋点：只做前端本地事件，不接后端。
 *
 * 监听方式（便于本地调试或后续接统计 SDK）：
 *   window.addEventListener('bilinote:note-style-selected', e => console.log(e.detail))
 */
import type { NoteDepth, NoteStyleType } from '@/constant/note'

export interface NoteStyleSelectionEvent {
  note_style_type: NoteStyleType
  note_depth: NoteDepth
  source: 'type' | 'depth' | 'recommend' | 'history'
  at: string
}

const EVENTS_KEY = 'bilinote:note-style-events'
const MAX_LOCAL_EVENTS = 50

export const trackNoteStyleSelection = (
  payload: Omit<NoteStyleSelectionEvent, 'at'>,
): void => {
  if (typeof window === 'undefined') return
  const detail: NoteStyleSelectionEvent = { ...payload, at: new Date().toISOString() }

  try {
    window.dispatchEvent(new CustomEvent('bilinote:note-style-selected', { detail }))
  } catch {
    /* 自定义事件不可用时忽略 */
  }

  try {
    const raw = window.localStorage.getItem(EVENTS_KEY)
    const list = raw ? (JSON.parse(raw) as NoteStyleSelectionEvent[]) : []
    const next = Array.isArray(list) ? [...list, detail].slice(-MAX_LOCAL_EVENTS) : [detail]
    window.localStorage.setItem(EVENTS_KEY, JSON.stringify(next))
  } catch {
    /* localStorage 被禁用时忽略 */
  }
}
