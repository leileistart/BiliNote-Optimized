"""契约测试：前端 services 里调用的每个接口路径，后端路由表必须真实存在。

背景（2026-12-31 实机发现）：前端 `versions.ts` / `collection.ts` 把路径写成了
`/api/library/export/docx`、`/api/library/documents/{id}/versions`、`/api/library/collections`，
而后端 library 路由挂在 `/api` 下（真实路径不带 `/library`）——全部 404，
表现为「Word 导出失败」「版本历史/合集打不开」。单测只直连后端真路径，
所以 795 个用例全绿也没拦住这种错位。本测试直接拿前端源码里的路径字面量
对后端路由表逐条核对，越界就红。

后端路由表用静态解析 app/routers/*.py 得到（不 import app）：
其他测试会往 sys.modules 塞 app 桩模块，import 方式在整套测试里不可靠；
静态解析同时更快。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FRONTEND_SERVICES = _REPO_ROOT / "BillNote_frontend" / "src" / "services"
_ROUTERS_DIR = _REPO_ROOT / "backend" / "app" / "routers"

# 前端 services 里的路径字面量：'...' / "..." / `...`
_PATH_LITERAL = re.compile(r"""['"`](/[A-Za-z0-9_\-./{}$:]*)(?:\?[^'"`]*)?['"`]""")

# 后端路由定义：router = APIRouter(prefix="/xxx", ...) 与 @router.get("/path")
_ROUTER_DECL = re.compile(r"^(\w+)\s*=\s*APIRouter\((.*)\)\s*$", re.MULTILINE)
_ROUTER_PREFIX = re.compile(r"""prefix\s*=\s*["']([^"']*)["']""")
_ROUTE_DECORATOR = re.compile(r"""@(\w+)\.(?:get|post|patch|delete|put)\(\s*["']([^"']*)["']""")


def _normalize_route(path: str) -> str:
    """后端路由参数 {document_id} → {}"""
    return re.sub(r"\{[^}]+\}", "{}", path)


def _normalize_frontend(path: str) -> str:
    """前端模板 ${id} / 变量占位 → {}；模板里的 ?a=${query} 查询串直接丢弃。"""
    path = re.sub(r"\?[^`'\"]*", "", path)
    path = re.sub(r"\$\{query\}", "", path)
    path = re.sub(r"\$\{[^}]*\}", "{}", path)
    path = re.sub(r"\{[^}]*\}", "{}", path)
    return path


def _collect_backend_routes() -> set[str]:
    """静态解析 app/routers/*.py（含 APIRouter prefix）→ 真实挂载后的 /api 路由表。"""
    routes: set[str] = set()
    mounted_routers = {
        # main app 的挂载前缀（app/__init__.py）：page_router 挂在根，其余挂 /api
        "router": "/api",
        "page_router": "",
    }
    for file in sorted(_ROUTERS_DIR.glob("*.py")):
        text = file.read_text(encoding="utf-8")
        prefixes: dict[str, str] = {}
        for m in _ROUTER_DECL.finditer(text):
            var, args = m.group(1), m.group(2)
            p = _ROUTER_PREFIX.search(args)
            prefixes[var] = p.group(1) if p else ""
        for m in _ROUTE_DECORATOR.finditer(text):
            var, path = m.group(1), m.group(2)
            if var not in prefixes:
                continue
            mount = mounted_routers.get(var, "/api")
            full = f"{mount}{prefixes[var]}{path}" or "/"
            routes.add(_normalize_route(full))
    return routes


def _matches(norm: str, routes: set[str]) -> bool:
    """归一化后的前端路径是否命中后端路由表（容忍结尾斜杠拼接 / 前缀路由）。"""
    bare = norm.rstrip("/")
    if not bare:
        return False
    if norm in routes or bare in routes:
        return True
    # '/model_list/' + providerId → '/model_list/{}'
    if norm.endswith("/") and f"{bare}/{{}}" in routes:
        return True
    # 前缀命中：后端存在 '/xx/{}' 这类参数路由或其父路由
    for route in routes:
        if route.endswith("{}"):
            prefix = route[:-2].rstrip("/")
            if norm == prefix or norm.startswith(prefix + "/"):
                return True
    return False


def _iter_frontend_paths():
    if not _FRONTEND_SERVICES.is_dir():
        pytest.skip("前端 services 目录不存在（仅后端环境）")
    for file in sorted(_FRONTEND_SERVICES.glob("*.ts")):
        text = file.read_text(encoding="utf-8")
        for match in _PATH_LITERAL.finditer(text):
            raw = match.group(1)
            # 基址本身（'/api'）不是接口路径
            if raw.rstrip("/") in ("/api", ""):
                continue
            full = raw if raw.startswith("/api") else f"/api{raw}"
            yield file.name, raw, _normalize_frontend(full)


@pytest.fixture(scope="module")
def backend_routes() -> set[str]:
    routes = _collect_backend_routes()
    assert len(routes) > 80, f"静态解析到的后端路由异常偏少（{len(routes)} 条），解析规则可能已失效"
    return routes


def test_frontend_service_paths_exist_in_backend_routes(backend_routes: set[str]):
    missing: list[str] = []
    for filename, raw, norm in _iter_frontend_paths():
        if _matches(norm, backend_routes):
            continue
        missing.append(f"{filename}: {raw} → {norm}")
    assert not missing, "前端调用了后端不存在的接口路径：\n" + "\n".join(missing)
