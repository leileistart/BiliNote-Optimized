import enum


class TaskStatus(str, enum.Enum):
    PENDING = "PENDING"
    PARSING = "PARSING"
    DOWNLOADING = "DOWNLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    SUMMARIZING = "SUMMARIZING"
    FORMATTING = "FORMATTING"
    SAVING = "SAVING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    # 服务重启时把残留的进行中任务标成可恢复的中断态（可通过 /api/tasks/{id}/retry 重试）
    INTERRUPTED = "INTERRUPTED"
    # 排队中被用户取消，尚未开始执行
    CANCELLED = "CANCELLED"

    @classmethod
    def description(cls, status):
        desc_map = {
            cls.PENDING: "排队中",
            cls.PARSING: "解析链接",
            cls.DOWNLOADING: "下载中",
            cls.TRANSCRIBING: "转录中",
            cls.SUMMARIZING: "总结中",
            cls.FORMATTING: "格式化中",
            cls.SAVING: "保存中",
            cls.SUCCESS: "完成",
            cls.FAILED: "失败",
            cls.INTERRUPTED: "已中断（可重试）",
            cls.CANCELLED: "已取消",
        }
        return desc_map.get(status, "未知状态")


# 已开始执行（离开队列）的阶段
ACTIVE_STATUSES = frozenset({
    TaskStatus.PARSING.value,
    TaskStatus.DOWNLOADING.value,
    TaskStatus.TRANSCRIBING.value,
    TaskStatus.SUMMARIZING.value,
    TaskStatus.FORMATTING.value,
    TaskStatus.SAVING.value,
})

# 不再占用队列的终态
FINISHED_STATUSES = frozenset({
    TaskStatus.SUCCESS.value,
    TaskStatus.FAILED.value,
    TaskStatus.INTERRUPTED.value,
    TaskStatus.CANCELLED.value,
})
