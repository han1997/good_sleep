# good_sleep 现有功能说明文档

> 基于 2026-12-19 仓库源码通读整理。覆盖录音端、分析内核、报告/回放、NAS 守护服务、对比与部署脚本。  
> 以**当前代码实际行为**为准；与 README 不一致的地方在第 11 节单独列出。

## 1. 项目定位与边界

`good_sleep` 是一套自用的「夜间声音记录 + 候选事件整理」工具，链路为：

**旧安卓手机整夜录音 → 上传/拉取到电脑或 NAS → Python 分析 → 可回放的事件时间线与多晚对比。**

核心边界：

- 只做声音记录、事件候选整理和回听辅助，**不做医疗诊断，也不输出 AHI**。
- 事件分类、疑似呼吸间隙均为启发式规则（阈值在 `analyze/sleepaudio/config.py`），不是数据驱动模型。
- 分析、报告、回放全部本地运行，无云端上传。

## 2. 总体架构

```
┌────────────────────────── Android 手机（recorder/） ──────────────────────────┐
│ MainActivity                                                                  │
│   ├─ 开始前：2.5s 麦克风环境电平探针、权限/电池优化                           │
│   ├─ 启动 RecorderService（前台服务，10s 倒计时后开录）                       │
│   │      ├─ AudioRecord：16 kHz / 单声道 / PCM16                              │
│   │      ├─ WavWriter：part-000.wav, part-001.wav ...（到点且安静时切段）     │
│   │      ├─ level.csv（每秒 rms/peak/silent）                                 │
│   │      ├─ SessionMeta → segments.jsonl / meta.json                          │
│   │      └─ Uploader → WebDavClient → 飞牛 NAS WebDAV（边录边传，字节校验）   │
│   ├─ “分析这一晚”：NightAnalyzer（Chaquopy 内置 Python）                     │
│   │      └─ analyze/app_analyze.py → sleepaudio 增量分析 → report/           │
│   └─ “看报告”：ReportActivity + LocalServer（127.0.0.1，Range + 实时增益）    │
└───────────────────────────────────────────────────────────────────────────────┘
                                   │ WiFi / USB
                                   ▼
┌──────────────────────── NAS / 电脑（analyze/） ───────────────────────────────┐
│ sleepaudio watch --dir /data --interval 20 --serve 8099                      │
│   ├─ 轮询 session-* 目录，仅纳入已写完的 part-*.wav（wav_complete）          │
│   ├─ 增量状态 analysis-state.npz / .json（逐段特征合并到统一时间线）         │
│   ├─ 重新生成 report/：report.html、listen.html、events.csv、summary.*、clips│
│   ├─ HTTP 8099：/index.html、/session-*/report/*、/session-*/listen/*（增益流）│
│   └─ --keep-days 清理过期已结束会话的 part-*.wav（保留报告）                  │
│ 本地工具：analyze（批量）、synth（合成夜）、pull（adb 拉取）、compare（多晚） │
└───────────────────────────────────────────────────────────────────────────────┘
```

## 3. 目录与模块职责

| 路径 | 职责 |
|---|---|
| `recorder/` | Android App（Java，`net.goodsleep.recorder`，minSdk 26 / targetSdk 35，arm64-v8a） |
| `recorder/app/src/main/java/net/goodsleep/recorder/MainActivity.java` | 主界面、权限、麦克风探针、开始/停止、手机端分析入口、WebDAV 配置与连接测试 |
| `.../RecorderService.java` | 前台的整夜录音服务：音源选择、分段、静音切段、每秒电平、元数据、触发上传与收尾清理 |
| `.../WavWriter.java` | 写入 44 字节标准 WAV 头 + PCM16 数据的单段写入器 |
| `.../SessionMeta.java` | 生成 `segments.jsonl` 与 `meta.json`（运行中 `partial=true`，结束后 `partial=false`） |
| `.../Uploader.java` / `WebDavClient.java` | WebDAV 后台上传队列、重试、远端字节校验；原始 Socket 实现的 PROPFIND/MKCOL/PUT |
| `.../Prefs.java` | SharedPreferences 保存 WebDAV 地址/账号/密码、自动上传、上传后删本地、分段秒数 |
| `.../NightAnalyzer.java` | 通过 Chaquopy 调 `app_analyze.run(sessionDir, reportDir)`，解析返回 JSON |
| `.../ReportActivity.java` / `LocalServer.java` | WebView 展示本地报告；127.0.0.1 只读 HTTP 服务，支持 Range 与 `/listen/` 实时增益流 |
| `analyze/app_analyze.py` | 手机端分析入口：用与 NAS 相同的增量路径分析一个会话目录并写报告 |
| `analyze/sleepaudio/` | 分析器核心包（见下表） |
| `analyze/tools/` | `deploy_nas.py`（SFTP 上传代码 + 远端 docker compose 重建）、`nas_ssh.py`（SSH 执行命令） |
| `analyze/Dockerfile` / `compose.yaml` / `wheels/` | NAS 容器构建与编排，离线 numpy wheel |
| `prototype/` | 纯静态 UI 设计原型（`index/app/listen/nas/report.html` + `proto.css/js`），不参与运行 |
| 根目录 `summary.json` / `summary.md` / `events.csv` | `synth` 合成夜的分析产物示例（200 秒合成音频） |

### `analyze/sleepaudio/` 模块

| 模块 | 功能 |
|---|---|
| `config.py` | `Config` dataclass：所有阈值、片段数量、增益参数；`from_json` 校验未知键 |
| `cli.py` / `__main__.py` | CLI 子命令 `analyze` / `synth` / `pull` / `watch` / `compare` |
| `audio.py` | 音频读取：PCM WAV 原生 `wave` 解码；非 WAV 走 ffmpeg；切片、峰值归一化、时长探测 |
| `features.py` | 25 ms 帧 / 10 ms 步长的向量化声学特征；局部底噪曲线 |
| `events.py` | 触发、事件切分、事件级能量加权特征、分类、置信度、episode 合并、疑似间隙、批量 `analyze()` |
| `incremental.py` | 增量状态 `State`、`add_part`、`build_result`、`wav_complete`、`session_meta` |
| `report.py` | 片段挑选/导出、`events.csv`、`summary.json`、`summary.md`、`report.html` |
| `listen.py` | `listen.html` 整夜回放页（分段连续播放、事件跳转、增益选择） |
| `watch.py` | NAS/目录监听：增量分析、报告重建、清理、HTTP 服务与 `index.html` |
| `compare.py` | 多晚 `summary.json` 汇总成 `compare.md` / `compare.html` |
| `synth.py` | 生成确定性的合成演示夜（鼾声/梦话/咳嗽/安静间隙） |
| `view.py` | 报告/回放/index 共用的展示派生数据（墙上时间、时间线分箱、底噪判读等） |
| `theme.py` | 各页面共用的深色主题 CSS 变量、组件样式、主题切换脚本 |

## 4. 录音端（Android App）

### 4.1 主界面与操作流（MainActivity）

- 界面元素：状态、计时、电平信息；「开始录音 / 停止并保存」「分析这一晚 / 看报告」；放置检查项；电池优化按钮；WebDAV 地址/用户名/密码、`录音时自动上传`、`上传成功后删本地`、「保存并测试连接」；当前会话目录与最近写入文件。
- 权限：`RECORD_AUDIO`，Android 13+ 额外申请 `POST_NOTIFICATIONS`；Manifest 还声明麦克风前台服务、WAKE_LOCK、INTERNET、请求忽略电池优化；`usesCleartextTraffic=true` 以支持局域网 HTTP WebDAV。
- 点击「开始录音」：
  1. 保存 WebDAV 配置；
  2. `probeMic()` 在后台采样约 2.5 秒估算环境电平：`< -78 dBFS` 提示麦克风孔可能被挡/贴床，`> -40 dBFS` 提示偏吵，否则正常；同时显示实际音源；
  3. 启动 `RecorderService` 前台服务，服务先倒计时 10 秒（`START_DELAY_MS`），期间可锁屏，倒计时结束后才打开麦克风并创建会话目录，避免放置/操作噪声进入录音。
- 支持 Intent 深链：`analyze_dir` 触发分析指定目录，`session_dir` 打开指定会话报告。
- 手机端分析完成后显示摘要（耗时、鼾声分钟/段数、梦话数、短促声数、间隙数、底噪），「看报告」进入 `ReportActivity`。

### 4.2 录音服务（RecorderService）

- 前台服务 + `PARTIAL_WAKE_LOCK` + 低重要性常驻通知（每约 15 秒更新已录时长、当前 dBFS、上传状态）。
- **音源优先级**：`UNPROCESSED` → `VOICE_RECOGNITION` → `MIC`，依次尝试能成功初始化的第一个；实际音源写入 `meta.json` 的 `audio_source` 并显示在界面（非 UNPROCESSED 时会提示“有降噪，可能吃掉呼噜”）。
- **录音参数**：`16000 Hz`、单声道、`PCM16`。
- **会话目录**：`getExternalFilesDir(null)/nights/session-yyyyMMdd-HHmmss/`。
- **分段逻辑**：
  - 读取 `Prefs.segmentSeconds`，运行下限 `Math.max(30, pref)`（见第 11 节差异）；
  - 每完成 1 秒统计一次 `level.csv`，并计算 `secondQuiet = db < -55.0`；
  - 到达段长 `segmentSeconds` 后，若当前处于安静秒（或已超时 15 秒）则切段：关闭当前 WAV、写入段记录、把该段加入上传队列、推进 `segments.jsonl/meta.json`（`partial=true`），创建下一段 `part-NNN.wav`；
  - 切段在安静时刻进行，避免把一次鼾声切断（超时后强制切段仍可能截断）。
- **每秒电平**：`level.csv` 表头 `t_s,rms_db,peak_db,silent`，其中 `silent = (secondPeak == 0)`；逐行 flush。
- **静音统计**：`segmentSilent++` 在“本次 `AudioRecord.read` 的整块样本全为 0”时递增，最终累加到 `meta.json` 的 `silent_s`（注意：命名是秒，实际粒度是读取块）。
- **停止/异常收尾**：
  1. 关闭 WAV，记录最后一段；
  2. 把 `segments.jsonl`、`meta.json`、`level.csv` 逐字节上传；
  3. `uploader.shutdown()`（最多等 120 秒清空队列）；
  4. 若开启「上传成功后删本地」且 `verifySession()` 返回真（无失败且 3 个元数据文件远端字节数全部一致），删除会话目录下所有文件并删除目录，状态显示“本地已清空”；否则保留本地并显示原因。

### 4.3 数据产物（录音端）

```
nights/session-YYYYMMDD-HHMMSS/
  part-000.wav ...    16 kHz 单声道 PCM16，按安静时刻切段
  level.csv           每秒 t_s,rms_db,peak_db,silent
  segments.jsonl      每段一行：file,start_ms,frames,complete,silent_s
  meta.json           app/device/android_sdk/start_epoch_ms/start_iso/partial/end_epoch_ms/
                      duration_s/sample_rate/channels/audio_source/battery_start/battery_end/
                      frames/silent_s/error
  report/             手机端分析后生成（report.html、listen.html、events.csv、summary.json、
                      summary.md、clips/），NAS 分析后位于 NAS 数据目录对应会话下
```

### 4.4 WebDAV 上传（Uploader + WebDavClient）

- 录音开始前若配置了 `upload && url`，启动后台上传线程；每个分段切出后 `enqueue`。
- 启动时 `ensureParents` 逐级 `MKCOL` 创建 `/<session>/`，已存在（405/301）视为成功。
- 每个文件最多尝试 4 次，退避 `2s × 尝试次数`；HTTP 2xx 视为成功。
- 成功后若开启「删本地」：`PROPFIND Depth:0` 读取 `getcontentlength`，最多 3 次比对远端字节数与本地一致才删除该分段；不一致保留本地并提示。
- 停止录音时额外 `uploadMeta` 上传 `segments.jsonl`、`meta.json`、`level.csv`（`PUT` 字节）。
- `WebDavClient` 用原始 `Socket` 手写 HTTP/1.1（支持 http/https、Basic Auth、`Connection: close`），实现 `PROPFIND`、`MKCOL`、`PUT`（带进度回调和字节/文件体）、响应 chunked 解析。
- `Prefs` 把 WebDAV 账号密码明文存入应用私有 `SharedPreferences`（`MODE_PRIVATE`）；`segment_seconds` 默认值为 `5`，UI 未提供修改入口。

### 4.5 手机端分析与报告

- `NightAnalyzer.analyze()` 启动 Chaquopy Python 3.12（numpy 1.26.2 离线 wheel），调用 `app_analyze.run(sessionDir, reportDir)`。
- `app_analyze.run()`：
  - 按文件名排序取 `part-*.wav`；
  - `Config` 默认值，可选 `config_json` 覆盖已知字段；
  - 走增量路径：`State()` → 对每段 `add_part` → `session_meta` → `build_result`；
  - `write_outputs(result, parts, out, cfg, listen=True)` 写报告/CSV/JSON/片段；
  - 再尝试 `write_listen_page()`（失败不影响报告）；
  - 返回 JSON：`ok`、时长、鼾声/梦话/咳嗽秒数、counts、gaps、最长间隙、底噪、段数、事件数、报告与 CSV 路径。
- `ReportActivity`：用 `LocalServer` 在 `127.0.0.1` 随机端口提供只读 HTTP，WebView 加载 `/report/report.html`，以便 `<audio>` 使用 Range 拖动。
- `LocalServer`：
  - 支持 `GET/HEAD`、`Range`（206 / 416）；
  - `/listen/<part>.wav?gain=N`：对 PCM16 单声道 WAV 在读取时实时乘增益（默认 24 dB，钳制 0–30 dB），Range 对齐到采样边界，不落盘；
  - `resolve()` 阻止路径穿越，但**未限制必须位于 `report/` 下**（仅回环地址、Activity 生命周期内有效）。
  - 回放流由 `LocalServer` 自身提供，`/listen/<part>.wav` 的 URL 形状与 NAS 端 `watch.py` 一致，因此同一份 `listen.html` 两端都能用。

## 5. 分析端（analyze/sleepaudio）

### 5.1 命令行（cli.py）

入口：`python -m sleepaudio <command>`。

| 子命令 | 参数 | 行为 |
|---|---|---|
| `analyze` | `input`（文件或含 `part-*.wav` 的目录）、`--out`、`--config`、`--note`、`--summary` | 读取单文件或会话所有分段，按 `part-*.wav` 顺序拼接分析；默认输出到 `kits/<label>`；生成报告、CSV、JSON、Markdown、片段；控制台打印一行汇总与 warning；`--summary` 额外打印 `summary.md`。本地批量路径不生成 `listen.html`（`listen=False`） |
| `synth` | `output.wav`、`--duration`（默认 180s） | 生成合成演示夜 WAV |
| `pull` | `--out`（默认 `nights`）、`--serial`、`--clean` | 通过 adb 从 `/sdcard/Android/data/net.goodsleep.recorder/files/nights` 拉取所有 `session-*` 会话；`--clean` 先删本地同名目录；输出每会话段数、MB、是否已有 `meta.json`（closed / in-progress） |
| `watch` | `--dir`、`--interval`（默认 20s）、`--once`、`--keep-days`（默认 0 不删）、`--serve`（默认 0 不启 HTTP）、`--config` | 轮询目录增量分析、重建报告/index，可同时启动 HTTP 报告服务（见第 6 节） |
| `compare` | `dirs...`、`--out`（默认 `kits/compare`） | 读取各目录 `summary.json`，写 `compare.md/html` 并打印 Markdown |

`analyze` 的 warning 生成规则（与增量 `build_result` 一致）：`silent_s >= 60`、录音端 `error` 非空、`audio_source` 非 `UNPROCESSED`；NAS 增量路径额外对 `meta.partial=true` 提示“录音仍在进行，报告会随新分段更新”。

### 5.2 音频 I/O（audio.py）

- 原生 WAV：支持 PCM 8/16/24/32 位，多声道按均值混成单声道；WAV 采样率与目标 `sample_rate` 不一致直接报错（不做重采样）。
- 非 WAV 或分段中包含非 WAV：回退 ffmpeg，经 `f32le` 管道输出单声道 16 kHz；多文件用 concat 列表；`probe_duration` 对 WAV 用 `wave`，否则用 `ffprobe`。
- `iter_pcm()`：按 30 秒块流式产出 float32；`session_parts()` 取排序后的 `part-*.wav`。
- `extract_clip()`：WAV 组合走原生跨段切片 `_extract_wav_clip`；否则调用 ffmpeg 切 `pcm_s16le`。
- `normalize_wav()`：对片段做峰值归一化到 `clip_peak_db`（默认 -3 dBFS），增益上限 `clip_max_gain_db`（默认 +40 dB）；只用于回放片段，`events.csv` / `summary.json` 中的 dB 测量值仍基于原始电平。

### 5.3 帧特征（features.py）

- 帧长 `frame_ms=25`（16 kHz 下 400 点），步长 `hop_ms=10`（160 点），相邻块之间用 `carry` 保留未成帧样本，跨段连续。
- 每帧计算：`rms_db`、`zcr`（过零率）、Hanning 窗 FFT 功率谱上的 `centroid`、`lf_ratio`（<500 Hz 能量占比）、`hf_ratio`（≥2 kHz 能量占比）、`tonality`（峰值功率/均值功率）、`peak_hz`、`flatness`（几何均值/算术均值，加 1e-12）、`bandwidth`、`flux`（正向谱通量归一化）。
- `noise_floor_curve()`：每 10 秒窗取 10 分位作为底噪，再用 6 个窗（约 60 秒）滑动平均平滑，最后上采样回帧率。底噪与事件触发都在单段内独立计算，再跨段合并结果。

### 5.4 事件检测、分类与疑似间隙（events.py）

1. **触发掩码**：`threshold = max(floor + on_db, abs_floor_db)`，`mask = rms_db > threshold`。即“高出局部底噪 8 dB，且绝不低于 -72 dBFS”。
2. **事件切分 `_segment()`**：连续 true 帧成 run；间隔 ≤ `merge_gap_s`（0.4s）的 run 合并；两侧各加 `pad_s`（0.1s）；持续时间 ≥ `min_event_s`（0.3s）才保留。
3. **事件级特征 `_event_features()`**：取事件内 `rms_db` 的 90 分位为峰值，仅保留 `rms >= 峰值 - 20 dB` 的活动帧，按功率 `10^(rms/10)` 加权平均各特征（避免静音填充帧把低鼾声算成宽带声）。事件响度 `rms_db` 取 90 分位；`rel_db = rms_db - 事件内 floor 中位数`。
4. **分类 `_classify()`**（按顺序判定，命中即停）：
   - `talk`（梦话/人声）：`1.5 <= dur <= 20.0` 且 `0.035 <= zcr <= 0.35` 且 `400 <= centroid <= 4500` 且 `flatness >= 0.07`；
   - `snore`（鼾声）：`dur >= 0.25` 且 `lf_ratio >= 0.45` 且 `hf_ratio <= 0.45` 且 `zcr <= 0.40` 且 `flatness <= 0.22`；
   - `cough`（咳嗽/短促宽带爆发）：`dur <= 0.90` 且 `hf_ratio >= 0.50` 且 `zcr >= 0.25` 且 `flatness >= 0.15`；
   - 其余 `noise`。
5. **置信度 `_confidence()`**：对命中类型的各条规则计算“越过阈值多少 / 特征尺度”（尺度：时长 0.2s、占比 0.10、过零率 0.10、质心 800 Hz、平坦度 0.05），取最小值并截到 1；`noise` 固定 0.5。越接近 0 表示越贴门槛，报告会优先列出这些片段供人工回听。
6. **每秒摘要 `_per_second()`**：逐秒保存 `sec_max`（该秒内帧 rms 最大值）与 `sec_floor`（该秒内 floor 均值），用于跨段合并后的间隙检测。
7. **合并为段 `merge_episodes()`**：按开始时间排序，同类型且当前事件 `start - 上个 end <= episode_gap_s`（默认 2.0s）则并入同一 episode：结束时间取并集、`duration` 重算、`n` 累加、`rel_db` 与 `confidence` 取最大；`lf_ratio`/`hf_ratio` 沿用该 episode 首个事件的值。报告里“段”是 episode，`events.csv` 仍是原始事件。
8. **疑似呼吸间隙 `suspected_gaps()`**：遍历相邻事件对，要求：
   - 间隔 `gap = next.start - prev.end` 在 `[gap_min_s=8, gap_max_s=45]`；
   - 前一个事件类型必须是 `snore`；
   - 取间隙内严格整秒 `[ceil(prev.end), floor(next.start))`，若为空则跳过；
   - 该区间 `max(sec_max)` 不超过 `median(sec_floor) + gap_quiet_margin_db(5 dB)`，即安静余量 `quiet_margin >= 0`；
   - 置信度：基础 0.5；`gap >= 10s` +0.2；`quiet_margin >= 10 dB` +0.2；下一事件为 snore/talk/noise/cough 之一 +0.1（实际总成立）；上限 0.95。
9. **批量入口 `analyze()`**：单次加载特征 → `attach_events` → `suspected_gaps` → 汇总返回 `path/duration_s/config/noise_floor_db/counts/snore_s/snore_pct/talk_s/cough_s/events/episodes/suspected_*`。

### 5.5 增量分析（incremental.py）

- `wav_complete(path)`：文件 ≥44 字节、头部为 RIFF/WAVE、`data` 长度字段 >0 且 `data_len == size - 44`（按标准 44 字节头判断，录音端 `WavWriter` 正好写 44 字节头），用于判断某段是否已写完、可并入分析。
- `State`：`parts`（文件、`offset_s`、`duration_s`）、`events`、`sec_max`、`sec_floor`；`duration = len(sec_max)`。
- 持久化：`analysis-state.npz`（float32 的 `sec_max`/`sec_floor`）+ `analysis-state.json`（`version`、`parts`、`events`）；`STATE_VERSION = 5`，版本不符时丢弃旧状态重新分析。
- `add_part()`：已处理过的文件名跳过；以当前 `state.duration` 为时间偏移，独立执行 `load_features` + `attach_events`，事件 `start/end` 平移、补 `part` 字段与全局 `id`，追加每秒数组和 part 信息；返回是否新增。
- `build_result()`：合并事件排序 → `suspected_gaps` → 统计 counts、`snore_s`/`talk_s`/`cough_s`、`snore_pct`、`noise_floor_db`（`sec_floor` 中位数）→ 生成 warnings → 附带 `session` 字段（device、start_iso、duration_s、sample_rate、audio_source、battery_start/end、silent_s、error）→ 输出与批量 `analyze()` 同构的结果字典。

### 5.6 报告与片段输出（report.py）

`write_outputs(result, source, out_dir, cfg, note="", listen=False)` 生成：

- `clips/*.wav`：本工具自动挑选的回放片段（详见下）。`clips/.version` 记录 `CLIP_VERSION = 6`，版本变化会清空旧片段；每次只保留当前仍在 picks 中的文件。
- `events.csv`：列 `id,start,end,duration,kind,rms_db,rel_db,zcr,centroid,lf_ratio,hf_ratio,tonality,flux,flatness,bandwidth,confidence`。
- `summary.json`：`{"note": ..., ...result}`。
- `report.html`：静态单文件报告（见下）。
- `summary.md`：中文摘要（时长、鼾声分钟/占比/段数与事件数、疑似梦话、短促声、疑似间隙统计、底噪、备注、间隙列表、免责声明）。

**片段挑选 `_pick_clips()`**（文件命名均以 `start*10` 取整）：

| 类型 | 数量 | 范围 |
|---|---|---|
| `gap-*.wav` | 全部疑似间隙 | `gap.start - 10s` 至 `min(duration, gap.end + 15s, start + max_gap_clip_s=60s)` |
| `snore-*.wav` | 按 `duration * max(1, rel_db)` 排序取前 `max_snore_clips=20` 个 **episode** | episode 前后各 `clip_pad_s=2s` |
| `check-*.wav` | 置信度最低的 `max_audit_clips=12` 个 snore/talk/cough **事件** | 前后各 2s |
| `talk-*.wav` | 按同分数取前 `max_talk_clips=30` 个 **事件** | 前后各 2s，尾部多 1s |
| `cough-*.wav` | 按同分数取前 20 个 **事件** | 前后各 2s，尾部多 1s |

片段不存在或大小 ≤1024 字节时才重新切片，切片后用 `normalize_wav` 峰值归一到 -3 dBFS（最大 +40 dB）。

**`report.html` 内容**：

- 头部：标题（会话名/文件名）、日期范围（由 `meta.start_iso` + 时长推出）或“本地分析”、人工时长、分析时间、备注、`listen=True` 时的「整夜回放」按钮、主题切换。
- 录音信息与警告列表（设备、音源、段数、电量变化、静音秒数；以及 warnings）。
- 4 个指标卡：录音时长；鼾声占比 + 累计分钟；事件总数 + 合并段数；候选间隙数。
- 整夜时间线 Canvas：按分钟分箱的鼾声密度柱、talk/cough 事件标记、候选间隙条；随容器宽度重绘。
- 事件证据三个标签页：
  - `全部`：所有事件按时间列出（时间、类型标签、时长、相对响度 dB、置信度），有片段的可点击播放；
  - `优先核验`：置信度最低的最多 12 条；
  - `候选间隙`：间隙时间、长度、安静后类型、置信度，可播放 gap 片段。
- 页内底部播放器 `<audio>`（选事件加载对应 clip 播放）。
- 判读边界说明与 `events.csv` / `summary.json` / `summary.md` 链接。
- 所有样式与 JS 内联（`theme.py` + 页面内 CSS/JS），无外部请求，离线可用；深色主题 + 明暗切换。

### 5.7 整夜回放页（listen.py）

- 生成 `report/listen.html`，数据：`parts`（`f` 文件名、`s` 起始秒、`d` 时长）、`events`（事件 + 间隙标记 `t/k/d`）、整夜 `timeline`、`duration`、`startSec`。
- 页面能力：
  - 「播放整夜」：逐段播放 `../listen/<file>?gain=<N>`，一段播完自动切下一段，可勾选连续播放全部；
  - 进度轨道（SVG）：鼾声密度、事件/间隙标记、当前位置指针；点击/键盘左右（±30s）跳转；
  - 事件列表与类型筛选（全部/鼾声/梦话/短促声/噪声/间隙）；点事件从 `t-2s` 播放；上一/下一事件按钮，键盘 `P`/`N`；
  - 按小时分组的分段跳转网格；
  - 增益按钮 `0 / +12 / +18 / +24 / +30 dB`（默认页面参数 `gain_db=24`）；切换增益保持当前位置重载；
  - 无 `startSec` 时显示相对时间，有则显示墙上时间；
  - 直接打开当前音频段的兜底链接。
- 依赖服务端 `/listen/<part>?gain=N` 流（NAS 的 `watch.py` 或手机 `LocalServer`）；单独打开静态文件只能看页面不能出声。

### 5.8 多晚对比（compare.py）

- 读取每个目录的 `summary.json`，输出 `compare.md` 与 `compare.html`。
- 列：夜、时长、鼾声占比、鼾声总计、鼾声段（counts.snore）、梦话段、咳嗽段、疑似间隙（总数 + 置信度 ≥0.8 的高置信数）、最长间隙、间隙/h。
- 汇总各夜 warnings；固定附注“鼾声占比只在同一位置、同一麦克风下可比；疑似间隙是候选，不是 AHI，也不是诊断”。

### 5.9 合成测试夜（synth.py）

- 确定性随机种子（噪声 42、梦话 11、咳嗽 7），16 kHz PCM16 单声道。
- 默认 180 秒：底噪高斯噪声幅度 0.0006；2–42s 每 2.4s 一次 0.85s 锯齿波鼾声（基频 110 Hz）；60s 处 1s 鼾声；75s 处 3.5s 类语音；95s 处 0.25s 衰减噪声咳嗽；105–140s 每 2.4s 鼾声；150s 1s 鼾声；165s 2.5s 类语音。用于管线测试、示例报告（`analyze/sample-report/`）与演示。

### 5.10 展示辅助（view.py / theme.py）

- `view.py`：`clock` / `span` / `human` 时间格式；`start_seconds`、`date_label` 从 `session.start_iso` 推导墙上时间与跨日标签；`timeline()` 生成 60s 分箱的鼾声密度、非鼾声事件 marks、gap 区间；`noise_verdict()`：`> -60` 偏吵、`< -78` 偏低（麦克风可能被挡）、其余正常房间范围。
- `theme.py`：统一的深色主题 CSS tokens/组件样式、主题切换按钮与脚本；所有报告/回放/index 页面共用，样式来源为 `prototype/proto.css`。

## 6. NAS 监听服务与部署（watch.py / Docker / tools）

### 6.1 增量监听流程

- `sessions(root)`：枚举根目录下名称以 `session-` 开头的子目录并排序。
- 每轮对每个会话执行 `analyze_session()`：
  1. `load_state(session)` 载入 `analysis-state.npz/.json`；
  2. 遍历排序后的 `part-*.wav`，只有 `wav_complete(part)` 且 `add_part()` 返回 True 才并入；有新增则 `save_state()`；
  3. 若没有任何已完成分段则返回 `skipped: no complete segments`；
  4. 读取 `meta.json`，`build_result()` 生成结果，`write_outputs(result, parts, session/report, cfg, listen=True)` 重写全部报告产物；
  5. 若本轮有新增分段，或 `listen.html` 不存在/缺少标记 `sleepaudio-listen-v3`，则重写 `listen.html`；
  6. 返回 JSON 日志信息（added、duration_s、gaps、report）。
- 单会话异常只打印 stderr，不中断整夜监听；轮询间隔默认 20s，`--once` 跑一轮退出。
- `prune()`：当 `keep_days > 0`、`meta.json` 存在且 `partial=false`、`start_epoch_ms` 距今 ≥ keep_days 时，仅删除该会话的 `part-*.wav`（报告与状态保留）。

### 6.2 HTTP 报告服务（`_QuietHandler`）

- `ThreadingHTTPServer` 绑定 `0.0.0.0:<serve>`，daemon 线程；吞掉客户端中途断开类异常。
- 路由与权限：
  - `/` → 302 到 `/index.html`；
  - `/session-<id>/listen/<part-NNN.wav>?gain=N` → 实时增益音频流；
  - 其他路径仅允许 `/index.html` 或路径中包含 `/report/` 的静态文件，否则 403（裸 `part-*.wav`、`meta.json` 不通过此端口暴露，原始录音走 WebDAV 认证）；
  - `/listen/` 请求不打印访问日志。
- 音频流 `_serve_audio()`：
  - 仅对 PCM16 单声道 WAV 应用增益（解析 RIFF 找 `data` 块，仅改 PCM 区，不碰头信息）；增益默认 24 dB，钳制 **0–40 dB**（`GAIN_MAX=40`），`gain<=0.01` 不处理；
  - 支持单段 `Range: bytes=a-b / a- / -b`，返回 206 + `Content-Range`；非法或越界 416；`HEAD` 只发头；
  - Range 边界向外对齐到 16-bit 采样对；`Cache-Control: no-store`；流式 64 KB 分块写出，断开即停；
  - 非 PCM16 时原样输出文件字节。
- `_write_index()`：每轮生成根目录 `index.html`，列出所有有 `report/report.html` 的会话（倒序）：
  - 服务状态条：轮询秒数、最近分析时间、已分析夜数、录音总占用 GB；
  - 每夜卡片：日期/会话名、时长、段数、分析时间、鼾声占比、候选间隙数、梦话段数（按 episodes 统计）、底噪；“看报告”与（有 listen.html 时）“听整夜”按钮；最新一季带“最新”标记；
  - 无任何已分析会话时显示空状态提示。

### 6.3 容器与部署

- `analyze/Dockerfile`：`python:3.12-slim`；只用本地 `wheels/` 里的 numpy wheel 离线安装（`--no-index --find-links`），不访问 PyPI；只复制 `sleepaudio/`，`chmod -R a+rX`；`TZ=Asia/Shanghai`；`EXPOSE 8099`；默认 CMD `python -m sleepaudio watch --dir /data --interval 20 --serve 8099`。
- `analyze/compose.yaml`：服务 `sleepaudio`，`restart: always`，端口 `8099:8099`，卷 `/vol1/1000/webdav/sleep:/data`，`user: "1000:1001"`，覆盖命令加 `--keep-days 30`，`cpus: 2.0`、`mem_limit: 1g`，JSON 日志 10MB × 3 轮转。
- `analyze/tools/deploy_nas.py`：
  - 读取环境变量 `NAS_PASS`（默认空），paramiko 连接 `192.168.10.4:821`（用户 `hhy`）；
  - SFTP 上传 `Dockerfile`、`compose.yaml`、`sleepaudio/*.py`、`wheels/*.whl` 到 `/vol1/1000/data/docker/docker_compose_home/sleepaudio`；
  - 远端执行 `docker compose up -d --build`（900 秒超时）。
- `analyze/tools/nas_ssh.py`：通用 SSH 命令执行辅助（`NAS_HOST/NAS_PORT/NAS_USER/NAS_PASS` 环境变量，默认同上）。

## 7. 数据格式与结果字段

### 7.1 会话目录

```
/data/session-YYYYMMDD-HHMMSS/            # 录音端（WebDAV 同步后 NAS 上同级）
  part-000.wav ...                        # 16 kHz 单声道 PCM16
  level.csv                               # 每秒电平
  segments.jsonl                          # 每段元数据（JSON Lines）
  meta.json                               # 会话元数据
  analysis-state.npz / analysis-state.json# watch 增量状态（仅 watch 使用）
  report/                                 # 分析输出
    report.html
    listen.html                           # watch/手机端生成
    events.csv
    summary.json
    summary.md
    clips/*.wav
```

### 7.2 `meta.json` 关键字段

`app`、`device`、`android_sdk`、`start_epoch_ms`、`start_iso`（本地时间 `YYYY-MM-DD HH:MM:SS`）、`partial`（true 表示录音中快照）、`end_epoch_ms`、`duration_s`、`sample_rate`、`channels`、`audio_source`（UNPROCESSED/VOICE_RECOGNITION/MIC）、`battery_start`、`battery_end`、`frames`、`silent_s`、`error`。

### 7.3 事件与结果字段

- 事件对象（`events` 数组 / `events.csv`）：`id,start,end,duration,kind,rms_db,rel_db,zcr,centroid,lf_ratio,hf_ratio,tonality,flux,flatness,bandwidth,confidence`；`kind ∈ {snore, talk, cough, noise}`。
- episode（`episodes` 数组）：`start,end,duration,kind,rel_db,confidence,lf_ratio,hf_ratio,n`（`n` 为合并的原始事件数）。
- 疑似间隙（`suspected_gaps`）：`start,end,gap_s,quiet_margin_db,before_id,after_id,after_kind,confidence`。
- `summary.json` 顶层：`note`、`path`、`duration_s`、`config`（全量参数快照）、`noise_floor_db`、`counts`（按 kind）、`snore_s`、`snore_pct`、`talk_s`、`cough_s`、`events`、`episodes`、`suspected_gaps`、`suspected_gap_count`、`suspected_gap_total_s`、`longest_gap_s`、`suspected_per_hour`、`segments`、`session`、`warnings`、`analyzed_at`（CLI/watch 写入）。

## 8. 关键参数表（`Config` 默认值）

| 分组 | 参数 | 默认值 | 含义 |
|---|---|---|---|
| 采样 | `sample_rate` / `frame_ms` / `hop_ms` | 16000 / 25 / 10 | 采样率、帧长、帧步长 |
| 触发 | `on_db` | 8.0 | 高于局部底噪多少 dB 触发 |
| 触发 | `abs_floor_db` | -72.0 | 绝对触发下限（dBFS），防止把麦克风自噪触发成事件 |
| 触发 | `min_event_s` / `merge_gap_s` / `pad_s` | 0.30 / 0.40 / 0.10 | 最短事件、合并间隙、两侧扩展 |
| 梦话 | `talk_min_s` / `talk_max_s` | 1.50 / 20.0 | 时长窗口 |
| 梦话 | `talk_min_zcr` / `talk_max_zcr` | 0.035 / 0.35 | 过零率窗口 |
| 梦话 | `talk_min_centroid` / `talk_max_centroid` | 400 / 4500 | 谱质心窗口（Hz） |
| 梦话 | `talk_min_flatness` | 0.07 | 最低谱平坦度 |
| 鼾声 | `snore_min_s` | 0.25 | 最短时长 |
| 鼾声 | `snore_min_lf` / `snore_max_hf` | 0.45 / 0.45 | 低频占比下限 / 高频占比上限 |
| 鼾声 | `snore_max_zcr` / `snore_max_flatness` | 0.40 / 0.22 | 过零率上限 / 平坦度上限 |
| 咳嗽 | `cough_max_s` | 0.90 | 最长时长 |
| 咳嗽 | `cough_min_zcr` / `cough_min_hf` / `cough_min_flatness` | 0.25 / 0.50 / 0.15 | 过零率、高频占比、平坦度下限 |
| 段合并 | `episode_gap_s` | 2.0 | 同类型事件间隔 ≤ 该值合并为一个 episode |
| 间隙 | `gap_min_s` / `gap_max_s` | 8.0 / 45.0 | 候选间隙时长窗口 |
| 间隙 | `gap_quiet_margin_db` | 5.0 | 间隙内峰值须低于（底噪中位数 + 5 dB） |
| 片段 | `max_snore_clips` / `max_talk_clips` / `max_audit_clips` | 20 / 30 / 12 | 各类片段上限 |
| 片段 | `clip_pad_s` / `max_gap_clip_s` | 2.0 / 60.0 | 片段前后上下文 / gap 片段最大长度 |
| 片段 | `clip_peak_db` / `clip_max_gain_db` | -3.0 / 40.0 | 峰值归一化目标 / 最大增益 |

覆盖方式：`python -m sleepaudio analyze <input> --config your.json`，JSON 只能包含 `Config` 已有字段，否则 `from_json` 报 `unknown config keys`。

## 9. 运行方式速查

```bash
# 本地分析器（仓库根目录已建 .venv，仅需 numpy；非 WAV 输入才需 PATH 中有 ffmpeg）
cd analyze
../.venv/Scripts/python -m sleepaudio pull --out nights          # 从手机 adb 拉取
../.venv/Scripts/python -m sleepaudio analyze nights/session-YYYYMMDD-HHMMSS
../.venv/Scripts/python -m sleepaudio compare kits/session-* --out kits/compare
../.venv/Scripts/python -m sleepaudio synth demo.wav --duration 180
../.venv/Scripts/python -m sleepaudio watch --dir nights --interval 20 --serve 8099

# 手机端重装（README）
cd recorder
~/.gradle/wrapper/dists/gradle-8.14.3-bin/*/gradle-8.14.3/bin/gradle assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk

# NAS 重新部署（改完 analyze 代码后）
NAS_PASS='***' .venv/Scripts/python analyze/tools/deploy_nas.py
```

- 手机端 Gradle：`com.android.application` + `com.chaquo.python`，Python 3.12，使用 `recorder/app/wheels` 本地 arm64 wheel 安装 numpy 1.26.2；`sourceSets` 直接引用 `../../analyze`（排除工具、wheel、样例报告等），保证与 NAS 共用同一份 `sleepaudio` 代码。
- 输出报告默认：`analyze` 为 `kits/<label>/report.html`；`watch` 为 `<session>/report/report.html`，首页 `<root>/index.html`。

## 10. 现有边界、限制与注意事项

- **非医疗诊断**：所有统计（鼾声占比、疑似间隙、每小时间隙）只供个人观察与就诊时提供录音证据；疑似间隙是“鼾声 → 安静 → 恢复”的启发式候选，不等同于呼吸暂停或 AHI；无血氧时低通气与安静无法区分，中枢性事件可能完全无声而漏检。
- **分类是启发式**：低沉浊音优先归鼾声、宽带爆发归咳嗽，中间地带落入 noise；一次声音只能给一个标签；没有 precision/recall 指标，需用“优先核验”片段人工核对。
- **录音质量决定可用性**：`audio_source` 非 `UNPROCESSED` 时系统可能做 AGC/降噪，绝对音量不可比，报告会告警；低电平（如底噪 < -78 dBFS）提示麦克风孔可能被挡；底噪 > -60 dBFS 提示偏吵。25 ms 帧只有 40 Hz 频率分辨率，低电平下不要相信音高类特征。
- **混入他人/环境声**：床伴鼾声、翻身、床响、空调等会进入统计或被标为 noise；基线夜最好单独睡或人工回听核对。
- **增量切段误差**：录音若恰在发声中间切段，该事件会被截断（最多差一个事件、时长误差 ≤0.2s，间隙起点随之偏移 ≤0.2s）；正常整夜因“安静时刻切段”不会出现。
- **依赖与兼容**：分析器运行只依赖 numpy；WAV 路径不需要 ffmpeg；非 WAV 文件或混入非 WAV 分段时才需要 ffmpeg/ffprobe。WAV 采样率必须为 16 kHz，不做重采样。
- **报告端口无鉴权**：`8099` 仅适合内网/局域网使用；通过路径限制不暴露裸 `part-*.wav` 与 `meta.json`，原始录音需走 WebDAV（有账号认证）。
- **手机端临时 HTTP**：`LocalServer` 只绑定 `127.0.0.1` 随机端口、随 `ReportActivity` 销毁；可读取会话目录下文件（不仅是 `report/`），属单机私有环境设计。
- **凭据存储**：手机 WebDAV 密码以明文存于应用私有 SharedPreferences；部署脚本通过环境变量 `NAS_PASS` 传递 SSH 密码，不要把密码写进仓库。

## 11. 实现与文档/注释差异（以代码为准）

1. **分段时长**：README 写“10 分钟一段 / 300 秒”，但 `Prefs.segmentSeconds` 默认值实际是 `5`，`RecorderService` 取 `max(30, pref)`，即未手工改 SharedPreferences 时默认按 **30 秒**切段；且界面没有修改分段的入口（只有存储字段 `segment_seconds`）。
2. **episode 合并间隔**：README 写 `episode_gap_s = 1.2s`，`config.py` 实际默认 **2.0s**（`summary.json` 快照同样是 2.0）。
3. **回放增益上限**：README 列出 `0/+12/+18/+24/+30`，`listen.py` 的按钮确实到 30；但 NAS `watch.py` 服务端实际允许 `0–40 dB`（`GAIN_MAX=40`，默认 24），手机 `LocalServer` 钳制 `0–30 dB`（默认 24）。三处上限不一致，但界面选项均不超过 30。
4. **底噪判读阈值**：README 写正常房间 -60 ~ -75 dBFS、低于 -80 不可用；代码中 `view.noise_verdict()` 以 `> -60` 偏吵、`< -78` 偏低；手机探针 `probeMic()` 以 `< -78` 偏低、`> -40` 偏吵；录音切段“安静”以秒级 `db < -55` 判定。口径略有差异。
5. **`silent_s` 粒度**：字段名与告警文案按“秒”使用，但手机端 `segmentSilent` 实际按“整块读取全零”的 `AudioRecord.read` 块计数，与 `level.csv` 里按秒统计的 `silent` 列不是同一口径。
6. **`audio.py` 模块 docstring**仍写“ffmpeg-backed audio I/O”，实际已改为 WAV 原生 `wave` 解码优先、ffmpeg 兜底。
7. **疑似间隙置信度**：`+0.1` 条件为下一事件类型属于 `{snore, talk, noise, cough}`，覆盖所有合法类型，等价于恒加 0.1（且上限 0.95）。
8. **片段挑选范围不对称**：鼾声片段取 `episodes` 排序前 20；梦话片段 `top("talk", ...)` 未传 `rows`，实际从原始 `events` 取前 30（不是 episodes）；咳嗽固定前 20 个事件。
9. **episode 特征**：`merge_episodes()` 合并后 `lf_ratio`/`hf_ratio` 只保留首个事件的值，未做能量加权。
10. **本地 CLI 不生成回放页**：`python -m sleepaudio analyze` 调用 `write_outputs(..., listen=False)`，报告不显示「整夜回放」按钮，也不写 `listen.html`；只有 NAS `watch` 与手机 `app_analyze.run()` 传 `listen=True` 并调用 `write_listen_page()`。
11. **根目录 `summary.json / summary.md / events.csv`** 是 `synth` 合成夜（`path: synth`，200s）的样例产物，不是真实整夜数据。

## 12. 主要扩展点（便于后续迭代）

- 调阈值：改 `config.py` 或 `--config` JSON；改分类规则集中在 `events._classify()` 与 `_confidence()`。
- 改检测/特征：`features.py`（帧特征、`noise_floor_curve`）与 `events.py`（触发、切分、event 特征、间隙）；修改后需同步提升 `incremental.STATE_VERSION`，让旧会话状态失效重算。
- 改报告/UI：`report.py`、`listen.py`、`watch._write_index()`、`theme.py`；设计语言参考 `prototype/`。
- 改录音端：`RecorderService`（切段、音源、上传）、`MainActivity`（交互）、`Uploader/WebDavClient`（同步策略）；手机分析共享 `analyze/sleepaudio`，改完自动随 Chaquopy 打包生效，但需重新构建 APK。
- 新增分析产物：`report.write_outputs()` 统一落盘，`watch.py` 每轮增量重写；NAS 上仅 `report/` 与 `listen/` 可被 8099 端口访问。

