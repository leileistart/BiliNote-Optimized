import { describe, expect, it } from 'vitest'
import {
  POSTER_MAX_POINTS,
  cleanPosterHeading,
  cleanSourceUrl,
  extractPosterContent,
  extractVideoId,
} from './posterContent'

const SAMPLE = `# Mattpocock/Skills 全流程实战，详讲每个技能细节

来源链接：https://www.bilibili.com/video/BV1kTnr63EKa

## 一、工作流概览与安装

Mattpocock/Skills 是一套 AI 编程工作流，也是作者工作中最常用的工作流。作者的官网对每个技能都有介绍。

**安装步骤：**
1. 复制安装命令。

## 二、setup：初始化环境

**用途**：初始化环境，确定工作流文件放哪，并告诉 AI 每次对话要加载什么。

- 无论新项目还是老项目，都可以用这个命令初始化。

## 三、grilling：需求对齐

**定义**：需求对齐指让 AI 理解你理解的东西，双方没有任何疑问。

## 四、to spec：生成规格文档

内容结构：要做什么、场景、用户故事、验证条件。
`

describe('cleanPosterHeading', () => {
  it('去掉中文序号与英文前置术语，改成中文主标题括号标注英文', () => {
    expect(cleanPosterHeading('一、工作流概览与安装')).toBe('工作流概览与安装')
    expect(cleanPosterHeading('二、setup：初始化环境')).toBe('初始化环境（setup）')
    expect(cleanPosterHeading('三、ask matt：不知道用哪个技能时')).toBe('不知道用哪个技能时（ask matt）')
    expect(cleanPosterHeading('四、grilling：需求对齐')).toBe('需求对齐（grilling）')
  })

  it('纯中文标题 / 无序号标题原样（去 markdown）', () => {
    expect(cleanPosterHeading('**核心结论**')).toBe('核心结论')
    // 数字序号 + 中文步骤号都剥掉，只留动作名
    expect(cleanPosterHeading('02. 第二步：拆任务')).toBe('拆任务')
  })
})

describe('extractPosterContent', () => {
  const poster = extractPosterContent(SAMPLE, {
    title: 'Mattpocock/Skills 全流程实战，详讲每个技能细节',
    platform: 'bilibili',
    videoUrl: 'https://www.bilibili.com/video/BV1kTnr63EKa/?spm_id_from=333.1387.favlist.content.click&vd_source=8f834',
    createdAt: '2026-12-30T14:38:27',
  })

  it('产出四段式素材：价值主张 / 要点 / 模板 / 干净来源', () => {
    expect(poster.summary).toContain('Mattpocock/Skills 是一套 AI 编程工作流')
    expect(poster.points).toHaveLength(4)
    expect(poster.totalSections).toBe(4)
    // 标题全部去掉序号、英文转括号
    expect(poster.points.map(p => p.heading)).toEqual([
      '工作流概览与安装',
      '初始化环境（setup）',
      '需求对齐（grilling）',
      '生成规格文档（to spec）',
    ])
    // 要点取 **用途** / **定义** 或首段首句
    expect(poster.points[1].text).toContain('初始化环境，确定工作流文件放哪')
    expect(poster.points[2].text).toContain('需求对齐指让 AI 理解你理解的东西')
    // 四条带序号 → 流程模板
    expect(poster.template).toBe('flow')
    // 来源清洗：去追踪参数、保留 BV 号与日期
    expect(poster.cleanUrl).toBe('https://www.bilibili.com/video/BV1kTnr63EKa/')
    expect(poster.videoId).toBe('BV1kTnr63EKa')
    expect(poster.dateLabel).toBe('2026-12-30')
  })

  it('超过上限时截取前 8 节并如实报告总节数（不再静默丢弃）', () => {
    const many = Array.from({ length: 11 }, (_, i) => `## 第${i + 1}节 小节标题${i + 1}\n\n正文第${i + 1}段。`).join('\n\n')
    const out = extractPosterContent(many, { title: 'T' })
    expect(out.points).toHaveLength(POSTER_MAX_POINTS)
    expect(out.totalSections).toBe(11)
  })

  it('无序号标题的短笔记按要点模板而不是流程模板', () => {
    const points = `# 观点\n\n## 先说结论\n\n真正的瓶颈不是模型。\n\n## 为什么\n\n算力之外还有上下文成本。\n\n## 怎么办\n\n先做小闭环。`
    const out = extractPosterContent(points, { title: '观点' })
    expect(out.template).toBe('keypoints')
    expect(out.summary).toBe('真正的瓶颈不是模型')
  })

  it('没有二级标题的文章：要点为空、不报错', () => {
    const out = extractPosterContent('# 只有标题\n\n一段正文。', { title: '只有标题' })
    expect(out.points).toEqual([])
    expect(out.summary).toContain('一段正文')
  })
})

describe('cleanSourceUrl / extractVideoId', () => {
  it('清掉 spm / vd_source 等追踪参数', () => {
    expect(
      cleanSourceUrl('https://www.bilibili.com/video/BV1kTnr63EKa/?spm_id_from=0.0.favlist.content.click&vd_source=8f834bda'),
    ).toBe('https://www.bilibili.com/video/BV1kTnr63EKa/')
    // 非 URL 文本不崩
    expect(cleanSourceUrl('不是链接?x=1')).toBe('不是链接')
    expect(cleanSourceUrl(undefined)).toBe('')
  })

  it('识别 BV / av 号', () => {
    expect(extractVideoId('https://www.bilibili.com/video/BV1kTnr63EKa/?x=1')).toBe('BV1kTnr63EKa')
    expect(extractVideoId('https://www.bilibili.com/video/av170001')).toBe('av170001')
    expect(extractVideoId('')).toBe('')
  })
})
