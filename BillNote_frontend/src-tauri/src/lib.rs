use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, WindowEvent};
use tauri_plugin_autostart::ManagerExt as AutostartManagerExt;
use tauri_plugin_shell::ShellExt;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use std::env;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::{Duration, Instant};
use serde::Serialize;

// Sidecar 启动期内前端不该看到「加载中」无限转。
// 总等待上限 = 启动期 PyInstaller 解压 + uvicorn bind 时间的最坏估计，
// 实测 macOS / Windows 慢盘大概 5-20s，设 45s 留余量但不至于让用户绝望。
const BACKEND_STARTUP_TIMEOUT_SECS: u64 = 45;
const BACKEND_DEFAULT_PORT: u16 = 8483;

const MAIN_WINDOW: &str = "main";
const TRAY_ID: &str = "pageboy-tray";
// 开机自启时带上这个参数：只把后端和托盘拉起来，不弹主窗口
const AUTOSTART_ARG: &str = "--autostart";

// 退出流程标志位：托盘点「退出」后置 true，此时窗口关闭事件不再拦截
static EXITING: AtomicBool = AtomicBool::new(false);

// sidecar 代次：每次 spawn +1。重启时老进程的 terminated 事件 / 老 probe 线程
// 可能晚到，用代次判断「这条消息还属不属于当前这代后端」，避免状态图标被旧进程带偏。
static SIDECAR_GENERATION: AtomicU64 = AtomicU64::new(0);

// Sidecar 子进程句柄，用 Mutex 包裹方便 restart 时杀旧进程
struct SidecarHandle(Mutex<Option<CommandChild>>);

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        // 单实例插件必须最先注册：第二次双击进程会在插件初始化阶段直接退出，
        // 只把「激活已有窗口」的回调留给第一个实例处理，避免起第二套 sidecar 抢端口。
        .plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
            // 开机自启再次触发（登录时已有实例）不打扰用户，只让已有实例继续跑
            if argv.iter().any(|arg| arg == AUTOSTART_ARG) {
                return;
            }
            show_main_window(app);
        }))
        // 开机自启：Windows 写 HKCU\Software\Microsoft\Windows\CurrentVersion\Run，
        // macOS 用 LaunchAgent（当前用户级），都不需要管理员权限、也不是系统服务。
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            Some(vec![AUTOSTART_ARG]),
        ))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(
                    tauri_plugin_log::Builder::default()
                        .level(log::LevelFilter::Info)
                        .build(),
                )?;
            }

            // 托盘先建起来：即便后端启动失败，用户也能从托盘重试 / 看日志 / 退出。
            if let Err(e) = build_tray(app.handle()) {
                eprintln!("托盘图标创建失败（不影响主窗口）: {}", e);
            }

            // 窗口默认 visible:false，由这里决定是否直接展示。
            // 开机自启场景只驻留托盘，用户点托盘图标再打开工作台。
            if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
                if launched_by_autostart() {
                    let _ = window.hide();
                } else {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }

            let exe_path = env::current_exe().expect("无法获取当前可执行文件路径");

            // 安装路径诊断：PyInstaller sidecar 在含非 ASCII / 空格的路径下经常炸（README 已警告但缺主动防御）
            // 命中时把诊断信息 emit 给前端，由顶端横幅展示，不阻断启动
            let diag = analyze_install_path(&exe_path);
            let (log_file, _) = backend_log_paths();
            let webview2 = detect_webview2();
            let port = backend_port();

            if diag.path_has_non_ascii || diag.path_has_space || !diag.parent_writable {
                let mut problems: Vec<String> = Vec::new();
                if diag.path_has_non_ascii {
                    problems.push("安装路径包含非 ASCII 字符（中文 / 日文等）".to_string());
                }
                if diag.path_has_space {
                    problems.push("安装路径包含空格".to_string());
                }
                if !diag.parent_writable {
                    problems.push("安装目录不可写（缺少权限或只读）".to_string());
                }
                emit_startup_warning(
                    app.handle(),
                    StartupWarning {
                        kind: "install_path".to_string(),
                        title: "检测到可能导致后端启动失败的安装路径".to_string(),
                        detail: format!(
                            "{}。\n建议把 Pageboy 重新安装到一个纯英文、无空格、可写的路径下（如 C:\\Pageboy\\）。\n当前路径：{}\n日志位置：{}",
                            problems.join("；"),
                            diag.exe_path,
                            log_file.display()
                        ),
                        exe_path: diag.exe_path.clone(),
                        path_has_non_ascii: diag.path_has_non_ascii,
                        path_has_space: diag.path_has_space,
                        parent_writable: diag.parent_writable,
                        port,
                        log_path: log_file.display().to_string(),
                        webview2_available: webview2.available,
                        webview2_version: webview2.version.clone(),
                    },
                );
            }

            // WebView2 缺失：Tauri 窗口无法渲染。这里仍然 emit 一条告警（有 WebView2 时不会触发），
            // 并把它写进 check_backend_environment，供启动失败对话框展示修复指引。
            if !webview2.available {
                emit_startup_warning(
                    app.handle(),
                    StartupWarning {
                        kind: "webview2_missing".to_string(),
                        title: "缺少 Microsoft Edge WebView2 运行时".to_string(),
                        detail: "Pageboy 桌面窗口依赖 WebView2 才能显示界面。\n安装「Microsoft Edge WebView2 Runtime」（Windows 10/11 通常已自带），装好后重新打开 Pageboy。\n也可以在浏览器里直接用 Web 版（后端起来后访问 http://127.0.0.1:8483）。".to_string(),
                        exe_path: diag.exe_path.clone(),
                        path_has_non_ascii: diag.path_has_non_ascii,
                        path_has_space: diag.path_has_space,
                        parent_writable: diag.parent_writable,
                        port,
                        log_path: log_file.display().to_string(),
                        webview2_available: false,
                        webview2_version: None,
                    },
                );
            }

            // 8483 被占用：先判断占用者是不是上次残留的书童后端。
            // 是 → 自动清理并继续启动；不是 → 中文提示明确指出占用程序，让用户自己决定。
            if TcpListener::bind(("127.0.0.1", port)).is_err() {
                let occupant = port_occupant(port);
                let occupant_name = occupant
                    .as_ref()
                    .map(|(_, name)| name.clone())
                    .unwrap_or_default();
                // 新旧 sidecar 名都认：升级前残留的 BiliNoteBackend 也要能自动清理
                let lower = occupant_name.to_lowercase();
                let is_ours = lower.contains("pageboy") || lower.contains("bilinote");
                let reclaimed = if is_ours {
                    occupant
                        .as_ref()
                        .map(|(pid, _)| kill_pid(*pid))
                        .unwrap_or(false)
                } else {
                    false
                };

                if reclaimed {
                    emit_startup_warning(
                        app.handle(),
                        StartupWarning {
                            kind: "port_recovered".to_string(),
                            title: format!("端口 {} 被上次残留的 Pageboy 后端占用，已自动清理", port),
                            detail: format!(
                                "已结束残留进程 {}（PID {}），继续启动本次后端。\n如果多次出现，说明上次退出时后端没有正常结束；可以点「打开日志」查看退出原因。\n日志位置：{}",
                                occupant_name,
                                occupant.as_ref().map(|(pid, _)| *pid).unwrap_or(0),
                                log_file.display()
                            ),
                            exe_path: diag.exe_path.clone(),
                            path_has_non_ascii: diag.path_has_non_ascii,
                            path_has_space: diag.path_has_space,
                            parent_writable: diag.parent_writable,
                            port,
                            log_path: log_file.display().to_string(),
                            webview2_available: webview2.available,
                            webview2_version: webview2.version.clone(),
                        },
                    );
                } else {
                    let who = if occupant_name.is_empty() {
                        "未知程序".to_string()
                    } else {
                        format!(
                            "{}（PID {}）",
                            occupant_name,
                            occupant.as_ref().map(|(pid, _)| *pid).unwrap_or(0)
                        )
                    };
                    emit_startup_warning(
                        app.handle(),
                        StartupWarning {
                            kind: "port_in_use".to_string(),
                            title: format!("端口 {} 已被占用", port),
                            detail: format!(
                                "占用程序：{}。\n后端无法绑定 127.0.0.1:{}，界面会一直停在「后端未就绪」。\n处理方式任选其一：\n1) 在任务管理器里结束占用程序后点「重试」；\n2) 设置环境变量 BACKEND_PORT=8484 后重新打开 Pageboy；\n3) 如果是别的 Pageboy 实例在运行，直接使用那一个窗口即可。\n日志位置：{}",
                                who, port, log_file.display()
                            ),
                            exe_path: diag.exe_path.clone(),
                            path_has_non_ascii: diag.path_has_non_ascii,
                            path_has_space: diag.path_has_space,
                            parent_writable: diag.parent_writable,
                            port,
                            log_path: log_file.display().to_string(),
                            webview2_available: webview2.available,
                            webview2_version: webview2.version.clone(),
                        },
                    );
                }
            }

            // 检查 ffmpeg 是否在 PATH 中可用
            check_ffmpeg_availability();

            // 先把 state 放进去，保证 spawn 失败 / 托盘重启两条路径都能落到同一处句柄
            app.manage(SidecarHandle(Mutex::new(None)));

            // 启动 Sidecar。失败时不要中断 Tauri 启动流程：
            // 前端健康检查会进入失败态并展示中文原因（路径 / 端口 / FFmpeg / 依赖），
            // 用户在对话框里可以直接「重试」或「打开日志」，比直接闪退可诊断得多。
            if let Err(e) = start_backend_sidecar(app.handle()) {
                eprintln!("Sidecar 启动失败: {}", e);
                update_tray_status(app.handle(), TrayStatus::Error);
                let app_handle = app.handle().clone();
                let reason = e;
                std::thread::spawn(move || {
                    // 等前端挂上 listener 再 emit，避免这条失败原因丢失
                    std::thread::sleep(std::time::Duration::from_millis(1500));
                    if let Some(window) = app_handle.get_webview_window(MAIN_WINDOW) {
                        let payload = format!("后端进程启动失败：{}", reason);
                        let _ = window.emit("backend-startup-timeout", payload);
                    }
                });
            }

            // 启动成功时 start_backend_sidecar 内部会起 ready probe（轮询 /api/sys_check），
            // 解决前端 useCheckBackend 在 PyInstaller 解压期瞎猜后端起没起的问题。

            Ok(())
        })
        // 关闭窗口 = 最小化到托盘：拦下 CloseRequested 只做 hide，
        // 窗口没被销毁，Tauri 主循环就不会因为「最后一个窗口关闭」而退出，
        // 后端 sidecar 与调度器继续常驻。
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                if !EXITING.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            get_system_env_vars,
            find_executable_path,
            run_command_with_env,
            test_ffmpeg_access,
            get_install_path_diagnostics,
            restart_backend_sidecar,
            check_backend_environment,
            open_backend_log,
            open_install_directory,
            reveal_in_explorer,
            open_exported_file,
            get_autostart_enabled,
            set_autostart_enabled
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        // 用 build()+run() 拿到 RunEvent 流，关键诉求：app 退出前必须 kill 掉 PyInstaller
        // sidecar，否则它会变成持有 8483 端口的孤儿进程，下次启动书童直接 bind 失败。
        // 之前漏掉这一步导致用户 PID 96739 那种「上次没关干净 → 这次起不来」的死循环。
        .run(|app_handle, event| {
            match event {
                // ExitRequested 在用户 Cmd-Q / 点关闭 / Dock 退出时触发，先于实际进程结束。
                // Exit 是兜底——任何走到 Tauri 主循环结束的路径都会经过它。
                tauri::RunEvent::ExitRequested { .. } | tauri::RunEvent::Exit => {
                    stop_backend_sidecar(app_handle);
                }
                // macOS：关掉窗口后点 Dock 图标应该把窗口拉回来（常驻在托盘/后台时尤其需要）
                // Reopen 是 macOS 专有事件，其它平台由托盘左键 / 单实例激活负责
                #[cfg(target_os = "macos")]
                tauri::RunEvent::Reopen { .. } => {
                    show_main_window(app_handle);
                }
                _ => {}
            }
        });
}

// ---------------- 托盘 ----------------

#[derive(Clone, Copy, PartialEq)]
enum TrayStatus {
    Starting,
    Running,
    Error,
}

// 托盘图标状态：绿点打勾 = 后端运行中，红点打叉 = 后端异常/未就绪。
// 图标在运行时用 RGBA 数组画，避免额外引入 png 解码 feature 与二进制资源。
fn tray_status_icon(status: TrayStatus) -> Image<'static> {
    const SIZE: u32 = 32;
    let (r, g, b) = match status {
        TrayStatus::Starting => (148u8, 163u8, 184u8),
        TrayStatus::Running => (34u8, 197u8, 94u8),
        TrayStatus::Error => (239u8, 68u8, 68u8),
    };
    let mut rgba = vec![0u8; (SIZE * SIZE * 4) as usize];
    let center = SIZE as f32 / 2.0;

    for y in 0..SIZE {
        for x in 0..SIZE {
            let idx = ((y * SIZE + x) * 4) as usize;
            let dx = x as f32 + 0.5 - center;
            let dy = y as f32 + 0.5 - center;
            let dist = (dx * dx + dy * dy).sqrt();
            // 半径 13.5，边缘 1.5px 做抗锯齿，缩小到 16x16 时不会太毛糙
            let alpha = if dist <= 13.5 {
                1.0
            } else if dist < 15.0 {
                (15.0 - dist) / 1.5
            } else {
                0.0
            };
            if alpha <= 0.0 {
                continue;
            }
            let glyph = match status {
                // 对勾
                TrayStatus::Running => {
                    dist_to_segment(x, y, 8.5, 16.5, 13.5, 21.5) <= 2.4
                        || dist_to_segment(x, y, 13.5, 21.5, 23.5, 10.5) <= 2.4
                }
                // 叉号
                TrayStatus::Error => {
                    dist_to_segment(x, y, 10.5, 10.5, 21.5, 21.5) <= 2.4
                        || dist_to_segment(x, y, 21.5, 10.5, 10.5, 21.5) <= 2.4
                }
                // 启动中：三条横线（省略号的感觉，缩小后仍可辨认）
                TrayStatus::Starting => {
                    dist_to_segment(x, y, 9.0, 16.0, 13.0, 16.0) <= 1.8
                        || dist_to_segment(x, y, 14.5, 16.0, 18.5, 16.0) <= 1.8
                        || dist_to_segment(x, y, 20.0, 16.0, 23.0, 16.0) <= 1.8
                }
            };
            let (cr, cg, cb) = if glyph {
                (255u8, 255u8, 255u8)
            } else {
                (r, g, b)
            };
            rgba[idx] = cr;
            rgba[idx + 1] = cg;
            rgba[idx + 2] = cb;
            rgba[idx + 3] = (alpha * 255.0) as u8;
        }
    }

    Image::new_owned(rgba, SIZE, SIZE)
}

fn dist_to_segment(px: u32, py: u32, x1: f32, y1: f32, x2: f32, y2: f32) -> f32 {
    let (px, py) = (px as f32 + 0.5, py as f32 + 0.5);
    let dx = x2 - x1;
    let dy = y2 - y1;
    let len_sq = dx * dx + dy * dy;
    let t = if len_sq <= f32::EPSILON {
        0.0
    } else {
        (((px - x1) * dx + (py - y1) * dy) / len_sq).clamp(0.0, 1.0)
    };
    let cx = x1 + t * dx;
    let cy = y1 + t * dy;
    ((px - cx).powi(2) + (py - cy).powi(2)).sqrt()
}

fn update_tray_status(app: &AppHandle, status: TrayStatus) {
    let Some(tray) = app.tray_by_id(TRAY_ID) else {
        return;
    };
    let _ = tray.set_icon(Some(tray_status_icon(status)));
    let tooltip = match status {
        TrayStatus::Starting => "Pageboy · 后端启动中",
        TrayStatus::Running => "Pageboy · 后端运行中",
        TrayStatus::Error => "Pageboy · 后端异常，点击打开",
    };
    let _ = tray.set_tooltip(Some(tooltip));
}

fn build_tray(app: &AppHandle) -> tauri::Result<()> {
    let open_workbench = MenuItem::with_id(app, "open_workbench", "打开工作台", true, None::<&str>)?;
    let open_briefing = MenuItem::with_id(app, "open_briefing", "打开今日简报", true, None::<&str>)?;
    let open_logs = MenuItem::with_id(app, "open_logs", "打开日志", true, None::<&str>)?;
    let restart = MenuItem::with_id(app, "restart_backend", "重启后端", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
    let sep_top = PredefinedMenuItem::separator(app)?;
    let sep_bottom = PredefinedMenuItem::separator(app)?;

    let menu = Menu::with_items(
        app,
        &[
            &open_workbench,
            &open_briefing,
            &open_logs,
            &sep_top,
            &restart,
            &sep_bottom,
            &quit,
        ],
    )?;

    TrayIconBuilder::with_id(TRAY_ID)
        .icon(tray_status_icon(TrayStatus::Starting))
        .tooltip("Pageboy · 后端启动中")
        .menu(&menu)
        // 左键直接打开主窗口，菜单走右键，符合 Windows / macOS 托盘习惯
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id().as_ref() {
            // HashRouter：直接改 hash，前端即使还在挂载中也会在挂载后落到目标路由
            "open_workbench" => navigate_main_window(app, "/inbox"),
            "open_briefing" => navigate_main_window(app, "/briefing"),
            "open_logs" => {
                if let Err(e) = open_backend_log(app.clone()) {
                    eprintln!("{}", e);
                }
            }
            "restart_backend" => {
                if let Err(e) = restart_backend_impl(app) {
                    eprintln!("托盘重启后端失败: {}", e);
                }
            }
            "quit" => quit_from_tray(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(tray.app_handle());
            }
        })
        .build(app)?;

    Ok(())
}

fn launched_by_autostart() -> bool {
    env::args().any(|arg| arg == AUTOSTART_ARG)
}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn navigate_main_window(app: &AppHandle, path: &str) {
    show_main_window(app);
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let script = format!("window.location.hash = '#{}';", path);
        let _ = window.eval(&script);
    }
}

// 托盘「退出」：先停后端 sidecar（进程内调度器随进程一起结束，不会残留），再退出应用。
fn quit_from_tray(app: &AppHandle) {
    EXITING.store(true, Ordering::SeqCst);
    stop_backend_sidecar(app);
    app.exit(0);
}

// ---------------- 后端进程管理 ----------------

// 关闭 / 重启 / 退出统一走这里：take() 把 child 从 state 拿走避免重复 kill。
fn stop_backend_sidecar(app: &AppHandle) {
    // 先发一次「正常退出」标记，再 taskkill：否则强杀会留下会话标记，
    // 下次启动被 safe_mode 误判成「上次崩溃」而自动降级 CPU + tiny。
    notify_backend_shutdown(backend_port());

    let Some(state) = app.try_state::<SidecarHandle>() else {
        return;
    };
    let Ok(mut guard) = state.0.lock() else {
        return;
    };
    if let Some(child) = guard.take() {
        eprintln!("[shutdown] killing backend sidecar before app exit");
        // PyInstaller onefile 是「引导进程 + 真正跑 Python 的子进程」两层结构，
        // 只 kill 引导进程会留下持有 8483 端口的孤儿，所以先按 PID 杀整棵进程树。
        kill_process_tree(child.pid());
        let _ = child.kill();
    }
}

fn kill_process_tree(pid: u32) {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let pid_str = pid.to_string();
        let _ = std::process::Command::new("taskkill")
            .args(["/PID", pid_str.as_str(), "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
    }
    #[cfg(not(target_os = "windows"))]
    {
        let pid_str = pid.to_string();
        let _ = std::process::Command::new("pkill")
            .args(["-TERM", "-P", pid_str.as_str()])
            .output();
    }
}

// 随包 / 用户手动落盘的 FFmpeg 目录：安装目录下的 ffmpeg 子目录。
// 安装包若带上 ffmpeg.exe 会放在这里；用户从官网下载后手动解压到同一位置也能被识别，
// 不必去改系统 PATH（对非技术用户更友好）。
fn bundled_ffmpeg_dirs() -> Vec<PathBuf> {
    let Ok(exe_path) = env::current_exe() else {
        return Vec::new();
    };
    let Some(base) = exe_path.parent() else {
        return Vec::new();
    };
    vec![
        base.join("ffmpeg"),
        // PyInstaller _internal 被作为资源映射到安装目录，CI 会把 ffmpeg 放进这里
        base.join("_internal").join("ffmpeg"),
        base.join("resources").join("ffmpeg"),
    ]
}

fn ffmpeg_bin_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "ffmpeg.exe"
    } else {
        "ffmpeg"
    }
}

// 命中随包目录时返回该目录，供 sidecar 写 FFMPEG_BIN_PATH
fn bundled_ffmpeg_bin_dir() -> Option<String> {
    bundled_ffmpeg_dirs()
        .into_iter()
        .find(|dir| dir.join(ffmpeg_bin_name()).is_file())
        .map(|dir| dir.to_string_lossy().to_string())
}

// 获取额外的二进制路径
fn get_additional_binary_paths() -> Vec<String> {
    // 随包目录排最前：安装目录是当前用户安装的、一定可写，优先于系统 PATH
    let mut paths: Vec<String> = bundled_ffmpeg_dirs()
        .into_iter()
        .map(|dir| dir.to_string_lossy().to_string())
        .collect();

    if cfg!(target_os = "windows") {
        paths.extend([
            "C:\\ffmpeg\\bin".to_string(),
            "C:\\Program Files\\ffmpeg\\bin".to_string(),
            "C:\\Program Files (x86)\\ffmpeg\\bin".to_string(),
            "C:\\tools\\ffmpeg\\bin".to_string(),
            "C:\\ProgramData\\chocolatey\\bin".to_string(),
        ]);
    } else if cfg!(target_os = "macos") {
        paths.extend([
            "/usr/local/bin".to_string(),
            "/opt/homebrew/bin".to_string(),
            "/usr/bin".to_string(),
            "/bin".to_string(),
            "/opt/local/bin".to_string(), // MacPorts
        ]);
    } else {
        paths.extend([
            "/usr/local/bin".to_string(),
            "/usr/bin".to_string(),
            "/bin".to_string(),
            "/snap/bin".to_string(),
            "/opt/bin".to_string(),
            "/usr/local/sbin".to_string(),
        ]);
    }
    paths
}

// 增强 PATH 环境变量
fn enhance_path_variable(current_path: &str, additional_paths: &[String]) -> String {
    let path_separator = if cfg!(target_os = "windows") { ";" } else { ":" };

    let mut paths: Vec<String> = additional_paths.to_vec();

    // 添加当前 PATH
    if !current_path.is_empty() {
        paths.push(current_path.to_string());
    }

    paths.join(path_separator)
}

// 检查 ffmpeg 可用性
fn check_ffmpeg_availability() {
    match detect_ffmpeg() {
        Some(path) if path == "ffmpeg" => println!("✓ FFmpeg is available in PATH"),
        Some(path) => println!("✓ Found FFmpeg at: {}", path),
        None => println!("✗ FFmpeg not found in PATH or common installation paths"),
    }
}

// ffmpeg 探测：PATH 优先，其次常见安装目录（Windows 免装 PATH 的绿色版常落在这里）
fn detect_ffmpeg() -> Option<String> {
    use std::process::Command;

    let mut probe = Command::new("ffmpeg");
    probe.arg("-version");
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        probe.creation_flags(CREATE_NO_WINDOW);
    }
    if probe
        .output()
        .map(|output| output.status.success())
        .unwrap_or(false)
    {
        return Some("ffmpeg".to_string());
    }

    for base_path in get_additional_binary_paths() {
        let candidate = if cfg!(target_os = "windows") {
            format!("{}\\ffmpeg.exe", base_path)
        } else {
            format!("{}/ffmpeg", base_path)
        };
        if Path::new(&candidate).exists() {
            return Some(candidate);
        }
    }
    None
}

// Tauri 命令：获取系统环境变量
#[tauri::command]
fn get_system_env_vars() -> HashMap<String, String> {
    env::vars().collect()
}

// Tauri 命令：查找可执行文件路径
#[tauri::command]
fn find_executable_path(executable_name: String) -> Option<String> {
    use std::process::Command;

    // 首先尝试直接执行
    if Command::new(&executable_name).arg("--version").output().is_ok() {
        return Some(executable_name);
    }

    // 使用 which/where 命令查找
    let which_cmd = if cfg!(target_os = "windows") { "where" } else { "which" };

    if let Ok(output) = Command::new(which_cmd).arg(&executable_name).output() {
        if output.status.success() {
            let path = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if !path.is_empty() {
                return Some(path);
            }
        }
    }

    // 在常见路径中搜索
    let common_paths = get_additional_binary_paths();
    for base_path in common_paths {
        let executable_path = if cfg!(target_os = "windows") {
            format!("{}\\{}.exe", base_path, executable_name)
        } else {
            format!("{}/{}", base_path, executable_name)
        };

        if std::path::Path::new(&executable_path).exists() {
            return Some(executable_path);
        }
    }

    None
}

// Tauri 命令：使用完整环境变量运行命令
#[tauri::command]
async fn run_command_with_env(
    program: String,
    args: Vec<String>
) -> Result<String, String> {
    use std::process::Command;

    let mut cmd = Command::new(&program);
    cmd.args(&args);

    // 设置所有环境变量
    for (key, value) in env::vars() {
        cmd.env(key, value);
    }

    // 增强 PATH
    let current_path = env::var("PATH").unwrap_or_default();
    let additional_paths = get_additional_binary_paths();
    let enhanced_path = enhance_path_variable(&current_path, &additional_paths);
    cmd.env("PATH", enhanced_path);

    match cmd.output() {
        Ok(output) => {
            if output.status.success() {
                Ok(String::from_utf8_lossy(&output.stdout).to_string())
            } else {
                Err(String::from_utf8_lossy(&output.stderr).to_string())
            }
        }
        Err(e) => Err(format!("Failed to execute {}: {}", program, e))
    }
}

// Tauri 命令：测试 ffmpeg 访问
#[tauri::command]
async fn test_ffmpeg_access() -> Result<String, String> {
    run_command_with_env("ffmpeg".to_string(), vec!["-version".to_string()]).await
}

// 启动后端 Sidecar：负责装环境变量、spawn、挂 stdout/stderr/terminated 监听并 emit 给前端。
// 第一次启动 + restart_backend_sidecar 都走这里，保持单一启动路径。
fn spawn_backend_sidecar(app_handle: &tauri::AppHandle, generation: u64) -> Result<CommandChild, String> {
    let exe_path = env::current_exe().map_err(|e| format!("无法获取可执行文件路径: {}", e))?;
    let sidecar_dir = exe_path
        .parent()
        .ok_or("无法获取可执行文件父目录")?
        .to_path_buf();

    // 收集所有系统环境变量并增强 PATH（含 ffmpeg 常见安装位置）
    let mut all_env_vars = HashMap::new();
    for (key, value) in env::vars() {
        all_env_vars.insert(key, value);
    }
    let current_path = all_env_vars.get("PATH").cloned().unwrap_or_default();
    let additional_paths = get_additional_binary_paths();
    let enhanced_path = enhance_path_variable(&current_path, &additional_paths);
    all_env_vars.insert("PATH".to_string(), enhanced_path);

    // 随包 FFmpeg 显式告诉后端：backend/ffmpeg_helper.py 优先读 FFMPEG_BIN_PATH。
    // 用户自己配了 FFMPEG_BIN_PATH 时不覆盖，保留既有自定义能力。
    let has_custom_ffmpeg = all_env_vars
        .get("FFMPEG_BIN_PATH")
        .map(|value| !value.trim().is_empty())
        .unwrap_or(false);
    if !has_custom_ffmpeg {
        if let Some(dir) = bundled_ffmpeg_bin_dir() {
            all_env_vars.insert("FFMPEG_BIN_PATH".to_string(), dir);
        }
    }

    let mut sidecar_command = app_handle
        .shell()
        .sidecar("PageboyBackend")
        .map_err(|e| format!("找不到 PageboyBackend sidecar: {}", e))?;
    for (key, value) in &all_env_vars {
        sidecar_command = sidecar_command.env(key, value);
    }

    let (mut rx, child) = sidecar_command
        .current_dir(sidecar_dir)
        .spawn()
        .map_err(|e| format!("spawn sidecar 失败: {}", e))?;

    // 异步监听 stdout / stderr / terminated 事件，转发到前端 webview
    let app_handle_for_listener = app_handle.clone();
    tauri::async_runtime::spawn(async move {
        while let Some(event) = rx.recv().await {
            // window 句柄每次重新取，允许窗口关闭重开
            let window = app_handle_for_listener.get_webview_window(MAIN_WINDOW);
            match event {
                CommandEvent::Stdout(line) => {
                    let output = String::from_utf8_lossy(&line).to_string();
                    println!("Backend stdout: {}", output);
                    if let Some(w) = window {
                        let _ = w.emit("backend-message", Some(output));
                    }
                }
                CommandEvent::Stderr(line) => {
                    let error = String::from_utf8_lossy(&line).to_string();
                    eprintln!("Backend stderr: {}", error);
                    if let Some(w) = window {
                        let _ = w.emit("backend-error", Some(error));
                    }
                }
                CommandEvent::Terminated(payload) => {
                    println!("Backend terminated with code: {:?}", payload.code);
                    if let Some(w) = window {
                        let _ = w.emit("backend-terminated", Some(payload.code));
                    }
                    // 托盘图标跟着变红：窗口可能已经收进托盘，用户靠图标判断服务死活。
                    // 重启时旧进程的 terminated 会晚到，只有当前代次才改图标。
                    if is_current_sidecar_generation(generation) {
                        update_tray_status(&app_handle_for_listener, TrayStatus::Error);
                    }
                    break;
                }
                _ => {
                    println!("Backend event: {:?}", event);
                }
            }
        }
    });

    Ok(child)
}

// spawn 并把句柄写回 state；两条启动路径（setup / 托盘重启）共用。
// 代次在这里推进，随后启动的 ready probe 只认自己这一代的结果。
fn start_backend_sidecar(app: &AppHandle) -> Result<(), String> {
    let generation = SIDECAR_GENERATION.fetch_add(1, Ordering::SeqCst) + 1;
    let child = spawn_backend_sidecar(app, generation)?;
    if let Some(state) = app.try_state::<SidecarHandle>() {
        let mut guard = state.0.lock().map_err(|e| format!("锁 sidecar state 失败: {}", e))?;
        *guard = Some(child);
    } else {
        app.manage(SidecarHandle(Mutex::new(Some(child))));
    }
    spawn_backend_ready_probe(app.clone(), generation);
    Ok(())
}

fn is_current_sidecar_generation(generation: u64) -> bool {
    SIDECAR_GENERATION.load(Ordering::SeqCst) == generation
}

fn restart_backend_impl(app: &AppHandle) -> Result<(), String> {
    // 0. 先告诉前端「我们要重启了」。前端可以借此忽略接下来 N 秒内的 backend-terminated
    //    事件——那是我们主动 kill 老 sidecar 的副作用，不是真异常。否则会出现：
    //    terminated 事件延迟到达 → 覆盖掉 'running' 状态 → 面板永远显示「已退出」。
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.emit("backend-restarting", ());
    }
    // 1. 停旧 sidecar（含进程树），2. 重新 spawn
    stop_backend_sidecar(app);
    update_tray_status(app, TrayStatus::Starting);
    start_backend_sidecar(app)?;
    // 3. emit 一个事件让前端知道已重启
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.emit("backend-restarted", ());
    }
    Ok(())
}

// 重启 sidecar：杀旧 child，spawn 新 child，回写到 state。
#[tauri::command]
fn restart_backend_sidecar(app: AppHandle) -> Result<(), String> {
    restart_backend_impl(&app)
}

fn backend_port() -> u16 {
    env::var("BACKEND_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(BACKEND_DEFAULT_PORT)
}

// 后端就绪探测：异步轮询 GET /api/sys_check，要求 HTTP 200 才算就绪。
//
// 旧实现只做 TcpStream::connect_timeout——但端口被另一个孤儿 sidecar 占着时也会
// 连得通，导致 emit('backend-ready') 误判：前端进入主界面，但真正的新 sidecar
// 没 bind 上立刻就死，banner 永远停在「后端进程已退出」。
//
// 真发一个 HTTP 请求拿 200 才算「这是我们的后端在响应」。
fn spawn_backend_ready_probe(app: tauri::AppHandle, generation: u64) {
    let port = backend_port();
    let addr: SocketAddr = format!("127.0.0.1:{}", port).parse().expect("invalid backend addr");
    let timeout = Duration::from_secs(BACKEND_STARTUP_TIMEOUT_SECS);

    std::thread::spawn(move || {
        let start = Instant::now();
        let probe_interval = Duration::from_millis(500);
        loop {
            // 重启后旧的 probe 线程可能还在跑，代次不匹配就直接退出，避免用旧结果覆盖新状态
            if !is_current_sidecar_generation(generation) {
                return;
            }
            if probe_sys_check(&addr) {
                update_tray_status(&app, TrayStatus::Running);
                if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
                    let _ = window.emit("backend-ready", port);
                    println!("Backend ready on port {} after {:?}", port, start.elapsed());
                }
                return;
            }
            if start.elapsed() >= timeout {
                if !is_current_sidecar_generation(generation) {
                    return;
                }
                update_tray_status(&app, TrayStatus::Error);
                if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
                    let payload = format!(
                        "后端在 {}s 内 /api/sys_check 未返回 200，疑似启动失败或端口 {} 被其他进程占用",
                        timeout.as_secs(),
                        port
                    );
                    let _ = window.emit("backend-startup-timeout", payload);
                    eprintln!(
                        "Backend startup timeout: /api/sys_check did not return 200 on 127.0.0.1:{} after {:?}",
                        port,
                        start.elapsed()
                    );
                }
                return;
            }
            std::thread::sleep(probe_interval);
        }
    });
}

// 极简 HTTP/1.0 GET /api/sys_check —— 用 std::net 手写避免引 reqwest/ureq 的重依赖。
// 任何错都视为「还没就绪」，下次 tick 再试。
fn probe_sys_check(addr: &SocketAddr) -> bool {
    let connect_timeout = Duration::from_millis(800);
    let rw_timeout = Duration::from_millis(1500);
    let mut stream = match TcpStream::connect_timeout(addr, connect_timeout) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(rw_timeout));
    let _ = stream.set_write_timeout(Some(rw_timeout));
    // HTTP/1.0 + Connection: close 让服务端发完响应就关，免去 chunked / keep-alive 解析
    let req = format!(
        "GET /api/sys_check HTTP/1.0\r\nHost: 127.0.0.1:{}\r\nConnection: close\r\n\r\n",
        addr.port()
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    // 只要 status line，64 字节够了
    let mut buf = [0u8; 64];
    let n = match stream.read(&mut buf) {
        Ok(n) => n,
        Err(_) => return false,
    };
    let head = std::str::from_utf8(&buf[..n]).unwrap_or("");
    // 兼容 HTTP/1.0 / 1.1 起始行
    head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
}

// ---------------- 日志 ----------------

// 后端日志位置：sidecar 的 current_dir 被设成可执行文件目录，
// app/utils/logger.py 里写的是相对路径 logs/app.log，所以这里是同一个坐标。
fn backend_log_paths() -> (PathBuf, PathBuf) {
    let base = env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_default();
    let log_dir = base.join("logs");
    (log_dir.join("app.log"), log_dir)
}

fn reveal_path(path: &Path) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    let mut command = {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let mut cmd = std::process::Command::new("cmd");
        // 第一个空参数是 explorer 的窗口标题占位，缺了会把路径当标题
        cmd.arg("/C").arg("start").arg("").arg(path);
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd
    };

    #[cfg(target_os = "macos")]
    let mut command = {
        let mut cmd = std::process::Command::new("open");
        cmd.arg(path);
        cmd
    };

    #[cfg(all(unix, not(target_os = "macos")))]
    let mut command = {
        let mut cmd = std::process::Command::new("xdg-open");
        cmd.arg(path);
        cmd
    };

    command
        .spawn()
        .map(|_| ())
        .map_err(|e| format!("无法打开日志文件（{}）：{}", path.display(), e))
}

// 打开后端日志：优先用系统默认程序打开 app.log；文件不存在就退到 logs 目录；
// 目录都没有时把主窗口叫出来并让前端打开内置日志面板。
#[tauri::command]
fn open_backend_log(app: AppHandle) -> Result<String, String> {
    let (log_file, log_dir) = backend_log_paths();
    if log_file.exists() {
        reveal_path(&log_file)?;
        return Ok(log_file.display().to_string());
    }
    if log_dir.exists() {
        reveal_path(&log_dir)?;
        return Ok(log_dir.display().to_string());
    }

    show_main_window(&app);
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.emit("tray-open-logs", ());
    }
    Err(format!("未找到后端日志文件：{}", log_file.display()))
}

// 打开安装目录：FFmpeg 缺失时前端引导用户把 ffmpeg.exe 放进 <安装目录>\ffmpeg。
#[tauri::command]
fn open_install_directory() -> Result<String, String> {
    let exe_path = env::current_exe().map_err(|e| format!("无法获取可执行文件路径：{}", e))?;
    let dir = exe_path
        .parent()
        .ok_or_else(|| "无法获取安装目录".to_string())?
        .to_path_buf();
    reveal_path(&dir)?;
    Ok(dir.display().to_string())
}

// 导出完成后的「打开所在文件夹」：资源管理器定位并选中该文件（目录则直接打开目录）。
// 走 explorer.exe，不依赖 shell 插件对本地路径的 scope 限制。
#[tauri::command]
fn reveal_in_explorer(path: String) -> Result<(), String> {
    let p = PathBuf::from(&path);
    if !p.exists() {
        return Err(format!("文件不存在：{}", path));
    }
    reveal_path_with_select(&p)
}

#[cfg(target_os = "windows")]
fn reveal_path_with_select(p: &Path) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let mut cmd = std::process::Command::new("explorer.exe");
    if p.is_file() {
        // /select,"<path>"：带空格的路径交给 explorer 自己解析
        cmd.arg(format!("/select,{}", p.display()));
    } else {
        cmd.arg(p);
    }
    cmd.creation_flags(CREATE_NO_WINDOW);
    if cmd.spawn().is_ok() {
        return Ok(());
    }
    // /select 偶发在个别系统解析失败，失败时退回直接打开所在目录
    let parent = p
        .parent()
        .map(|d| d.to_path_buf())
        .unwrap_or_else(|| p.to_path_buf());
    reveal_path(&parent)
}

#[cfg(not(target_os = "windows"))]
fn reveal_path_with_select(p: &Path) -> Result<(), String> {
    let target = if p.is_file() {
        p.parent()
            .map(|d| d.to_path_buf())
            .unwrap_or_else(|| p.to_path_buf())
    } else {
        p.to_path_buf()
    };
    reveal_path(&target)
}

// 导出完成后的「打开文件」：用系统默认关联程序打开（docx → Word / md → 默认编辑器 / png → 看图）。
#[tauri::command]
fn open_exported_file(path: String) -> Result<(), String> {
    let p = PathBuf::from(&path);
    if !p.exists() {
        return Err(format!("文件不存在：{}", path));
    }
    reveal_path(&p)
}

// ---------------- 启动告警（横幅） ----------------

// 统一告警结构：前端 StartupBanner 按 kind 渲染标题/详情，并提供「打开日志 / 重试」。
// 兼容旧字段（path_has_non_ascii 等）：老版本前端仍能按安装路径问题展示。
#[derive(Serialize, Clone)]
struct StartupWarning {
    kind: String,
    title: String,
    detail: String,
    exe_path: String,
    path_has_non_ascii: bool,
    path_has_space: bool,
    parent_writable: bool,
    port: u16,
    log_path: String,
    webview2_available: bool,
    webview2_version: Option<String>,
}

// 延后 1.5s 再 emit：setup 阶段窗口已存在但 React 还没挂上 listener，早发会丢。
fn emit_startup_warning(app: &AppHandle, warning: StartupWarning) {
    let app_handle = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_millis(1500));
        if let Some(window) = app_handle.get_webview_window(MAIN_WINDOW) {
            let _ = window.emit("backend-warning", &warning);
        }
    });
}

// WebView2 运行时检测（Windows 专用）：Tauri 依赖 Edge WebView2，缺失时窗口根本起不来。
// 这里按安装目录探测，结果同时给前端横幅和 check_backend_environment 使用。
#[derive(Serialize, Clone)]
struct Webview2Status {
    available: bool,
    version: Option<String>,
}

fn detect_webview2() -> Webview2Status {
    if !cfg!(target_os = "windows") {
        return Webview2Status {
            available: true,
            version: None,
        };
    }
    let roots = [
        r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application",
        r"C:\Program Files\Microsoft\EdgeWebView\Application",
    ];
    for root in roots.iter() {
        if let Ok(entries) = std::fs::read_dir(root) {
            for entry in entries.flatten() {
                if entry.path().join("msedgewebview2.exe").is_file() {
                    return Webview2Status {
                        available: true,
                        version: Some(entry.file_name().to_string_lossy().to_string()),
                    };
                }
            }
        }
    }
    Webview2Status {
        available: false,
        version: None,
    }
}

// 端口占用者：Windows 下用 netstat 找监听 8483 的 PID，再用 tasklist 取进程名。
// 非 Windows 返回 None（macOS/Linux 由用户自行处理，避免误杀）。
fn port_occupant(port: u16) -> Option<(u32, String)> {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;

        let output = std::process::Command::new("netstat")
            .args(["-ano", "-p", "TCP"])
            .creation_flags(CREATE_NO_WINDOW)
            .output()
            .ok()?;
        let text = String::from_utf8_lossy(&output.stdout);
        let needle = format!(":{}", port);
        let mut pid: Option<u32> = None;
        for line in text.lines() {
            let cols: Vec<&str> = line.split_whitespace().collect();
            if cols.len() < 5 {
                continue;
            }
            // cols: Proto 本地地址 外部地址 状态 PID
            if cols[1].ends_with(&needle) && cols[3].eq_ignore_ascii_case("LISTENING") {
                if let Ok(value) = cols[4].parse::<u32>() {
                    pid = Some(value);
                    break;
                }
            }
        }
        let pid = pid?;

        let list = std::process::Command::new("tasklist")
            .args(["/FI", &format!("PID eq {}", pid), "/FO", "CSV", "/NH"])
            .creation_flags(CREATE_NO_WINDOW)
            .output()
            .ok()
            .map(|out| String::from_utf8_lossy(&out.stdout).to_string())
            .unwrap_or_default();
        // CSV 形如 "PageboyBackend.exe","1234","Console","1","123,456 K"
        let name = list
            .lines()
            .next()
            .map(|line| {
                line.trim()
                    .trim_start_matches('"')
                    .split("\",\"")
                    .next()
                    .unwrap_or("")
                    .to_string()
            })
            .unwrap_or_default();
        Some((pid, name))
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = port;
        None
    }
}

// 只在「占用者确实是书童后端」时才结束进程：上次崩溃/强杀留下的孤儿 sidecar
// 会一直占着 8483，导致新实例永远 bind 失败（用户看到的就是「上次没关干净，这次起不来」）。
fn kill_pid(pid: u32) -> bool {
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        return std::process::Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW)
            .output()
            .map(|out| out.status.success())
            .unwrap_or(false);
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = pid;
        false
    }
}

// 退出前先告诉后端「我是正常关闭」：否则 taskkill 强杀会留下会话标记，
// 下次启动被 safe_mode 误判成「上次崩溃」，自动降级成 CPU + tiny。
fn notify_backend_shutdown(port: u16) {
    let Ok(addr) = format!("127.0.0.1:{}", port).parse::<SocketAddr>() else {
        return;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return;
    };
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let req = format!(
        "POST /api/system_capabilities/session_end HTTP/1.0\r\nHost: 127.0.0.1:{}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        addr.port()
    );
    if stream.write_all(req.as_bytes()).is_ok() {
        let mut buf = [0u8; 32];
        let _ = stream.read(&mut buf);
    }
}

// ---------------- 环境诊断 ----------------

#[derive(Serialize, Clone)]
struct BackendEnvCheck {
    exe_path: String,
    path_has_non_ascii: bool,
    path_has_space: bool,
    parent_writable: bool,
    port: u16,
    port_in_use: bool,
    ffmpeg_available: bool,
    ffmpeg_path: Option<String>,
    log_path: String,
    platform: String,
    // WebView2 缺失时窗口起不来，必须能把这条原因告诉用户
    webview2_available: bool,
    webview2_version: Option<String>,
}

// 启动失败时前端拿这份体检结果翻译成人话：路径含中文 / 端口被占 / 缺 FFmpeg / 目录不可写
#[tauri::command]
fn check_backend_environment() -> BackendEnvCheck {
    let exe_path = env::current_exe().unwrap_or_default();
    let diag = analyze_install_path(&exe_path);
    let port = backend_port();
    let ffmpeg = detect_ffmpeg();
    let (log_file, _) = backend_log_paths();
    let webview2 = detect_webview2();

    BackendEnvCheck {
        exe_path: diag.exe_path,
        path_has_non_ascii: diag.path_has_non_ascii,
        path_has_space: diag.path_has_space,
        parent_writable: diag.parent_writable,
        port,
        // 端口占用判定：绑不上就说明有人（可能是上次残留的 sidecar）占着
        port_in_use: TcpListener::bind(("127.0.0.1", port)).is_err(),
        ffmpeg_available: ffmpeg.is_some(),
        ffmpeg_path: ffmpeg,
        log_path: log_file.display().to_string(),
        platform: std::env::consts::OS.to_string(),
        webview2_available: webview2.available,
        webview2_version: webview2.version,
    }
}

// 安装路径诊断：PyInstaller 在含非 ASCII / 空格的路径下加载 _internal/* 经常炸；
// 父目录不可写时模型 / 配置 / 日志也无法落盘
#[derive(Serialize, Clone)]
struct InstallPathDiagnostics {
    exe_path: String,
    path_has_non_ascii: bool,
    path_has_space: bool,
    parent_writable: bool,
    platform: String,
}

fn analyze_install_path(exe_path: &Path) -> InstallPathDiagnostics {
    let path_str = exe_path.to_string_lossy().to_string();
    // 不在 ASCII 范围内的字符（中文 / 日文 / 西里尔等都会命中 PyInstaller 路径解析坑）
    let has_non_ascii = path_str.chars().any(|c| !c.is_ascii());
    // 空格本身在 Windows shell 引号场景偶尔出问题，且 macOS path 里也偶尔触发 sidecar 启动失败
    let has_space = path_str.contains(' ');
    // 父目录可写：PyInstaller 解压 _internal/、写日志、写配置都需要这个
    let parent = exe_path.parent();
    let parent_writable = parent
        .and_then(|p| {
            let probe = p.join(".pageboy_write_probe");
            match std::fs::write(&probe, b"x") {
                Ok(_) => {
                    let _ = std::fs::remove_file(&probe);
                    Some(true)
                }
                Err(_) => Some(false),
            }
        })
        .unwrap_or(false);

    InstallPathDiagnostics {
        exe_path: path_str,
        path_has_non_ascii: has_non_ascii,
        path_has_space: has_space,
        parent_writable,
        platform: std::env::consts::OS.to_string(),
    }
}

// Tauri 命令：让前端按需重新查询诊断结果（比如用户卸载到新目录后重启）
#[tauri::command]
fn get_install_path_diagnostics() -> InstallPathDiagnostics {
    let exe_path = env::current_exe().unwrap_or_default();
    analyze_install_path(&exe_path)
}

// ---------------- 开机自启 ----------------

// 默认关闭：只有用户在「设置 → 桌面端」里打开后才会写系统启动项。
#[tauri::command]
fn get_autostart_enabled(app: AppHandle) -> Result<bool, String> {
    app.autolaunch()
        .is_enabled()
        .map_err(|e| format!("读取开机自启状态失败：{}", e))
}

#[tauri::command]
fn set_autostart_enabled(app: AppHandle, enabled: bool) -> Result<(), String> {
    let manager = app.autolaunch();
    let result = if enabled {
        manager.enable()
    } else {
        manager.disable()
    };
    result.map_err(|e| {
        format!(
            "{}开机自启失败：{}（不会申请管理员权限，也不会创建系统服务）",
            if enabled { "开启" } else { "关闭" },
            e
        )
    })
}

// 可选：添加一个函数来动态更新 sidecar 的环境变量
#[tauri::command]
async fn update_sidecar_environment(
    app_handle: tauri::AppHandle,
    additional_env_vars: HashMap<String, String>
) -> Result<(), String> {
    // 这个函数可以用来在运行时更新环境变量
    // 注意：这需要重启 sidecar 才能生效

    for (key, value) in additional_env_vars {
        env::set_var(key, value);
    }

    Ok(())
}
