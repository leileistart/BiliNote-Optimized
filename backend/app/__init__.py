from fastapi import FastAPI


def create_app(lifespan) -> FastAPI:
    # 延迟到函数内 import：这样只依赖 app.db / app.enmus 的脚本（如离线单测）
    # 不会因为导入 app 包而被迫加载 yt-dlp / faster-whisper 等重依赖。
    from .routers import note, provider, model, config, chat, tasks, library, knowledge
    from .routers import capture, agent, presets, push, batches, playlist
    from .utils.lan_guard import LanGuardMiddleware
    from .utils.log_redaction import install_access_log_redaction

    # 访问日志脱敏：手机投递支持 ?token=，不能让它明文出现在 uvicorn 访问日志里
    install_access_log_redaction()

    app = FastAPI(title="Pageboy", lifespan=lifespan)
    app.include_router(note.router, prefix="/api")
    app.include_router(provider.router, prefix="/api")
    app.include_router(model.router, prefix="/api")
    app.include_router(config.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(tasks.router, prefix="/api")
    app.include_router(library.router, prefix="/api")
    app.include_router(knowledge.router, prefix="/api")
    # 手机投递：接口挂在 /api/capture，投递页挂在 /capture（不带 /api 前缀）
    app.include_router(capture.router, prefix="/api")
    app.include_router(capture.page_router)
    # Agent 接入层：/api/agent/*（真实 HTTP 状态码 + 字符串错误码，本机回环免令牌）
    app.include_router(agent.router, prefix="/api")
    # FR-21：生成预设与自定义要求红线
    app.include_router(presets.router, prefix="/api")
    # FR-30：三方推送（飞书 / Notion / Flomo）
    app.include_router(push.router, prefix="/api")
    # FR-34：批量队列
    app.include_router(batches.router, prefix="/api")
    # FR-35：收藏夹 / 播放列表整批
    app.include_router(playlist.router, prefix="/api")
    # 投递接口的请求体大小闸门（超限直接 413，不读入内存）
    app.add_middleware(capture.CaptureBodyLimitMiddleware)
    # 局域网守卫：监听 0.0.0.0（手机投递）时，非本机来源只放行手机投递链路。
    # Docker 反代场景用 PAGEBOY_LAN_GUARD=0 关闭（compose / supervisord 已配置）。
    app.add_middleware(LanGuardMiddleware)

    return app
