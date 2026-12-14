from fastapi import FastAPI


def create_app(lifespan) -> FastAPI:
    # 延迟到函数内 import：这样只依赖 app.db / app.enmus 的脚本（如离线单测）
    # 不会因为导入 app 包而被迫加载 yt-dlp / faster-whisper 等重依赖。
    from .routers import note, provider, model, config, chat, tasks, library, knowledge

    app = FastAPI(title="BiliNote", lifespan=lifespan)
    app.include_router(note.router, prefix="/api")
    app.include_router(provider.router, prefix="/api")
    app.include_router(model.router, prefix="/api")
    app.include_router(config.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(tasks.router, prefix="/api")
    app.include_router(library.router, prefix="/api")
    app.include_router(knowledge.router, prefix="/api")

    return app
