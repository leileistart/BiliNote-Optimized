import faulthandler
import os
import sys

# 原生崩溃取证：Windows 上后端偶发 Segmentation fault（历史记录多次，
# 2026-12-31 实测稳定复现于任务 SUCCESS 后），进程直接死、无 Python 堆栈。
# faulthandler 会在崩溃瞬间把所有线程的 Python 栈写进 fault_dump.log，
# 用于定位是哪条链路带崩了原生层（纯取证，不影响正常运行）。
try:
    _fault_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    os.makedirs(_fault_dir, exist_ok=True)
    _fault_file = open(os.path.join(_fault_dir, "fault_dump.log"), "a", encoding="utf-8")
    faulthandler.enable(file=_fault_file, all_threads=True)
except Exception:
    pass

# 子进程能力探测入口：必须放在所有重依赖 import 之前。
# 打包后 sys.executable 就是本程序，system_capabilities 会带 --probe-cuda 再拉起自己，
# 这里只输出一段 JSON 后退出，不初始化 FastAPI / 数据库 / 调度器。
# 目的：把「加载显卡库」的风险关在子进程里，崩了也不会带走后端。
if __name__ == "__main__" and "--probe-cuda" in sys.argv:
    from app.utils.cuda_probe_worker import main as _probe_main

    sys.exit(_probe_main())

from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles
from dotenv import load_dotenv

from app.db.init_db import init_db
from app.db.provider_dao import seed_default_providers
from app.exceptions.exception_handlers import register_exception_handlers
# from app.db.model_dao import init_model_table
# from app.db.provider_dao import init_provider_table
from app.utils.logger import get_logger
from app import create_app
from app.services.task_recovery import mark_interrupted_tasks
from app.services.transcriber_config_manager import TranscriberConfigManager
from events import register_handler

logger = get_logger(__name__)
load_dotenv()

# 读取 .env 中的路径
static_path = os.getenv('STATIC', '/static')
out_dir = os.getenv('OUT_DIR', './static/screenshots')

# 自动创建本地目录（static 和 static/screenshots）
static_dir = "static"
uploads_dir = "uploads"
if not os.path.exists(static_dir):
    os.makedirs(static_dir)
if not os.path.exists(uploads_dir):
    os.makedirs(uploads_dir)

if not os.path.exists(out_dir):
    os.makedirs(out_dir)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # uvicorn 的 logging 配置在 import 之后才生效，这里再装一次脱敏过滤器（幂等），
    # 保证它新建的 handler 也不会把 API Key / token 明文写进日志。
    from app.utils.log_redaction import install_log_redaction
    install_log_redaction()

    # 启动序列拆成 6 步、每步独立日志 + 异常时打明确的 [startup N/6 FAILED] 标记。
    # 目的：用户 docker logs 一眼能看出后端死在哪一步，避免「容器一直重启但看不出原因」。
    try:
        # 崩溃会话标记：上次是异常退出（原生崩溃 / 被强杀）时，本次自动进入安全模式
        # （CPU + tiny），并把原因写进状态接口给前端横幅展示。
        logger.info("[startup 0/6] safe_mode.begin_session() — 检查上次是否异常退出")
        from app.utils import safe_mode as _safe_mode
        _session = _safe_mode.begin_session()
        if _session.get("active"):
            logger.warning(
                f"           安全模式已开启：{_session.get('reason')}"
                f"（连续异常次数={_session.get('crash_count')}）"
            )
        else:
            logger.info(f"           会话标记已写入：{_session.get('session_started_at')}")

        logger.info("[startup 1/6] register_handler() — 注册事件处理器")
        register_handler()

        logger.info("[startup 2/6] init_db() — 初始化 SQLite 数据库（建表 + 回填历史笔记）")
        init_db()

        # FR-21：首次启动写入 4 个内置生成预设（幂等，按名字去重）
        from app.db.preset_dao import seed_builtin_presets
        _seeded = seed_builtin_presets()
        if _seeded:
            logger.info(f"           已写入 {_seeded} 个内置生成预设")

        logger.info("[startup 3/6] mark_interrupted_tasks() — 恢复重启前残留的任务")
        recovery = mark_interrupted_tasks()
        logger.info(
            f"           残留任务恢复：{recovery['recovered']} 个标记为中断，"
            f"{recovery['status_files_updated']} 个状态文件已更新"
        )

        # FR-34：重启恢复——running 批次置 paused（条目不重不漏，用户点继续接着跑）
        try:
            from app.db.batch_dao import pause_all_running
            pause_all_running()
        except Exception as e:
            logger.warning(f"[startup] 批次恢复失败（不影响主服务）: {e}")

        logger.info("[startup 4/6] TranscriberConfigManager — 读取转写器配置")
        # 转写器不再在启动时强制初始化，而是在首次生成笔记时按需创建。
        # 如果配置了不可用的类型（如 mlx-whisper 未安装），会在使用时报错而非静默回退。
        _cfg = TranscriberConfigManager().get_config()
        logger.info(
            f"           当前转写器: type={_cfg['transcriber_type']}, "
            f"model_size={_cfg['whisper_model_size']}"
        )
        # 扫描「本地模型目录」：把用户已有的模型（whisper-base 之类的命名）归一化登记，
        # 避免安装版因为目录/命名不一致而重复下载。失败只记日志，不影响启动。
        try:
            from app.transcriber.whisper_local_models import refresh_and_log
            refresh_and_log()
        except Exception:
            logger.warning("[startup] 本地 whisper 模型目录扫描失败（不影响主服务）", exc_info=True)

        # GPU 转写预检：缺 cuDNN 9 / cuBLAS 12 时这里就直接写清「本次用 CPU + 原因」，
        # 而不是等到第一次转写让 ctranslate2 在原生层崩溃（0xC0000409，整个后端退出）。
        try:
            from app.transcriber.whisper_device import device_status
            _device = device_status()
            logger.info(
                f"           Whisper 设备：{_device['device']}"
                f"（mode={_device['mode']}）— {_device['reason']}"
            )
            _precheck = _device.get("precheck") or {}
            if _precheck.get("missing"):
                logger.warning(
                    f"           缺少 CUDA 运行库 {_precheck['missing']}，已自动回退 CPU 转写；"
                    f"检查路径：{[d.get('path') for d in (_precheck.get('search_dirs') or []) if d.get('exists')]}"
                )
        except Exception:
            logger.warning("[startup] Whisper 设备预检失败（不影响主服务）", exc_info=True)

        logger.info("[startup 5/6] seed_default_providers() — 初始化默认 LLM 供应商")
        seed_default_providers()

        logger.info("[startup 6/6] 启动完成，等待请求")

        # FR-23：把实际监听端口写进运行期端口文件，pageboy-mcp.exe 兜底读取
        try:
            from pathlib import Path as _Path

            _runtime_dir = _Path(__file__).resolve().parent / "runtime"
            _runtime_dir.mkdir(exist_ok=True)
            (_runtime_dir / "port").write_text(
                os.getenv("BACKEND_PORT", "8483"), encoding="utf-8"
            )
            logger.info(f"           运行期端口文件已写入：{_runtime_dir / 'port'}")
        except Exception as e:
            logger.warning(f"[startup] 端口文件写入失败（不影响主服务）: {e}")
    except Exception:
        logger.exception("[startup FAILED] 后端启动期异常，详见堆栈；容器会退出并由 restart 策略决定是否重试")
        raise

    # 知识库调度器（每日简报 / 每周回顾占位）属于可选能力：
    # 启动失败只记日志，绝不能让主服务起不来。
    try:
        from app.services.knowledge_scheduler import knowledge_scheduler
        knowledge_scheduler.start()
    except Exception:
        logger.exception("[startup] 知识库调度器启动失败（不影响主服务）")

    # FR-34：批次执行器（守护线程；失败只记日志，不影响主服务）
    try:
        from app.services.batch_runner import batch_runner
        batch_runner.start()
    except Exception:
        logger.exception("[startup] 批次执行器启动失败（不影响主服务）")

    yield

    try:
        from app.services.batch_runner import batch_runner
        batch_runner.stop()
    except Exception:
        logger.warning("[shutdown] 批次执行器停止失败", exc_info=True)

    try:
        from app.services.knowledge_scheduler import knowledge_scheduler
        knowledge_scheduler.stop()
    except Exception:
        logger.warning("[shutdown] 知识库调度器停止失败", exc_info=True)

    # 正常退出：清掉会话标记，下次启动就不会被误判成「上次崩溃」而进安全模式
    try:
        from app.utils import safe_mode as _safe_mode
        _safe_mode.end_session("lifespan shutdown")
    except Exception:
        logger.warning("[shutdown] 会话标记清理失败", exc_info=True)

app = create_app(lifespan=lifespan)

# 允许的源：本地 web 端 + Tauri 桌面端 + 浏览器扩展（chrome/edge/firefox）
# 用 regex 是因为 chrome-extension://<id> 的 id 在每次开发版加载时不固定
# Tauri 2 不同平台 webview origin 不一样，必须全列：
#   - macOS:   tauri://localhost  （自定义协议）
#   - Windows: https://tauri.localhost  （Edge WebView2）
#   - Linux:   http://tauri.localhost   （WebKitGTK）
# 漏掉哪个都会导致桌面端 fetch 返回 200 但 browser 因为 CORS 拒绝读响应，
# 表现为前端「连不上后端」但后端日志一片 200 OK。
CORS_ORIGIN_REGEX = (
    r"^chrome-extension://[a-z]+$"
    r"|^moz-extension://.+$"
    r"|^http://(localhost|127\.0\.0\.1)(:\d+)?$"
    r"|^tauri://localhost$"
    r"|^https?://tauri\.localhost$"
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
register_exception_handlers(app)
app.mount(static_path, StaticFiles(directory=static_dir), name="static")
app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")









def _default_host() -> str:
    """监听地址：BACKEND_HOST 显式指定时以它为准（Docker / 安装包都走这条路）。

    未指定时按手机投递开关决定：
      - 开启（或从未设置过，默认开启）→ 0.0.0.0，配合 LAN_GUARD 中间件
        把非本机来源限制在手机投递链路白名单内；
      - 明确关闭过投递（app_meta capture_enabled=0）→ 127.0.0.1，不向局域网开口。
    首次启动 DB 还没建好时读不到配置，按开启处理，行为与历史版本一致。
    """
    env_host = os.getenv("BACKEND_HOST", "").strip()
    if env_host:
        return env_host
    try:
        from app.db.migrations import get_meta
        from app.services.capture_service import ENABLED_KEY

        raw = str(get_meta(ENABLED_KEY) or "").strip().lower()
        return "127.0.0.1" if raw in ("0", "false", "off", "no") else "0.0.0.0"
    except Exception:
        return "0.0.0.0"


if __name__ == "__main__":
    port = int(os.getenv("BACKEND_PORT", 8483))
    host = _default_host()
    if host == "127.0.0.1":
        logger.info("监听 127.0.0.1（手机投递已关闭；需要手机投递请开启后再重启）")
    elif not os.getenv("BACKEND_HOST"):
        logger.info("监听 0.0.0.0（手机投递需要局域网访问；LAN_GUARD 已限制非本机来源）")
    else:
        logger.info(f"监听 {host}（BACKEND_HOST 显式指定）")
    uvicorn.run(app, host=host, port=port, reload=False)
