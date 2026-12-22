"""任务失败四段式文案：错误码 + 阶段 → 标题 / 原因 / 建议。

失败卡需要的三段可读文案集中在这里推导，保证：
- 任务列表 / 详情 / task_status 三个接口说的是同一套中文；
- 已知错误码走 TaskErrorCode.description（含设备类 9 个错误码）；
- 错误码缺失或未知时，按任务卡住的阶段给兜底文案，永远不会返回空字符串。
"""

from typing import Dict, Optional

from app.enmus.error_code import TaskErrorCode

# 任务阶段（前端 stageOfPhase 使用同一组大写值）
PHASE_DOWNLOAD = "DOWNLOADING"
PHASE_TRANSCRIBE = "TRANSCRIBING"
PHASE_SUMMARIZE = "SUMMARIZING"
PHASE_SAVE = "SAVING"

# 生成流程里的 sub 标记 / 任务状态 → 统一阶段
_STAGE_TO_PHASE: Dict[str, str] = {
    # 下载 / 解析
    "URL_VALIDATING": PHASE_DOWNLOAD,
    "PLATFORM_PARSED": PHASE_DOWNLOAD,
    "IMAGES_READY": PHASE_DOWNLOAD,
    "SUBTITLE_TRYING": PHASE_DOWNLOAD,
    "SUBTITLE_GOT": PHASE_DOWNLOAD,
    "SUBTITLE_MISSING": PHASE_DOWNLOAD,
    "AUDIO_FETCHING": PHASE_DOWNLOAD,
    "AUDIO_DONE": PHASE_DOWNLOAD,
    "VIDEO_FETCHING": PHASE_DOWNLOAD,
    "VIDEO_DONE": PHASE_DOWNLOAD,
    "PARSING": PHASE_DOWNLOAD,
    "DOWNLOADING": PHASE_DOWNLOAD,
    # 转写
    "MODEL_LOADING": PHASE_TRANSCRIBE,
    "TRANSCRIBING": PHASE_TRANSCRIBE,
    "TRANSCRIBE_DONE": PHASE_TRANSCRIBE,
    "TRANSCRIPT_DONE": PHASE_TRANSCRIBE,
    # 总结
    "LLM_CALLING": PHASE_SUMMARIZE,
    "SUMMARIZE_DONE": PHASE_SUMMARIZE,
    "CHAPTER_PLANNING": PHASE_SUMMARIZE,
    "FORMATTING": PHASE_SUMMARIZE,
    "SUMMARIZING": PHASE_SUMMARIZE,
    # 落盘
    "WRITING_FILES": PHASE_SAVE,
    "WRITING_DB": PHASE_SAVE,
    "SAVING_DONE": PHASE_SAVE,
    "SAVING": PHASE_SAVE,
}

# 错误码兜底阶段：老任务 / 失败时 stage 为空，也能说清卡在哪一步
_CODE_TO_PHASE: Dict[str, str] = {
    "platform_not_supported": PHASE_DOWNLOAD,
    "url_invalid": PHASE_DOWNLOAD,
    "network_timeout": PHASE_DOWNLOAD,
    "network_unreachable": PHASE_DOWNLOAD,
    "video_not_found": PHASE_DOWNLOAD,
    "subtitle_download_failed": PHASE_DOWNLOAD,
    "subtitle_unavailable": PHASE_DOWNLOAD,
    "audio_download_failed": PHASE_DOWNLOAD,
    "video_download_failed": PHASE_DOWNLOAD,
    "xhs_cookie_required": PHASE_DOWNLOAD,
    "xhs_cookie_expired": PHASE_DOWNLOAD,
    "xhs_risk_control": PHASE_DOWNLOAD,
    "xhs_parse_failed": PHASE_DOWNLOAD,
    "xyz_parse_failed": PHASE_DOWNLOAD,
    "xyz_episode_required": PHASE_DOWNLOAD,
    "whisper_model_not_ready": PHASE_TRANSCRIBE,
    "transcribe_failed": PHASE_TRANSCRIBE,
    "audio_too_long_for_engine": PHASE_TRANSCRIBE,
    "llm_auth_failed": PHASE_SUMMARIZE,
    "llm_rate_limited": PHASE_SUMMARIZE,
    "llm_model_unavailable": PHASE_SUMMARIZE,
    "llm_invalid_response": PHASE_SUMMARIZE,
    "llm_quota_exceeded": PHASE_SUMMARIZE,
    "llm_timeout": PHASE_SUMMARIZE,
    "llm_temperature_unsupported": PHASE_SUMMARIZE,
    "summarize_incomplete": PHASE_SUMMARIZE,
    "disk_io_error": PHASE_SAVE,
    "database_error": PHASE_SAVE,
    "task_interrupted": PHASE_SAVE,
    "gpu_driver_missing": PHASE_TRANSCRIBE,
    "gpu_driver_too_old": PHASE_TRANSCRIBE,
    "gpu_cuda_runtime_missing": PHASE_TRANSCRIBE,
    "gpu_cudnn_missing": PHASE_TRANSCRIBE,
    "gpu_cublas_missing": PHASE_TRANSCRIBE,
    "gpu_vram_insufficient": PHASE_TRANSCRIBE,
    "gpu_probe_failed": PHASE_TRANSCRIBE,
    "gpu_runtime_crashed": PHASE_TRANSCRIBE,
    "gpu_safe_mode": PHASE_TRANSCRIBE,
}

# 没有错误码、只知道阶段时的兜底文案：说清「哪一步 + 怎么处理」
_STAGE_FALLBACK: Dict[str, tuple] = {
    PHASE_DOWNLOAD: (
        "下载环节失败",
        "还没拿到这个视频的音频或字幕，下载 / 解析这一步没有成功",
        "确认链接能在浏览器正常打开后重试；小红书 / 小宇宙请先补齐 Cookie 或改用单集链接",
    ),
    PHASE_TRANSCRIBE: (
        "转写环节失败",
        "音频已经拿到，但转成文字时出错（模型未就绪、显存不足或引擎不可用）",
        "去「设置 → 音频转写配置」检查转写引擎与设备，或改用 CPU / 更小的模型后重试",
    ),
    PHASE_SUMMARIZE: (
        "总结环节失败",
        "文字已经转好，模型生成笔记时出错（Key 无效、限流或返回内容异常）",
        "去「设置 → 模型供应商」确认 API Key 与模型可用，等待一分钟后点重试",
    ),
    PHASE_SAVE: (
        "保存笔记失败",
        "内容已经生成，但写入结果文件或数据库时出错",
        "检查磁盘空间与 note_results 目录权限，或在设置里把缓存目录改到有空间的位置后重试",
    ),
}

_RAW_MESSAGE_LIMIT = 160


def resolve_task_phase(stage: Optional[str]) -> Optional[str]:
    """把数据库里的 stage / sub 标记归一成失败卡认识的阶段名（DOWNLOADING 等）。"""
    key = str(stage or "").strip().upper()
    if not key:
        return None
    return _STAGE_TO_PHASE.get(key, key)


def resolve_error_phase(code: Optional[str], stage: Optional[str]) -> Optional[str]:
    """错误码优先决定阶段；码未知时再看任务自身记录的 stage。"""
    phase = resolve_task_phase(stage)
    if phase in _STAGE_FALLBACK:
        return phase
    return _CODE_TO_PHASE.get(str(code or "").strip().lower()) or phase


def describe_task_error(
    code: Optional[str],
    stage: Optional[str] = None,
    message: Optional[str] = None,
) -> Dict[str, str]:
    """返回 {error_title, error_detail, error_suggestion}，任何情况下都不为空。"""
    raw_code = str(code or "").strip().lower()
    try:
        known = TaskErrorCode(raw_code) if raw_code else None
    except ValueError:
        known = None

    if known is not None:
        title, detail, suggestion = TaskErrorCode.description(known)
        impact = TaskErrorCode.impact_of(known)
        if impact:
            detail = f"{detail}；{impact}"
        return {
            "error_title": title,
            "error_detail": detail,
            "error_suggestion": suggestion,
        }

    # 未知 / 缺失错误码：按阶段兜底，最后再退回通用文案
    phase = resolve_error_phase(raw_code, stage)
    title, detail, suggestion = _STAGE_FALLBACK.get(
        phase, TaskErrorCode.description(TaskErrorCode.UNKNOWN)
    )
    raw_message = str(message or "").strip()
    if raw_message:
        if len(raw_message) > _RAW_MESSAGE_LIMIT:
            raw_message = raw_message[: _RAW_MESSAGE_LIMIT - 1].rstrip() + "…"
        detail = f"{detail}。原始报错：{raw_message}"
    return {
        "error_title": title,
        "error_detail": detail,
        "error_suggestion": suggestion,
    }
