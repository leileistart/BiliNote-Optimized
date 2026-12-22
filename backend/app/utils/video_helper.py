import shutil
from pathlib import Path

from dotenv import load_dotenv
import subprocess
import os
load_dotenv()
api_path = os.getenv("API_BASE_URL", "http://localhost")
BACKEND_PORT= os.getenv("BACKEND_PORT", 8483)

BACKEND_BASE_URL = f"{api_path}:{BACKEND_PORT}"

from app.utils.logger import get_logger

logger = get_logger(__name__)

from typing import Optional
def screenshot_path(
    output_dir: str, timestamp: int, index: int, task_id: Optional[str] = None
) -> Path:
    """截图落盘路径：static/screenshots/{task_id}/screenshot_XXX.jpg。

    同一任务重试时按 index 同名覆盖，不再用 UUID 无限制新增文件。
    """
    base = Path(output_dir)
    target_dir = base / str(task_id) if task_id else base
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / f"screenshot_{index:03}.jpg"


def generate_screenshot(
    video_path: str,
    output_dir: str,
    timestamp: int,
    index: int,
    task_id: Optional[str] = None,
) -> str:
    """
    使用 ffmpeg 生成截图，返回生成图片路径。

    失败（ffmpeg 返回非 0 / 文件不存在 / 大小为 0）时抛 RuntimeError，
    让调用方只跳过该截图标记，而不是拿到一个坏路径写进 Markdown。
    """
    output_path = screenshot_path(output_dir, timestamp, index, task_id)

    command = [
        "ffmpeg",
        "-ss", str(timestamp),
        "-i", str(video_path),
        "-frames:v", "1",
        "-q:v", "2",
        str(output_path),
        "-y"
    ]

    logger.debug(f"Running command: {command}")
    result = subprocess.run(command, capture_output=True, text=True)

    if result.returncode != 0:
        logger.error(f"ffmpeg failed: {result.stderr}")
        raise RuntimeError(f"ffmpeg 生成截图失败（timestamp={timestamp}）")

    try:
        if not output_path.is_file() or output_path.stat().st_size <= 0:
            raise RuntimeError(f"截图文件为空或不存在：{output_path}")
    except OSError as exc:
        raise RuntimeError(f"截图文件不可用：{output_path}") from exc

    return str(output_path)



def save_cover_to_static(local_cover_path: str, subfolder: Optional[str] = "cover") -> str:
    """
    将封面图片保存到 static 目录下，并返回前端可访问的路径
    :param local_cover_path: 本地原封面路径（比如提取出来的jpg）
    :param subfolder: 子目录，默认是 cover，可以自定义
    :return: 前端访问路径，例如 /static/cover/xxx.jpg
    """
    # 项目根目录
    project_root = os.getcwd()

    # static目录
    static_dir = os.path.join(project_root, "static")

    # 确定目标子目录
    target_dir = os.path.join(static_dir, subfolder or "cover")
    os.makedirs(target_dir, exist_ok=True)

    # 拷贝文件
    file_name = os.path.basename(local_cover_path)
    target_path = os.path.join(target_dir, file_name)
    shutil.copy2(local_cover_path, target_path)  # 保留原时间戳、权限
    image_relative_path = f"/static/{subfolder}/{file_name}".replace("\\", "/")
    url_path = f"{BACKEND_BASE_URL.rstrip('/')}/{image_relative_path.lstrip('/')}"
    # 返回前端可访问的路径
    return url_path
