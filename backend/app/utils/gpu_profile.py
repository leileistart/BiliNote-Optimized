"""GPU 运行时画像与分层引导（普适版：不依赖特定显卡型号、盘符或固定环境）。

设计目标：
    1) 从「实际探测到的事实」推导画像，而不是假设某一种 CUDA / cuDNN 版本或某块显卡：
       - 平台（windows / linux / darwin / 其它）
       - 是否有 NVIDIA 设备、驱动与显存
       - 实际出现的运行库主版本（从 cudnn_ops64_9.dll / cublas64_12.dll 这类文件名解析）
       - 缺失项、可安全使用的设备、场景码
    2) 由画像动态生成「三层引导」：核心结论 → 可执行步骤（含前置条件与预期结果）
       → 常见卡点。文案中不写死具体型号、版本号、盘符或安装路径；
       目标目录优先取本次探测里真实存在的目录，其次取 manifest 声明的相对路径。

本模块只用标准库、纯函数，不碰任何显卡库与子进程，可在任意环境单测。
"""
import os
import re
from typing import Dict, List, Optional, Tuple

# 文件名 → (库族名, 归一化标签)
_FAMILY_PATTERNS = (
    (re.compile(r"(?i)^cudnn.*_(\d+)\.dll$"), "cuDNN"),
    (re.compile(r"(?i)^cublas.*_(\d+)\.dll$"), "cuBLAS"),
    (re.compile(r"(?i)^cudart.*_(\d+)\.dll$"), "CUDA 运行时"),
)

# 库族 → 默认相对安装目录（仅当本次探测与 manifest 都给不出目录时兜底）
_FALLBACK_TARGETS = {
    "cuDNN": "_internal/cudnn/bin",
    "cuBLAS": "_internal/cublas/bin",
    "CUDA 运行时": "_internal/cuda/bin",
}

# 场景码：只描述「发生了什么」，不绑定硬件型号
SCENARIO_READY = "gpu_ready"
SCENARIO_DRIVER = "driver_missing"
SCENARIO_RUNTIME = "runtime_missing"
SCENARIO_VRAM = "vram_low"
SCENARIO_PROBE = "probe_failed"
SCENARIO_DISABLED = "cpu_by_policy"
SCENARIO_UNKNOWN = "cpu_fallback"

_DRIVER_CODES = {"gpu_driver_missing", "gpu_driver_too_old"}
_RUNTIME_CODES = {"gpu_cudnn_missing", "gpu_cublas_missing", "gpu_cuda_runtime_missing"}
_PROBE_CODES = {"gpu_probe_failed", "gpu_probe_crashed", "gpu_runtime_crashed"}


def _family_of(name: str) -> Tuple[Optional[str], Optional[str]]:
    """从 DLL 文件名解析库族与主版本；解析不出版本时也返回库族。"""
    text = str(name or "").strip()
    low = text.lower()
    for pattern, label in _FAMILY_PATTERNS:
        match = pattern.match(text)
        if match:
            return label, match.group(1)
    if low.startswith("cudnn"):
        return "cuDNN", None
    if low.startswith("cublas"):
        return "cuBLAS", None
    if low.startswith("cudart"):
        return "CUDA 运行时", None
    return None, None


def detect_families(names: List[str]) -> Dict[str, List[str]]:
    """汇总出现过的运行库族及其主版本（去重、升序）。"""
    out: Dict[str, set] = {}
    for name in names:
        family, major = _family_of(name)
        if not family:
            continue
        versions = out.setdefault(family, set())
        if major:
            versions.add(major)
    return {key: sorted(value) for key, value in sorted(out.items())}


def _group_missing(missing: List[str]) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for name in missing:
        family, _ = _family_of(name)
        out.setdefault(family or "其它运行库", []).append(str(name))
    return out


def _family_label(family: str, versions: List[str]) -> str:
    return f"{family} {' / '.join(versions)}" if versions else family


def _platform_kind(caps: Dict[str, object]) -> str:
    raw = str(caps.get("platform") or ("windows" if os.name == "nt" else os.sys.platform))
    low = raw.lower()
    if low.startswith("win"):
        return "windows"
    if low.startswith("darwin") or low.startswith("mac"):
        return "macos"
    if low.startswith("linux"):
        return "linux"
    return low or "unknown"


def _scenario_of(caps: Dict[str, object], platform: str) -> str:
    if caps.get("ok"):
        return SCENARIO_READY
    code = str(caps.get("reason_code") or "")
    if code in _DRIVER_CODES:
        return SCENARIO_DRIVER
    if code in _RUNTIME_CODES:
        return SCENARIO_RUNTIME
    if code == "gpu_vram_insufficient":
        return SCENARIO_VRAM
    if code in {"gpu_disabled_by_user", "gpu_safe_mode", "gpu_runtime_crashed"}:
        return SCENARIO_DISABLED
    if code in _PROBE_CODES:
        return SCENARIO_PROBE
    if platform != "windows":
        return SCENARIO_DRIVER
    return SCENARIO_UNKNOWN


def build_profile(caps: Dict[str, object]) -> Dict[str, object]:
    """把探测结论整理成与硬件型号无关的运行时画像。"""
    platform = _platform_kind(caps)
    missing = [str(x) for x in (caps.get("missing") or [])]
    optional_missing = [str(x) for x in (caps.get("optional_missing") or [])]
    checked = [item for item in (caps.get("checked_paths") or []) if isinstance(item, dict)]
    loaded = [str((item or {}).get("name")) for item in (caps.get("loaded") or []) if isinstance(item, dict)]

    families = detect_families(missing + loaded + optional_missing)
    gpu_name = caps.get("gpu_name")
    driver_version = caps.get("driver_version")
    vram_mb = caps.get("vram_mb")
    has_nvidia = bool(gpu_name or driver_version)

    if platform == "macos":
        vendor = "apple"
    elif has_nvidia:
        vendor = "nvidia"
    elif platform == "windows":
        vendor = "none_or_other"
    else:
        vendor = "unknown"

    ok = bool(caps.get("ok"))
    scenario = _scenario_of(caps, platform)
    if ok:
        headline = "GPU 加速已就绪"
        impact = "转写将使用 GPU 加速，速度更快"
    elif scenario == SCENARIO_RUNTIME:
        headline = "GPU 加速未启用：缺少运行库，但软件可以正常使用"
        impact = "现在会自动使用 CPU 转写，能正常生成笔记，只是速度慢一些"
    elif scenario == SCENARIO_DRIVER:
        headline = "GPU 加速未启用：未检测到可用的 CUDA 驱动/设备，但软件可以正常使用"
        impact = "现在会自动使用 CPU 转写，能正常生成笔记，只是速度慢一些"
    elif scenario == SCENARIO_VRAM:
        headline = "显存偏小，已自动回退 CPU"
        impact = "这样可避免转写中途显存不足；可改用更小的转写档位"
    elif scenario == SCENARIO_DISABLED:
        headline = "当前按安全/保护策略使用 CPU"
        impact = "属于保护机制，不是故障；确认环境正常后可重新启用 GPU"
    elif scenario == SCENARIO_PROBE:
        headline = "本次检测未完成，已保守使用 CPU"
        impact = "后端不会退出，可稍后重新检测；持续失败可开启安全模式"
    else:
        headline = "当前使用 CPU 转写，软件可以正常使用"
        impact = "不影响生成笔记；若本机有 NVIDIA 显卡，可按下方步骤启用 GPU 加速"

    return {
        "scenario": scenario,
        "headline": headline,
        "impact": impact,
        "platform": platform,
        "gpu_vendor": vendor,
        "nvidia_gpu_detected": has_nvidia,
        "usable_device": "cuda" if ok else "cpu",
        "runtime_families": families,
        "missing_groups": _group_missing(missing),
        "checked_dir_count": len(checked),
        "existing_dir_count": sum(1 for item in checked if item.get("exists")),
        "reason_code": str(caps.get("reason_code") or ""),
        "gpu_name": gpu_name,
        "driver_version": driver_version,
        "vram_mb": vram_mb,
    }


def _target_dirs(caps: Dict[str, object], targets: Optional[Dict[str, str]]) -> Dict[str, str]:
    """为每个库族挑一个「真实存在」的目标目录，避免让用户建错层级。

    顺序：本次探测中存在的 bundled/目标目录 > manifest 声明 > 通用兜底。
    """
    checked = [item for item in (caps.get("checked_paths") or []) if isinstance(item, dict)]
    themes = {
        "cuDNN": ("cudnn", "cudnn"),
        "cuBLAS": ("cublas", "cublas"),
        "CUDA 运行时": ("cuda", "cuda_runtime"),
    }
    out: Dict[str, str] = {}
    for family, (key, hint) in themes.items():
        matched = ""
        for item in checked:
            path = str(item.get("path") or "")
            low = path.replace("\\", "/").lower()
            if item.get("exists") and (f"/{key}/bin" in low or low.endswith(f"\\{key}\\bin")):
                matched = path
                break
        if not matched:
            declared = (targets or {}).get(key)
            matched = str(declared) if declared else _FALLBACK_TARGETS[family]
        out[family] = matched
    return out


def build_guidance(
    caps: Dict[str, object],
    targets: Optional[Dict[str, str]] = None,
    install_base: Optional[str] = None,
) -> Dict[str, object]:
    """生成零基础用户可照做的三层引导；全部由探测事实动态拼装。"""
    profile = build_profile(caps)
    scenario = profile["scenario"]
    platform = profile["platform"]
    missing = [str(x) for x in (caps.get("missing") or [])]
    groups = _group_missing(missing)
    families = detect_families(missing)
    dirs = _target_dirs(caps, targets)
    driver_version = profile.get("driver_version")
    vram_mb = profile.get("vram_mb")
    base_hint = str(install_base or "").strip()

    prerequisites: List[str] = []
    steps: List[Dict[str, str]] = []
    pitfalls: List[Dict[str, str]] = []
    success = "重新检测后，状态徽章变为「GPU 加速」，回退提示消失"

    if scenario == SCENARIO_READY:
        success = "当前已显示「GPU 加速」，无需额外操作"

    elif scenario == SCENARIO_RUNTIME and platform == "windows":
        library_desc = "、".join(
            _family_label(family, families.get(family, [])) for family in groups
        )
        prerequisites = [
            "本机已检测到 NVIDIA 显卡与可用驱动"
            + (f"（驱动 {driver_version}）" if driver_version else "")
            + (f"、显存 {vram_mb} MB" if vram_mb else "")
            + "；不需要重装驱动或重装书童。",
            f"只需补齐缺少的 {len(missing)} 个运行库文件：{library_desc}；"
            "主版本以文件名里的数字为准（例如文件名结尾是 _9 就选对应主版本 9）。",
            "建议先关闭书童再复制文件；不需要管理员权限，也不需要修改系统 PATH。",
        ]
        if base_hint:
            prerequisites.append("安装目录可点设置页的「打开安装目录」直接前往；目录里能看到 _internal 文件夹即为正确位置。")

        for family, names in groups.items():
            label = _family_label(family, families.get(family, []))
            target = dirs.get(family, _FALLBACK_TARGETS.get(family, ""))
            name_list = "、".join(names)
            prerequisites.append(f"{label} 需要的 {name_list} 可从 NVIDIA 官网或对应官方运行库包获取。")
            steps.append({
                "title": f"准备 {label} 运行库",
                "action": f"下载与文件名主版本一致的 {label} 官方包（Windows 64 位），解压后打开 bin 文件夹，确认能看到 {name_list}。",
                "expected": f"已找到 {name_list}；若压缩包根目录直接是 dll 文件，不必再找 bin 文件夹。",
            })
            steps.append({
                "title": f"放入 {label} 文件",
                "action": f"把 {name_list} 这几个 dll 文件复制到安装目录的 {target} 文件夹（该文件夹已存在）。",
                "expected": f"{target} 里直接能看到 {name_list}。",
            })

        steps.append({
            "title": "重新打开并检测",
            "action": "重新打开书童，在「设置 → 设备与性能」或「部署监控」点「重新检测」。",
            "expected": success,
        })
        pitfalls = [
            {
                "symptom": "重新检测后仍是 CPU 模式",
                "cause": "常见为没有重启书童、把整个 bin 文件夹复制进去形成了 bin\\bin，或漏复制了某个 dll。",
                "fix": "关闭书童再打开；确认目标文件夹里是直接放着 dll 文件；按上方文件名逐个核对。",
            },
            {
                "symptom": "下载页要求登录或找不到对应主版本",
                "cause": "NVIDIA 官方运行库通常需要免费账号并区分主版本。",
                "fix": "选择与文件名数字一致的主版本；若暂时不想安装，可直接继续用 CPU，不影响生成笔记。",
            },
            {
                "symptom": "系统里已装过 CUDA，仍提示缺库",
                "cause": "书童优先读取安装目录内的运行库，系统 PATH 里的版本可能与推理引擎所需主版本不同。",
                "fix": "按上方目标目录补齐对应主版本的 dll，再点「重新检测」。",
            },
        ]

    elif scenario == SCENARIO_RUNTIME:
        library_desc = "、".join(_family_label(family, families.get(family, [])) for family in groups)
        prerequisites = [
            f"本机已检测到可用的 CUDA 设备，但缺少运行库：{library_desc or 'CUDA 运行库'}。",
            "不需要重装书童；按当前操作系统的官方方式安装对应主版本的运行库即可。",
        ]
        steps = [
            {
                "title": "安装对应主版本的运行库",
                "action": "按 NVIDIA 官方说明安装与缺失文件名主版本一致的 cuDNN / cuBLAS / CUDA 运行时，并确保动态链接器能找到它们。",
                "expected": "系统中能解析到上述库文件。",
            },
            {
                "title": "重新检测",
                "action": "重新打开书童并点「重新检测」。",
                "expected": success,
            },
        ]
        pitfalls = [
            {
                "symptom": "安装后仍提示缺库",
                "cause": "动态链接器未刷新缓存或库主版本不匹配。",
                "fix": "刷新系统库缓存（如 ldconfig）、重开书童后再点「重新检测」。",
            },
        ]

    elif scenario == SCENARIO_DRIVER:
        prerequisites = [
            "GPU 加速需要 NVIDIA 显卡与可用的 CUDA 驱动；当前未检测到满足条件的设备。",
            "没有独立显卡或不想折腾 GPU 时，可以直接使用 CPU 转写，不影响生成笔记。",
        ]
        steps = [
            {
                "title": "确认显卡与驱动",
                "action": "若本机确有 NVIDIA 显卡，到 NVIDIA 官方驱动页按显卡系列与操作系统下载最新驱动并安装，安装完成后重启电脑。",
                "expected": "系统命令 nvidia-smi 能正常返回显卡名称与驱动版本。",
            },
            {
                "title": "重新检测",
                "action": "打开书童，点「重新检测」。",
                "expected": success,
            },
        ]
        pitfalls = [
            {
                "symptom": "笔记本有独显但检测不到",
                "cause": "部分机型需要在系统显卡设置里启用独显，或驱动未正确安装。",
                "fix": "确认设备管理器中 NVIDIA 显卡正常，再重装官方驱动；仍不行就继续使用 CPU。",
            },
            {
                "symptom": "没有 NVIDIA 显卡",
                "cause": "GPU 加速仅支持 CUDA 设备。",
                "fix": "保持 CPU 转写即可，可选用更小的转写档位提升速度。",
            },
        ]

    elif scenario == SCENARIO_VRAM:
        prerequisites = [
            "显存低于安全阈值，程序已自动回退 CPU 以避免转写中途显存不足。",
            "不需要重装驱动或运行库。",
        ]
        steps = [
            {
                "title": "选择更小的转写档位",
                "action": "在「设置 → 转写」把模型档位调小（如 base / tiny），然后重试。",
                "expected": "CPU/小显存下转写更稳定；如果仍显存不足，保持 CPU 档位即可。",
            },
        ]
        pitfalls = [
            {
                "symptom": "想强行使用 GPU",
                "cause": "显存不足时强制 GPU 可能中断任务。",
                "fix": "先换小模型；确认显存足够后再重新检测。",
            },
        ]

    elif scenario == SCENARIO_PROBE:
        prerequisites = [
            "本次自动检测未完成或超时，程序已保守使用 CPU，后端不会退出。",
            "无需改动系统设置。",
        ]
        steps = [
            {
                "title": "重新检测一次",
                "action": "点击「重新检测」，等待检测完成。",
                "expected": "得到明确的 GPU 加速或 CPU 结论。",
            },
            {
                "title": "反复失败时的退路",
                "action": "在「设置 → 设备与性能」开启安全模式（CPU + 小模型），或查看后端日志。",
                "expected": "稳定运行 CPU 转写，不影响生成笔记。",
            },
        ]
        pitfalls = [
            {
                "symptom": "每次检测都超时或崩溃",
                "cause": "可能是显卡驱动无响应或原生运行库异常。",
                "fix": "重启电脑与驱动；仍失败就保持安全模式继续用 CPU。",
            },
        ]

    elif scenario == SCENARIO_DISABLED:
        prerequisites = [
            "当前处于用户策略、安全模式或失败冷却保护中，程序主动使用 CPU。",
            "这不是故障，也不需要重装任何组件。",
        ]
        steps = [
            {
                "title": "恢复 GPU（可选）",
                "action": "确认运行库与驱动已正常后，在「设置 → 设备与性能」点「重新启用 GPU」或清除冷却；若手动设置了 WHISPER_DEVICE=cpu，请改回 auto。",
                "expected": "重新检测后按硬件能力自动选择设备。",
            },
        ]
        pitfalls = [
            {
                "symptom": "恢复后又被切回安全模式",
                "cause": "此前出现过 GPU 运行异常，保护机制再次生效。",
                "fix": "按上方步骤补齐运行库/更新驱动；暂不处理可继续用 CPU。",
            },
        ]

    else:
        prerequisites = [
            "当前使用 CPU 转写，可以正常生成笔记；GPU 加速是可选提速项。",
            "若本机有 NVIDIA 显卡，补齐运行库后即可启用；没有显卡则无需操作。",
        ]
        steps = [
            {
                "title": "重新检测（可选）",
                "action": "安装或更新驱动/运行库后，点「重新检测」。",
                "expected": success,
            },
        ]

    return {
        "scenario": scenario,
        "headline": profile["headline"],
        "impact": profile["impact"],
        "prerequisites": prerequisites,
        "steps": steps,
        "pitfalls": pitfalls,
        "success_criteria": success,
        "diagnostics": {
            "reason_code": profile["reason_code"],
            "platform": platform,
            "runtime_families": profile["runtime_families"],
            "checked_dir_count": profile["checked_dir_count"],
            "existing_dir_count": profile["existing_dir_count"],
        },
    }


def attach(result: Dict[str, object]) -> Dict[str, object]:
    """把画像与引导挂到探测结果上；任何异常都不影响原探测结论。"""
    try:
        from app.services.gpu_pack import status as pack_status

        pack = pack_status()
        targets = pack.get("targets") if isinstance(pack, dict) else None
        install_base = pack.get("install_base") if isinstance(pack, dict) else None
    except Exception:
        targets, install_base = None, None
    try:
        result["profile"] = build_profile(result)
        result["guidance"] = build_guidance(result, targets=targets, install_base=install_base)
    except Exception:
        pass
    return result
