import { useCallback, useEffect, useRef, useState } from 'react'
import { FileVideo, Loader2, RefreshCw, RotateCcw, Upload, X } from 'lucide-react'
import { Button } from '@/components/ui/button.tsx'
import { isUploadCanceled, uploadFile } from '@/services/upload.ts'
import { cn } from '@/lib/utils'
import toast from 'react-hot-toast'

interface UploadFieldProps {
  /** 已上传成功后的后端地址（/uploads/xxx），空串表示未上传 */
  value: string
  disabled?: boolean
  onChange: (url: string) => void
  onClear: () => void
  /** 上传进行中回调，用于禁用底部的生成按钮 */
  onBusyChange?: (busy: boolean) => void
}

type UploadStatus = 'idle' | 'uploading' | 'error' | 'done'

const formatSize = (bytes: number) => {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

/**
 * 本地上传区：文件名、大小、进度、取消、失败重试、成功后文件 chip。
 * 成功后不再把 /uploads/xxx 暴露在输入框里，改为展示文件 chip。
 */
const UploadField = ({ value, disabled, onChange, onClear, onBusyChange }: UploadFieldProps) => {
  const [status, setStatus] = useState<UploadStatus>(value ? 'done' : 'idle')
  const [progress, setProgress] = useState(0)
  const [errorMsg, setErrorMsg] = useState('')
  const [dragging, setDragging] = useState(false)
  const [meta, setMeta] = useState<{ name: string; size: number } | null>(null)
  const lastFileRef = useRef<File | null>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const startUpload = useCallback(async (file: File) => {
    lastFileRef.current = file
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller

    setMeta({ name: file.name, size: file.size })
    setStatus('uploading')
    setProgress(0)
    setErrorMsg('')
    onBusyChange?.(true)

    const formData = new FormData()
    formData.append('file', file)

    try {
      const data = await uploadFile(formData, {
        signal: controller.signal,
        onProgress: setProgress,
      })
      setStatus('done')
      onChange(data.url)
    }
    catch (err: any) {
      if (isUploadCanceled(err)) {
        setStatus('idle')
        setMeta(null)
        setProgress(0)
        toast('已取消上传')
      }
      else {
        setStatus('error')
        setErrorMsg(err?.message && !err.message.startsWith('上传失败') ? err.message : '上传失败，请重试')
      }
    }
    finally {
      if (controllerRef.current === controller) controllerRef.current = null
      onBusyChange?.(false)
    }
  }, [onChange, onBusyChange])

  // 外部重置（新建笔记 / 清空表单）时同步内部状态；
  // 反过来，回填历史任务时 value 已有地址但本地没有文件信息，也要回到 chip 态
  useEffect(() => {
    if (!value && status === 'done') {
      setStatus('idle')
      setMeta(null)
      setProgress(0)
    }
    else if (value && status === 'idle') {
      setStatus('done')
    }
  }, [value, status])

  // 卸载时中断未完成的上传，避免请求悬挂
  useEffect(() => () => controllerRef.current?.abort(), [])

  const openPicker = () => {
    if (disabled || status === 'uploading') return
    inputRef.current?.click()
  }

  const handlePick = (file?: File | null) => {
    if (!file) return
    void startUpload(file)
  }

  const handleCancel = () => controllerRef.current?.abort()

  const handleRemove = () => {
    controllerRef.current?.abort()
    setStatus('idle')
    setMeta(null)
    setProgress(0)
    setErrorMsg('')
    onClear()
    lastFileRef.current = null
  }

  return (
    <div className="space-y-2">
      <input
        ref={inputRef}
        type="file"
        accept="video/*"
        className="hidden"
        aria-label="选择本地视频文件"
        onChange={e => {
          handlePick(e.target.files?.[0])
          e.target.value = ''
        }}
      />

      {/* 成功态：文件 chip */}
      {status === 'done' && (
        <div className="bg-muted/50 flex items-center gap-2 rounded-lg border border-input px-3 py-2">
          <FileVideo className="text-primary h-4 w-4 shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm" title={meta?.name}>
              {meta?.name || '已上传的视频'}
            </p>
            <p className="text-muted-foreground text-xs">
              已上传{meta ? ` · ${formatSize(meta.size)}` : ''}
            </p>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="shrink-0"
            disabled={disabled}
            onClick={openPicker}
            aria-label="更换本地视频文件"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            更换
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="text-muted-foreground hover:text-destructive shrink-0"
            disabled={disabled}
            onClick={handleRemove}
            aria-label="移除已上传的视频"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>
      )}

      {/* 上传中：文件名 + 大小 + 进度 + 取消 */}
      {status === 'uploading' && (
        <div className="bg-muted/50 space-y-2 rounded-lg border border-input px-3 py-2">
          <div className="flex items-center gap-2">
            <Loader2 className="text-primary h-4 w-4 shrink-0 animate-spin" />
            <p className="min-w-0 flex-1 truncate text-sm" title={meta?.name}>
              {meta?.name || '正在上传…'}
            </p>
            <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
              {progress}%{meta ? ` · ${formatSize(meta.size)}` : ''}
            </span>
          </div>
          <div
            className="bg-muted h-1.5 w-full overflow-hidden rounded-full"
            role="progressbar"
            aria-label="上传进度"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className="bg-primary h-full rounded-full transition-all duration-300"
              style={{ width: `${Math.max(progress, 2)}%` }}
            />
          </div>
          <div className="flex justify-end">
            <Button type="button" variant="outline" size="sm" onClick={handleCancel} aria-label="取消上传">
              <X className="h-3.5 w-3.5" />
              取消
            </Button>
          </div>
        </div>
      )}

      {/* 失败：原因 + 重试 */}
      {status === 'error' && (
        <div className="border-destructive/40 bg-destructive/5 space-y-2 rounded-lg border px-3 py-2">
          <div className="flex items-start gap-2">
            <X className="text-destructive mt-0.5 h-4 w-4 shrink-0" />
            <div className="min-w-0 flex-1">
              <p className="text-destructive text-sm">{errorMsg}</p>
              {meta && (
                <p className="text-muted-foreground mt-0.5 truncate text-xs">
                  {meta.name} · {formatSize(meta.size)}
                </p>
              )}
            </div>
          </div>
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!lastFileRef.current}
              onClick={() => lastFileRef.current && startUpload(lastFileRef.current)}
              aria-label="重试上传"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              重试
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={openPicker} aria-label="重新选择文件">
              重新选择
            </Button>
          </div>
        </div>
      )}

      {/* 空闲：拖拽 / 点击选择 */}
      {status === 'idle' && (
        <div
          role="button"
          tabIndex={disabled ? -1 : 0}
          aria-label="上传本地视频：点击选择文件，或把文件拖到这里"
          aria-disabled={disabled || undefined}
          onClick={openPicker}
          onKeyDown={e => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault()
              openPicker()
            }
          }}
          onDragOver={e => {
            e.preventDefault()
            e.stopPropagation()
            if (!disabled) setDragging(true)
          }}
          onDragLeave={e => {
            e.preventDefault()
            e.stopPropagation()
            setDragging(false)
          }}
          onDrop={e => {
            e.preventDefault()
            e.stopPropagation()
            setDragging(false)
            if (disabled) return
            handlePick(e.dataTransfer.files?.[0])
          }}
          className={cn(
            'focus-visible:ring-ring/50 flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-3 py-6 text-center transition-colors focus-visible:ring-[3px] focus-visible:outline-none',
            dragging
              ? 'border-primary bg-primary/5'
              : 'border-muted-foreground/40 hover:border-primary hover:bg-accent/60',
            disabled && 'cursor-not-allowed opacity-60',
          )}
        >
          <Upload className={cn('h-5 w-5', dragging ? 'text-primary' : 'text-muted-foreground')} />
          <p className="text-muted-foreground text-sm">
            {dragging ? '松开即可上传' : '拖拽视频到此处，或点击选择文件'}
          </p>
          <p className="text-muted-foreground/80 text-xs">支持 MP4 / MKV / MOV 等常见格式，大文件请耐心等待</p>
        </div>
      )}
    </div>
  )
}

export default UploadField
