from fastapi import FastAPI


def create_app(lifespan) -> FastAPI:
    # 延迟导入路由：避免 `import app` 时把下载器 / 转写器 / LLM 依赖整棵树都拉起来，
    # 也让只依赖 db / 服务层的单元测试不必安装重型运行时依赖。
    from .routers import note, provider, model, config, chat, knowledge

    app = FastAPI(title="BiliNote",lifespan=lifespan)
    app.include_router(note.router, prefix="/api")
    app.include_router(provider.router, prefix="/api")
    app.include_router(model.router,prefix="/api")
    app.include_router(config.router,  prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(knowledge.router, prefix="/api")

    return app
