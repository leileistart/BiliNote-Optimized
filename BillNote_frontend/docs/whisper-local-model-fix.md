# 已有 Whisper 模型，怎么让 BiliNote 用上（不用重新下载）

> 适用情况：你已经把 `whisper-base`、`whisper-large-v3-turbo` 这类模型文件夹下载好了
> （例如放在 `D:\BiliNote\backend\models\whisper`），但软件「设置 → 部署监控」里
> 仍然显示「未下载 / 首次转写会触发下载」。
>
> 这份说明面向不写代码的用户，按顺序做即可，不需要命令行。

---

## 一、先说结论：软件到底在哪找模型

安装版（双击安装包装出来的那种）**默认只在一个用户目录里找**：

```
C:\Users\<你的 Windows 用户名>\AppData\Roaming\BiliNote\models\whisper
```

`D:\BiliNote\backend\models\whisper` 是「源码 / Docker 运行」时的目录，安装版原来不会去看它，
所以你把模型放对了、放得也很完整，软件依然认为「没有模型」。

此外还有两个容易被忽略的点：

- **文件夹名字**：软件原生认得的是 `models--Systran--faster-whisper-base/snapshots/<一串字符>/` 这种
  HuggingFace 缓存结构；你手里的 `whisper-base` 直接放进去，老版本认不出来。
- **「模型大小」要和文件夹对应**：监控页显示 `tiny`，软件就只找 `tiny`；你放的是 `base`，
  自然显示「未下载」。
- 还有一个老版本的问题：无论你在设置里选哪个模型大小，实际转写固定使用 `base`
  （环境变量把选择盖掉了）。这个也已经在下面的新版本里修好了。

---

## 二、最快的修法（推荐，3 步）

**前提**：升级到包含「本地模型目录」修复的版本（设置页会多出一个「本地模型目录」卡片）。

1. 打开 BiliNote → 左下角 **设置** → **音频转写配置**。
2. 找到 **本地模型目录** 卡片，在输入框里填你放模型的那个目录（模型文件夹的**上一级**）：

   ```
   D:\BiliNote\backend\models\whisper
   ```

   然后点 **保存并扫描**。
3. 看卡片下面的 **检测到的模型**：
   - 出现 `base`、`large-v3-turbo` 并且是绿色的 **已就绪** → 成功；
   - 然后回到上方 **Whisper 模型大小**，按你实际有的模型选：
     有 `whisper-base` 就选 `base`，有 `whisper-large-v3-turbo` 就选 `large-v3-turbo`；
   - 点 **保存配置**。
4. 回到 **设置 → 部署监控**，「本地下载」应该变成 **已就绪**，并且能看到
   「模型目录」「检查路径」「检测到的本地模型」三行信息（列出软件真正检查了哪些文件夹）。

之后转写不会再下载模型。想换回官方目录，把输入框清空再点「保存并扫描」即可。

> 模型文件夹可以保持原来的名字：`whisper-base`、`whisper-large-v3-turbo`、
> `faster-whisper-large-v3-turbo-ct2`、`models--Systran--faster-whisper-base` 都能自动识别；
> 不常见的名字（例如你微调过的 `my-finetune`）会原样当成一个可选模型列出来。

---

## 三、暂时不升级版本怎么办（只求监控页别再报错）

老版本没有任何「指定目录」的入口，只能走它的默认目录：

1. 打开「此电脑」，在地址栏粘贴下面这行并回车（把 `<用户名>` 换成你的 Windows 用户名）：

   ```
   %APPDATA%\BiliNote\models\whisper
   ```

   如果没有 `whisper` 文件夹，就在 `BiliNote\models` 里新建一个，名字必须叫 `whisper`。
2. 把 `D:\BiliNote\backend\models\whisper` 里的 `whisper-base`、`whisper-large-v3-turbo`
   两个文件夹**整体复制**进去（保留原来的文件夹名）。
3. 重启 BiliNote，再打开「设置 → 部署监控」。

⚠️ 说明：老版本这样只能让监控页显示成已下载，**首次转写仍然会尝试联网下载**，
因为它加载模型时只认 HuggingFace 的缓存结构。所以：
- 想彻底不下载 → 用第二节的新版本；
- 不想升级、也不想下载 → 在「音频转写配置」里把引擎换成 **Groq / 必剪 / 快手** 这类在线引擎（无需模型）。

---

## 四、怎么确认真的成功了

1. **设置 → 音频转写配置 → 本地模型目录**：`检测到的模型` 里目标模型是 **已就绪**。
2. **设置 → 部署监控 → Whisper 模型**：
   - 「模型目录」= 你填写的目录；
   - 「本地命中」= 该模型实际的完整路径（例如 `...\whisper-base`）；
   - 「本地下载」= **已就绪**。
3. 回到收件箱，随便找一个短视频生成一次笔记，观察 `设置 → 部署监控` 里不再出现「未下载」。

---

## 五、常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| 扫描后提示「没找到含 model.bin 的模型」 | 每个模型文件夹里必须有 `model.bin`（通常还有 `config.json`、`tokenizer.json`、`vocabulary.txt`）。只下载了半截、或只解压了外层压缩包都会缺它 |
| 模型显示「缺 model.bin」 | 同上：把完整的模型文件放进去；`model.bin` 一般在模型文件夹最外层，不在 `snapshots` 之外的多层目录里 |
| 状态是「已就绪」，但保存后还是提示要下载 | 「Whisper 模型大小」选的档位和本地模型不一致（目录是 `whisper-base` 却选了 `tiny`），改成 `base` 后再保存 |
| 我填的是某个模型文件夹本身 | 也可以：直接把「本地模型目录」指到 `...\whisper\whisper-base` 同样能识别 |
| 换了目录后仍显示旧状态 | 点该卡片的 **重新扫描**，或重启一次 BiliNote（扫描结果有 5 秒缓存） |
| 想把模型放到别的盘 | 完全支持：把「本地模型目录」指到任意盘符的目录即可，例如 `E:\AI\whisper-models` |

---

## 六、给维护者：这次修复改了哪些地方

- `backend/app/transcriber/whisper_local_models.py`（新增）：可配置本地模型目录、
  自动追加安装目录下 `models\whisper` / `backend\models\whisper` 候选、目录名归一化、
  `model.bin` 完整性判定、`model.bin` 在 `snapshots\<hash>` 里的 HF 缓存布局也识别。
- `backend/app/transcriber/whisper_models.py`：`resolve()` 增加「本地已就绪模型优先」，
  命中本地目录时直接把路径交给 faster-whisper（`os.path.isdir` 分支），因此不再下载；
  下拉列表自动包含本地检测到的自定义模型名。
- `backend/app/routers/config.py`：新增 `GET/POST /api/whisper_local_models`；
  下载前判定与 HF 缓存检查改用生效目录；`/api/deploy_status` 返回 `model_dir`、`search_dirs`、
  `local_models`、`resolved_path`。
- `backend/app/transcriber/whisper.py`、`backend/main.py`：加载/下载使用生效目录；启动时扫描并打日志。
- `backend/app/services/note.py`、`backend/app/transcriber/transcriber_provider.py`：
  把设置页保存的 `whisper_model_size` 真正传给转写器（此前被环境变量/默认 `base` 覆盖）。
- 前端 `BillNote_frontend/src/pages/SettingPage/transcriber.tsx`、`Monitor.tsx` 及对应 services：
  「本地模型目录」设置卡片 + 部署监控展示检查路径与检测结果。
