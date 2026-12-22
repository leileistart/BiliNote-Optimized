import { describe, expect, it } from 'vitest'
import {
  TRANSCRIPT_BUTTON_NARROW_LABEL,
  VERBATIM_INLINE_MARKDOWN_LIMIT,
  describeVerbatim,
  sanitizeVerbatimForStorage,
  verbatimFailureCopy,
  verbatimLibraryState,
  verbatimRetryFailureCopy,
  verbatimSkippedTitle,
  verbatimTabView,
  verbatimWarnings,
} from './verbatim'
import type { VerbatimNote } from '@/types/workspace'

describe('verbatimTabView', () => {
  it('keeps the tab visible but disabled with a spinner while generating', () => {
    const tab = verbatimTabView({ status: '', generating: true })
    expect(tab.visible).toBe(true)
    expect(tab.disabled).toBe(true)
    expect(tab.spinner).toBe(true)
    expect(tab.hint).toContain('总结完成后')
    expect(tab.label).toContain('生成中')
    // 正文还没生成，思维导图没有意义
    expect(tab.showMindmap).toBe(false)
  })

  it('enables the tab after success and keeps it disabled on failure', () => {
    expect(verbatimTabView({ status: 'ok' })).toMatchObject({ visible: true, disabled: false })
    expect(verbatimTabView({ status: 'partial' })).toMatchObject({ visible: true, disabled: false })
    expect(verbatimTabView({ status: 'failed' })).toMatchObject({ visible: true, disabled: true })
    // skipped 不出现空入口
    expect(verbatimTabView({ status: 'skipped' }).visible).toBe(false)
  })

  it('hides the mindmap only in verbatim view', () => {
    expect(verbatimTabView({ status: 'ok', viewTab: 'summary' }).showMindmap).toBe(true)
    expect(verbatimTabView({ status: 'ok', viewTab: 'verbatim' }).showMindmap).toBe(false)
  })

  it('does not reuse "原文" for the transcript button on narrow screens', () => {
    const tab = verbatimTabView({ status: 'ok' })
    expect(tab.narrowLabel).toBe('原文')
    expect(TRANSCRIPT_BUTTON_NARROW_LABEL).toBe('转写')
    expect(TRANSCRIPT_BUTTON_NARROW_LABEL).not.toBe(tab.narrowLabel)
  })
})

describe('verbatimLibraryState', () => {
  it('covers the four list states without hardcoding SUCCESS', () => {
    expect(verbatimLibraryState('ok').key).toBe('ok')
    expect(verbatimLibraryState('ok').label).toBe('有原文')
    expect(verbatimLibraryState('partial').label).toBe('原文降级')
    expect(verbatimLibraryState('failed').label).toBe('原文失败')
    expect(verbatimLibraryState('skipped').label).toBe('无原文')
    expect(verbatimLibraryState('').label).toBe('无原文')
  })

  it('falls back to has_verbatim for old rows without verbatim_status', () => {
    expect(verbatimLibraryState(undefined, true).key).toBe('ok')
    expect(verbatimLibraryState(undefined, false).key).toBe('none')
  })
})

describe('skipped reasons', () => {
  it('maps every backend reason to a readable sentence', () => {
    expect(verbatimSkippedTitle('disabled')).toContain('关闭')
    expect(verbatimSkippedTitle('images')).toContain('图文')
    expect(verbatimSkippedTitle('source_too_short')).toContain('太短')
    expect(verbatimSkippedTitle('over_limit')).toContain('超过上限')
  })

  it('falls back to the backend message for unknown reasons', () => {
    expect(verbatimSkippedTitle('new_reason', '后端新原因')).toBe('后端新原因')
    expect(verbatimSkippedTitle('', '')).toContain('没有生成书面原文')
  })

  it('describes a skipped note without pretending it failed', () => {
    const view = describeVerbatim({
      status: 'skipped',
      reason: 'source_too_short',
      message: '转写仅 12 字，低于 300 字下限',
    })
    expect(view?.tone).toBe('info')
    expect(view?.title).toContain('太短')
    expect(view?.detail).toContain('12 字')
  })
})

describe('partial / warnings', () => {
  it('summarizes degraded blocks and exposes qa.warnings', () => {
    const verbatim: VerbatimNote = {
      status: 'partial',
      degraded_blocks: [0, 2],
      ratio: 0.86,
      qa: { warnings: ['第 1 块：保留率偏低', '第 1 块：保留率偏低', '第 3 块：时间戳丢失'] },
    }
    const view = describeVerbatim(verbatim)
    expect(view?.tone).toBe('warning')
    expect(view?.title).toContain('降级')
    expect(view?.detail).toContain('2 个段落')
    expect(view?.detail).toContain('86%')
    expect(view?.expanded).toEqual(['第 1 块：保留率偏低', '第 3 块：时间戳丢失'])
  })

  it('keeps a warnings entry for ok notes and nothing when clean', () => {
    expect(verbatimWarnings({ status: 'ok', qa: { warnings: [] } })).toEqual([])
    expect(describeVerbatim({ status: 'ok', markdown: '# 原文', qa: { warnings: [] } })).toBeNull()
    expect(describeVerbatim({ status: 'ok', markdown: '# 原文', qa: { warnings: ['提示'] } })?.expanded).toEqual([
      '提示',
    ])
  })
})

describe('failure copy', () => {
  it('puts a Chinese sentence plus an error code in the toast', () => {
    const copy = verbatimFailureCopy('openai.APIStatusError: 401 Unauthorized')
    expect(copy.code).toBe('VERBATIM_E_AUTH')
    expect(copy.message).toContain('书面原文生成失败')
    expect(copy.message).toContain('VERBATIM_E_AUTH')
    expect(copy.message).not.toContain('401')
    expect(copy.detail).toContain('401 Unauthorized')
  })

  it('classifies timeout / parse / unknown failures', () => {
    expect(verbatimFailureCopy('ReadTimeout: timed out').code).toBe('VERBATIM_E_TIMEOUT')
    expect(verbatimFailureCopy('JSONDecodeError: Expecting value').code).toBe('VERBATIM_E_PARSE')
    expect(verbatimFailureCopy('').code).toBe('VERBATIM_E_UNKNOWN')
  })

  it('describes a failed verbatim with collapsible raw error', () => {
    const view = describeVerbatim({
      status: 'failed',
      error: 'RuntimeError: verbatim backend down',
    })
    expect(view?.tone).toBe('error')
    expect(view?.code).toBe('VERBATIM_E_UNKNOWN')
    expect(view?.title).toContain('VERBATIM_E_UNKNOWN')
    expect(view?.expanded?.[0]).toContain('verbatim backend down')
    expect(view?.detail).toContain('重试原文')
  })

  it('keeps retry request errors readable and coded', () => {
    const copy = verbatimRetryFailureCopy({ code: 409, msg: '任务缺少模型参数快照' })
    expect(copy.code).toBe('VERBATIM_E_409')
    expect(copy.message).toContain('重试书面原文失败')
    expect(copy.message).not.toContain('任务缺少模型参数快照')
  })
})

describe('oversized markdown protection', () => {
  it('drops markdown over 200,000 chars and keeps the file path', () => {
    const markdown = '字'.repeat(VERBATIM_INLINE_MARKDOWN_LIMIT + 1)
    const stored = sanitizeVerbatimForStorage({
      status: 'ok',
      markdown,
      file: 'note_results/t.json.verbatim.md',
    })
    expect(stored?.markdown).toBeNull()
    expect(stored?.markdown_omitted).toBe(true)
    expect(stored?.file).toBe('note_results/t.json.verbatim.md')
  })

  it('keeps markdown at the limit untouched', () => {
    const markdown = '字'.repeat(VERBATIM_INLINE_MARKDOWN_LIMIT)
    const stored = sanitizeVerbatimForStorage({ status: 'ok', markdown })
    expect(stored?.markdown).toHaveLength(VERBATIM_INLINE_MARKDOWN_LIMIT)
    expect(stored?.markdown_omitted).toBeUndefined()
  })

  it('explains an omitted inline body instead of showing an empty tab', () => {
    const view = describeVerbatim({
      status: 'ok',
      markdown: null,
      markdown_omitted: true,
      file: 'note_results/t.json.verbatim.md',
    })
    expect(view?.title).toContain('20 万字符')
    expect(view?.detail).toContain('note_results/t.json.verbatim.md')
  })
})
