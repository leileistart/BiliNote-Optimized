"""任务错误码枚举 + 前端友好提示文案。

设计目标：
- 把"原始异常字符串"翻译成"具体环节 + 用户能看懂的建议"
- 错误码（code）走枚举，错误信息（title/detail/suggestion）走 description()
- 同一份文案可被前端 i18n 复用，无需再写一份

使用方式：
    from app.enmus.error_code import TaskErrorCode
    TaskErrorCode.description(TaskErrorCode.LLM_RATE_LIMITED)
    # => ("LLM 限流", "免费模型请求过快被限速（429）", "等待 1 分钟重试，或更换模型")
"""
import enum
from typing import Tuple


class TaskErrorCode(str, enum.Enum):
    """任务执行错误码。value 是稳定的英文 ID，前端按它做 i18n；description 提供中文文案。"""

    # ---- 平台 / 链接 ----
    PLATFORM_NOT_SUPPORTED = "platform_not_supported"
    URL_INVALID = "url_invalid"

    # ---- 网络层 ----
    NETWORK_TIMEOUT = "network_timeout"
    NETWORK_UNREACHABLE = "network_unreachable"
    VIDEO_NOT_FOUND = "video_not_found"

    # ---- 资源获取 ----
    SUBTITLE_DOWNLOAD_FAILED = "subtitle_download_failed"
    SUBTITLE_UNAVAILABLE = "subtitle_unavailable"
    AUDIO_DOWNLOAD_FAILED = "audio_download_failed"
    VIDEO_DOWNLOAD_FAILED = "video_download_failed"

    # ---- 小红书 ----
    XHS_COOKIE_REQUIRED = "xhs_cookie_required"
    XHS_COOKIE_EXPIRED = "xhs_cookie_expired"
    XHS_RISK_CONTROL = "xhs_risk_control"
    XHS_PARSE_FAILED = "xhs_parse_failed"

    # ---- 小宇宙 ----
    XYZ_PARSE_FAILED = "xyz_parse_failed"
    XYZ_EPISODE_REQUIRED = "xyz_episode_required"

    # ---- 转写引擎 ----
    WHISPER_MODEL_NOT_READY = "whisper_model_not_ready"
    TRANSCRIBE_FAILED = "transcribe_failed"
    # 音频超出当前转写引擎上限（如 Groq 单文件 18MB）
    AUDIO_TOO_LONG_FOR_ENGINE = "audio_too_long_for_engine"

    # ---- LLM ----
    LLM_AUTH_FAILED = "llm_auth_failed"
    LLM_RATE_LIMITED = "llm_rate_limited"
    LLM_MODEL_UNAVAILABLE = "llm_model_unavailable"
    LLM_INVALID_RESPONSE = "llm_invalid_response"
    LLM_QUOTA_EXCEEDED = "llm_quota_exceeded"
    LLM_TIMEOUT = "llm_timeout"
    LLM_TEMPERATURE_UNSUPPORTED = "llm_temperature_unsupported"

    # ---- 系统层 ----
    DISK_IO_ERROR = "disk_io_error"
    DATABASE_ERROR = "database_error"
    # 服务重启导致未完成任务中断（可从任务列表重试）
    TASK_INTERRUPTED = "task_interrupted"

    UNKNOWN = "unknown"

    @classmethod
    def description(cls, code: "TaskErrorCode") -> Tuple[str, str, str]:
        """返回 (标题, 详细原因, 建议操作) 三段文案。

        任何未识别的 code 都回退到 UNKNOWN，前端可以直接展示，不会出现空白。
        """
        desc_map = {
            # 平台 / 链接
            cls.PLATFORM_NOT_SUPPORTED: (
                "不支持的平台",
                "当前视频链接的平台不在支持范围内",
                "确认链接是 B 站 / YouTube / 抖音 / 快手，或选「本地视频」上传",
            ),
            cls.URL_INVALID: (
                "视频链接无效",
                "无法从链接里提取出视频 ID",
                "检查链接是否完整、能正常在浏览器打开",
            ),
            # 网络
            cls.NETWORK_TIMEOUT: (
                "网络超时",
                "请求视频网站或 API 的时间超过了等待上限",
                "检查网络后重试；若用了代理，确认代理能访问目标网站",
            ),
            cls.NETWORK_UNREACHABLE: (
                "连不上目标网站",
                "B 站 / YouTube / 抖音 或 LLM API 网站打不开",
                "检查网络代理 / 防火墙，或换个网络再试",
            ),
            cls.VIDEO_NOT_FOUND: (
                "找不到这个视频",
                "视频可能已被 UP 主删除、设为私密，或者链接里的 ID 写错了",
                "去原网站确认链接还能打开，或换一个视频",
            ),
            # 字幕 / 下载
            cls.SUBTITLE_DOWNLOAD_FAILED: (
                "字幕下载失败",
                "从视频平台抓 CC 字幕时出错（可能需要登录 Cookie）",
                "已自动切换 Whisper 语音转录，无需操作",
            ),
            cls.SUBTITLE_UNAVAILABLE: (
                "该视频没有字幕",
                "B 站 / YouTube 都没提供字幕文件",
                "已自动切换 Whisper 语音转录，可能需要 5-10 分钟",
            ),
            cls.AUDIO_DOWNLOAD_FAILED: (
                "音频下载失败",
                "从视频平台下载音频时出错（视频可能已删除、地区限制或网络不稳）",
                "重试，或换条链接",
            ),
            cls.VIDEO_DOWNLOAD_FAILED: (
                "视频下载失败",
                "需要截图或视频理解时下载视频失败",
                "取消勾选「插入截图」选项后重试，或换条链接",
            ),
            # 小红书
            cls.XHS_COOKIE_REQUIRED: (
                "小红书需要登录凭证",
                "小红书视频必须带登录 Cookie 才能取流，当前还没有配置",
                "去「设置 → 下载器 Cookie」粘贴小红书 Cookie 后重试",
            ),
            cls.XHS_COOKIE_EXPIRED: (
                "小红书 Cookie 已失效",
                "请求被重定向到登录页，或笔记数据为空",
                "重新登录小红书复制最新 Cookie，更新后重试",
            ),
            cls.XHS_RISK_CONTROL: (
                "小红书风控拦截",
                "请求被判定为异常流量（error_code=300031），常见于频率过高或 IP 被限制",
                "等几分钟再试；仍失败请更换网络环境或重新获取 Cookie",
            ),
            cls.XHS_PARSE_FAILED: (
                "小红书笔记解析失败",
                "链接指向的不是可解析的笔记，或笔记已被删除 / 页面结构变化",
                "确认链接能在浏览器正常打开；图文笔记请把「内容形态」切换为图文后重试",
            ),
            # 小宇宙
            cls.XYZ_PARSE_FAILED: (
                "小宇宙单集解析失败",
                "单集页面结构变化、链接失效，或该单集已被下架",
                "确认链接能在浏览器打开；换一期节目或稍后重试",
            ),
            cls.XYZ_EPISODE_REQUIRED: (
                "请提供单集链接",
                "小宇宙整档播客（/podcast/）不支持整档转写",
                "打开想总结的那一期节目，复制该单集（/episode/）链接后重试",
            ),
            # 转写
            cls.WHISPER_MODEL_NOT_READY: (
                "转写模型还没准备好",
                "Whisper 模型正在下载、损坏或被删除",
                "去「设置 → 音频转写配置」等模型下载完成，再重新发起",
            ),
            cls.TRANSCRIBE_FAILED: (
                "音频转写失败",
                "Whisper 处理音频时出错（音频损坏、磁盘满、显存不足都可能）",
                "重试，或换个小的模型（如 tiny / small）",
            ),
            cls.AUDIO_TOO_LONG_FOR_ENGINE: (
                "音频超出转写引擎上限",
                "该音频超过了当前在线转写引擎允许的单个文件大小 / 时长",
                "改用本地 Whisper（或必剪）转写引擎后重试，或换更短的一期节目",
            ),
            # LLM
            cls.LLM_AUTH_FAILED: (
                "LLM API Key 无效",
                "供应商拒绝了 API Key（401 / 403）",
                "去「设置 → 模型供应商」检查 Key 是否填写正确",
            ),
            cls.LLM_RATE_LIMITED: (
                "LLM 限流",
                "免费模型请求太快被限速（HTTP 429）",
                "等 1 分钟重试，或换一个模型",
            ),
            cls.LLM_MODEL_UNAVAILABLE: (
                "LLM 模型不可用",
                "该模型可能已下架（404）或临时维护中",
                "去供应商官网换一个还在的模型，或换供应商",
            ),
            cls.LLM_INVALID_RESPONSE: (
                "LLM 返回格式异常",
                "API 返回了无法解析的内容（常见于 OpenRouter 免费模型被截断）",
                "重试，或换更稳的模型",
            ),
            cls.LLM_QUOTA_EXCEEDED: (
                "LLM 额度用尽",
                "账户余额或免费额度已用完",
                "去供应商充值，或换免费模型",
            ),
            cls.LLM_TIMEOUT: (
                "LLM 响应超时",
                "模型生成内容时间超过了等待上限（视频过长 / 网络慢）",
                "重试，或换更短的输入",
            ),
            cls.LLM_TEMPERATURE_UNSUPPORTED: (
                "模型不支持自定义 temperature",
                "新模型（o1 / o3 / gpt-5）只允许 temperature=1，传 0.7 会报错",
                "切到支持自定义 temperature 的模型，或去「设置」里把 temperature 留空",
            ),
            # 系统
            cls.DISK_IO_ERROR: (
                "磁盘读写失败",
                "保存笔记或缓存文件时出错（磁盘满、权限不足）",
                "清理磁盘后重试；或在「设置」里把缓存目录改到别处",
            ),
            cls.DATABASE_ERROR: (
                "数据库出错",
                "写入任务记录失败（数据库锁 / 文件损坏）",
                "重启后端服务后再试",
            ),
            cls.TASK_INTERRUPTED: (
                "任务被中断",
                "服务重启时该任务还没执行完，已停止",
                "在任务列表里点「重试」重新生成",
            ),
            # 兜底
            cls.UNKNOWN: (
                "出了点意外",
                "这一步失败了，但没识别出具体原因",
                "点「重试」再来一次；还是不行的话，把下面这行报错发给我",
            ),
        }
        return desc_map.get(code, desc_map[cls.UNKNOWN])