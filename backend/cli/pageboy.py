"""pageboy：书童（Pageboy）命令行客户端。

用法：
  pageboy submit <链接> [--type tutorial] [--depth deep] [--transcriber fast-whisper]
  pageboy status <task_id>
  pageboy wait <task_id> [--timeout 1800] [--interval 3]
  pageboy get <task_id> [--out note.md] [--transcript] [--json]
  pageboy list [--limit 10] [--status FAILED]
  pageboy config [--server http://127.0.0.1:8483] [--token blc_xxx] [--show]

直接运行：python -m cli.pageboy <子命令>（工作目录在 backend/）。
历史别名 python -m cli.bilinote 已随品牌改名移除，请改用 python -m cli.pageboy。

退出码（脚本可直接判断）：
  0 成功 / 1 参数或网络错误 / 2 任务失败 / 3 等待超时 / 4 任务不存在
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from cli.client import (
    DEFAULT_SERVER,
    PageboyClient,
    PageboyError,
    config_path,
    load_config,
    mask_token,
    resolve_server,
    resolve_token,
    save_config,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_TASK_FAILED = 2
EXIT_TIMEOUT = 3
EXIT_NOT_FOUND = 4


# ---------------- 输出 ----------------


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _err(message: str) -> None:
    print(message, file=sys.stderr)


def _summary_line(data: Dict[str, Any]) -> str:
    status = data.get("status") or ""
    label = data.get("status_label") or status
    progress = data.get("progress")
    text = f"任务 {data.get('task_id')}：{label}"
    if isinstance(progress, (int, float)) and status not in ("SUCCESS", "FAILED", "INTERRUPTED", "CANCELLED"):
        text += f"（{int(progress)}%）"
    return text


def _print_error_block(data: Dict[str, Any]) -> None:
    error = data.get("error") or {}
    _err(f"任务失败：{error.get('title') or data.get('status_label') or '未知原因'}")
    if error.get("detail"):
        _err(f"原因：{error['detail']}")
    if error.get("suggestion"):
        _err(f"建议：{error['suggestion']}")
    _err(f"错误码：{error.get('code') or 'unknown'}")


# ---------------- 子命令 ----------------


def _cmd_submit(client: PageboyClient, args) -> int:
    data = client.submit(
        args.url,
        note_style_type=args.note_type,
        note_depth=args.depth,
        transcriber_type=args.transcriber,
        whisper_model_size=args.model_size,
        whisper_device=args.device,
        language=args.language,
    )
    if args.as_json:
        _print_json(data)
        return EXIT_OK

    print(f"已提交：{data.get('task_id')}")
    detail = f"平台：{data.get('platform') or '未知'}，状态：{data.get('status_label') or data.get('status')}"
    if data.get("deduped"):
        detail += "（已有进行中的同类任务，已复用）"
    print(detail)
    print(f"查询状态：pageboy status {data.get('task_id')}")
    print(f"等待完成：pageboy wait {data.get('task_id')}")
    return EXIT_OK


def _cmd_status(client: PageboyClient, args) -> int:
    data = client.status(args.task_id)
    if args.as_json:
        _print_json(data)
        return EXIT_OK

    print(_summary_line(data))
    if data.get("title"):
        print(f"标题：{data['title']}")
    if data.get("video_url"):
        print(f"链接：{data['video_url']}")
    if data.get("message"):
        print(f"说明：{data['message']}")
    if data.get("error"):
        _print_error_block(data)
    if data.get("terminal") and data.get("success"):
        print(f"取回笔记：pageboy get {data.get('task_id')}")
    return EXIT_OK


def _cmd_wait(client: PageboyClient, args) -> int:
    deadline = time.monotonic() + max(0.0, float(args.timeout))
    interval = max(0.05, float(args.interval))
    last_status = ""
    while True:
        data = client.status(args.task_id)
        status = str(data.get("status") or "")
        if not args.as_json and status != last_status:
            _err(_summary_line(data))
            last_status = status

        if data.get("terminal"):
            if data.get("success"):
                if args.as_json:
                    _print_json(data)
                else:
                    print(_summary_line(data))
                    print(f"取回笔记：pageboy get {data.get('task_id')}")
                return EXIT_OK
            if args.as_json:
                _print_json(data)
            else:
                _print_error_block(data)
            return EXIT_TASK_FAILED

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            message = (
                f"等待超时（{args.timeout} 秒）：任务 {args.task_id} 仍未完成，"
                f"当前状态 {data.get('status_label') or status}"
            )
            if args.as_json:
                _print_json({"timeout": True, "task_id": args.task_id, "last": data})
            _err(message)
            return EXIT_TIMEOUT
        time.sleep(min(interval, remaining))


def _cmd_get(client: PageboyClient, args) -> int:
    data = client.note(
        args.task_id,
        include_transcript=not args.no_transcript,
        max_chars=args.max_chars or None,
    )
    transcript = (data.get("transcript") or {}).get("full_text") or ""
    markdown = data.get("markdown") or ""

    if args.as_json:
        _print_json(data)
        return EXIT_OK

    if args.transcript:
        if args.transcript_out:
            Path(args.transcript_out).write_text(transcript, encoding="utf-8")
            print(args.transcript_out)
        else:
            print(transcript)
        return EXIT_OK

    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(markdown, encoding="utf-8")
        print(str(target))
        _err(f"已写入 {target}（{len(markdown)} 字符）")
    else:
        print(markdown)

    if args.transcript_out:
        Path(args.transcript_out).write_text(transcript, encoding="utf-8")
        _err(f"书面原文已写入 {args.transcript_out}（{len(transcript)} 字符）")
    else:
        _err(f"书面原文 {len(transcript)} 字符：加 --transcript 可单独取回")
    return EXIT_OK


def _cmd_list(client: PageboyClient, args) -> int:
    data = client.list_tasks(limit=args.limit, status=args.status)
    if args.as_json:
        _print_json(data)
        return EXIT_OK

    items = data.get("items") or []
    print(f"共 {data.get('total', len(items))} 个任务，显示最近 {len(items)} 个")
    for index, item in enumerate(items, start=1):
        title = item.get("title") or "(无标题)"
        print(
            f"{index}. [{item.get('status')}] {item.get('status_label') or ''} "
            f"{item.get('created_at') or ''} {title} ({item.get('task_id')})"
        )
    return EXIT_OK


def _cmd_config(client: PageboyClient, args) -> int:
    if args.clear:
        path = config_path()
        if path.exists():
            path.unlink()
            print(f"已删除配置文件：{path}")
        else:
            print("没有配置文件，无需删除")
        return EXIT_OK

    if args.server or args.token:
        path = save_config(server=args.server, token=args.token)
        print(f"已保存配置：{path}")
        if args.token:
            print("令牌将用于非本机访问；本机回环访问不需要令牌")

    config = load_config()
    server = resolve_server(None)
    token = resolve_token(None)
    if args.as_json:
        _print_json(
            {
                "server": server,
                "token_configured": bool(token),
                "token_hint": mask_token(token),
                "config_path": str(config_path()),
                "config": config,
            }
        )
        return EXIT_OK

    print(f"服务地址：{server}")
    print(f"令牌：{('已配置（' + mask_token(token) + '）') if token else '未配置（本机访问不需要）'}")
    print(f"配置文件：{config_path()}")
    if server == DEFAULT_SERVER:
        print("提示：默认连接本机后端；远程后端请用 --server 指定并配置令牌")
    return EXIT_OK


# ---------------- 入口 ----------------


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--server", help=f"后端地址（默认 {DEFAULT_SERVER}）")
    common.add_argument("--token", help="访问令牌（非本机访问时必填）")
    common.add_argument("--json", action="store_true", dest="as_json", help="输出机器可读 JSON")

    parser = argparse.ArgumentParser(
        prog="pageboy",
        description="书童 Pageboy 命令行：提交视频链接、等待生成、取回笔记",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    submit = sub.add_parser("submit", parents=[common], help="提交视频链接")
    submit.add_argument("url", help="视频链接")
    submit.add_argument("--type", dest="note_type", help="笔记类型（general/article/decision/tutorial/...）")
    submit.add_argument("--depth", help="笔记深度（brief/standard/deep）")
    submit.add_argument("--transcriber", help="转写引擎（fast-whisper/mlx-whisper/bcut/kuaishou/groq）")
    submit.add_argument("--model-size", dest="model_size", help="Whisper 模型档位（tiny/base/small/medium/large-v3）")
    submit.add_argument("--device", help="推理设备（auto/cpu/cuda）")
    submit.add_argument("--language", help="转写语言（auto/zh/en/...）")
    submit.set_defaults(handler=_cmd_submit)

    status = sub.add_parser("status", parents=[common], help="查询任务状态")
    status.add_argument("task_id", help="任务 ID")
    status.set_defaults(handler=_cmd_status)

    wait = sub.add_parser("wait", parents=[common], help="轮询到任务结束")
    wait.add_argument("task_id", help="任务 ID")
    wait.add_argument("--timeout", type=float, default=1800, help="最长等待秒数（默认 1800）")
    wait.add_argument("--interval", type=float, default=3, help="轮询间隔秒数（默认 3）")
    wait.set_defaults(handler=_cmd_wait)

    get = sub.add_parser("get", parents=[common], help="取回笔记（Markdown / 书面原文）")
    get.add_argument("task_id", help="任务 ID")
    get.add_argument("--out", help="把 Markdown 写到本地文件")
    get.add_argument("--transcript", action="store_true", help="只输出书面原文（转写全文）")
    get.add_argument("--transcript-out", dest="transcript_out", help="把书面原文写到本地文件")
    get.add_argument("--no-transcript", action="store_true", help="不请求书面原文（省带宽）")
    get.add_argument("--max-chars", type=int, default=0, help="书面原文最大字符数（0 不截断）")
    get.set_defaults(handler=_cmd_get)

    list_cmd = sub.add_parser("list", parents=[common], help="列出最近任务")
    list_cmd.add_argument("--limit", type=int, default=10, help="返回条数（默认 10）")
    list_cmd.add_argument("--status", help="状态筛选，逗号分隔（如 FAILED,SUCCESS）")
    list_cmd.set_defaults(handler=_cmd_list)

    config = sub.add_parser("config", parents=[common], help="查看 / 修改服务地址与令牌")
    config.add_argument("--clear", action="store_true", help="删除配置文件")
    config.set_defaults(handler=_cmd_config)

    return parser


def main(argv: Optional[List[str]] = None, client: Optional[PageboyClient] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if client is None:
        client = PageboyClient(server=args.server, token=args.token)
    # config 子命令的 --server/--token 是「要写入的值」，不要让它们覆盖解析结果
    try:
        return int(args.handler(client, args))
    except PageboyError as e:
        if e.http_status == 404:
            _err(f"任务不存在：{e.message}")
            return EXIT_NOT_FOUND
        # 409 且不是「还没跑完」：说明任务本身失败 / 被取消 / 结果缺失
        if e.http_status == 409 and e.code != "task_not_finished":
            _err(f"任务未成功：{e.message}（错误码：{e.code}）")
            return EXIT_TASK_FAILED
        _err(f"出错了：{e.message}（错误码：{e.code}）")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
