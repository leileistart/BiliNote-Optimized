import { describe, expect, it } from 'vitest'
import { GEN_STEPS, genStepIndex, subText } from './taskPhases'
import { cardStatText, shortCoverTitle } from '../components/NoteCover'

describe('1.0.6 五步人话阶段映射', () => {
  it('保持五步文案与确认稿一致', () => {
    expect(GEN_STEPS.map(s => s.label)).toEqual([
      '找字幕或取视频',
      '把声音变成文字',
      '整理成书面原文',
      '提炼总结笔记',
      '存进笔记库',
    ])
  })

  it('按后端真实 status / sub 映射到对应步骤', () => {
    expect(genStepIndex({ status: 'DOWNLOADING', sub: 'SUBTITLE_TRYING' })).toBe(0)
    expect(genStepIndex({ status: 'PENDING', sub: 'URL_VALIDATING' })).toBe(0)
    expect(genStepIndex({ status: 'TRANSCRIBING', sub: 'TRANSCRIBING' })).toBe(1)
    expect(genStepIndex({ status: 'SUMMARIZING', sub: 'VERBATIM_CLEANING' })).toBe(2)
    expect(genStepIndex({ status: 'SUMMARIZING', sub: 'LLM_CALLING' })).toBe(3)
    expect(genStepIndex({ status: 'SAVING', sub: 'WRITING_DB' })).toBe(4)
  })

  it('列表接口只有 stage（英文 sub 键）时也能正确归步与翻译', () => {
    expect(genStepIndex({ status: 'SUMMARIZING', stage: 'VERBATIM_CLEANING' })).toBe(2)
    expect(subText('VERBATIM_CLEANING')).toBe('正在整理书面原文')
    expect(subText('SUBTITLE_GOT')).toContain('字幕')
    expect(subText('SOME_UNKNOWN_CODE')).toBeNull()
    expect(subText('已是中文的子状态')).toBe('已是中文的子状态')
  })
})

describe('卡片元信息与文字书封标题', () => {
  it('优先使用服务端 charCount，不输出误导性的 0 字', () => {
    expect(cardStatText({ duration: 327, charCount: 1294, dateText: '' })).toBe('05:27 → 1,294 字')
    expect(cardStatText({ duration: 327, charCount: 0, dateText: '' })).toBe('05:27')
    expect(cardStatText({ duration: 0, charCount: 0, dateText: '2026-12-29' })).toBe('2026-12-29')
  })

  it('书封标题去掉【】前缀并在 20 字内截断', () => {
    expect(shortCoverTitle('【Rhino课程21讲】Rhino景观建模·专项教学')).toBe('Rhino景观建模·专项教学')
    expect(shortCoverTitle('【Rhino课程21讲】Rhino景观建模·专项教学——波兰水上乐园')).not.toContain('——…')
    expect(shortCoverTitle('一口气讲透黄金的价值逻辑')).toBe('一口气讲透黄金的价值逻辑')
    expect(shortCoverTitle('从装饰到织补：存量时代老城微更新的空间、文化与社群实践方法')).toBeTruthy()
    expect(shortCoverTitle('从装饰到织补：存量时代老城微更新的空间、文化与社群实践方法').length).toBeLessThanOrEqual(20)
  })
})
