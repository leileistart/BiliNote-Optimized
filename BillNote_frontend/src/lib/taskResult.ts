/**
 * 任务产物的位置信息。
 *
 * 后端没有「打开目录」接口，前端也不硬造：这里只根据后端既有约定
 * （结果写在 note_results/{task_id}.json）和任务里已有的文件路径，
 * 给出可展示 / 可复制的真实路径。任务坞与完成条共用。
 */
export interface ResultPathItem {
  key: string
  label: string
  path: string
}

export const getResultPaths = (
  taskId: string,
  options?: { hasTranscript?: boolean; audioPath?: string | null }
): ResultPathItem[] => {
  const paths: ResultPathItem[] = [
    { key: 'note', label: '笔记结果文件', path: `note_results/${taskId}.json` },
  ]
  if (options?.hasTranscript) {
    paths.push({
      key: 'transcript',
      label: '转写缓存',
      path: `note_results/${taskId}_transcript.json`,
    })
  }
  if (options?.audioPath) {
    paths.push({ key: 'audio', label: '音频文件', path: options.audioPath })
  }
  return paths
}
