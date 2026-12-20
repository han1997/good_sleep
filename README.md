# good_sleep · 夜间声音记录（自用）

旧安卓整夜录音 → USB 拉回电脑 → 本地分析 → 可回放的事件时间线。
只做记录与候选事件整理，不做诊断。

```
recorder/   极简 Android 录音 App（16 kHz 单声道 WAV，10 分钟一段）
analyze/    Python 分析器（ffmpeg 解码、事件检测、HTML 报告、三晚对比）
```

## 已在你手机上装好

- 设备：OnePlus `KB2000`，Android 14
- 包名：`net.goodsleep.recorder`（桌面名「睡眠录音」）
- 已加电池优化白名单；首次打开需允许麦克风权限

重新构建安装：

```bash
cd recorder
~/.gradle/wrapper/dists/gradle-8.14.3-bin/*/gradle-8.14.3/bin/gradle assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

## 三晚协议

每晚只改一个变量，否则数据无法比较。

| 夜 | 做什么 | 目的 |
|---|---|---|
| 第 1 晚 | 习惯睡姿、正常作息、不喝酒 | 建立个人基线 |
| 第 2 晚 | 侧卧（抱枕固定）或按你怀疑的诱因改一项 | 对比体位/诱因 |
| 第 3 晚 | 恢复第 1 晚条件 | 看基线是否稳定 |

睡前固定动作：

1. 手机插电，开飞行模式 + 勿扰（避免来电打断录音），关掉省电模式。
2. 放在**硬质床头柜**上，**离头一臂远**，底部麦克风朝向你，别压枕头/被子；
   **屏幕朝上**（屏幕朝下时麦克风孔常被床面堵住，整夜电平会低 20 dB 以上）。
3. 先把手机摆好，再点「开始录音」，然后锁屏——开录后立刻搬动手机，
   前十几秒会被记成一片事件。
4. 早上点「停止并保存」（通知栏或 App 内），**不要直接卸载/清后台**。

位置、朝向、距离三晚必须一致，否则鼾声占比不可比。开录当晚先看一次
`summary.md` 的底噪：正常房间应在 −60 ~ −75 dBFS，整夜超过 −60 dBFS 的秒数不该只有几十秒；
低于 −80 dBFS 说明麦克风被挡或增益太低，那晚的鼾声统计不可用，先修录音再谈对比。

## 每天早上的两条命令

```bash
cd analyze
../.venv/Scripts/python -m sleepaudio pull --out nights
../.venv/Scripts/python -m sleepaudio analyze nights/session-YYYYMMDD-HHMMSS
```

打开 `kits/session-.../report.html`。三晚之后：

```bash
../.venv/Scripts/python -m sleepaudio compare kits/session-* --out kits/compare
```

首次使用前装依赖（本机已在**仓库根目录**建好 `.venv` 并装 numpy，ffmpeg 需在 PATH）：

```bash
# 在仓库根目录执行
py -3.12 -m venv .venv
.venv/Scripts/python -m pip install numpy
```

## 交付物

| 文件 | 内容 |
|---|---|
| `report.html` | 整夜时间线、鼾声/梦话/咳嗽片段、疑似呼吸间隙、最值得回听的 12 段，全部可点播 |
| `report/listen.html` | NAS 上额外生成：整夜分段回放、事件跳转、实时增益（见下） |
| `events.csv` | 每个事件的时间、类型、响度、频谱特征 |
| `summary.json` | 参数快照 + 结果，便于以后换参数复算 |
| `clips/*.wav` | 选出的片段，峰值归一到 -3 dBFS，直接听或发给医生 |
| `compare.md/html` | 三晚横向对比 |

## 录音端产物

```
nights/session-YYYYMMDD-HHMMSS/
  part-000.wav ...   10 分钟一段，PCM16 / 16 kHz / 单声道
  level.csv          每秒电平（rms/peak/是否全零）
  segments.jsonl     每段的起始帧数与静音计数
  meta.json          设备、起止时间、音频源、电量、错误
```

8 小时约 920 MB。`meta.json` 里 `audio_source` 必须是 `UNPROCESSED`；
如果是 `VOICE_RECOGNITION` 或 `MIC`，说明系统加了处理，绝对音量不可比，报告会告警。

## 分析器的判定规则

- **事件**：局部底噪（10 秒窗 10 分位，平滑 1 分钟）+ 8 dB 触发，合并 0.4 秒内的间隙；
  绝对下限 `abs_floor_db = -72 dBFS`（再低就是麦克风自噪声）。这个下限很关键：
  手机离得远时底噪能到 −90 dBFS，下限设 −64 会把 −70 ~ −64 dBFS 的真实呼吸整段丢掉。
- **分类**（事件级、按能量加权的特征；只用峰值 ±20 dB 内的帧，避免把静音帧算进去）：
  - 梦话：1.5–20 秒，过零率 0.035–0.35，质心 400–4500 Hz，平坦度 ≥0.07
  - 鼾声：≥0.25 秒，低频（<500 Hz）占比 ≥0.45，高频（>2 kHz）占比 ≤0.45，
    过零率 ≤0.40，平坦度 ≤0.22；一次呼吸切成一串短事件也照算
  - 咳嗽：≤0.9 秒，高频占比 ≥0.50，过零率 ≥0.25，平坦度 ≥0.15（宽带爆发）
  - 其余归 `noise`
  能量低的鼾声和中频噪声以前共用一个“短、质心高”的判据，会把呼噜标成咳嗽；
  现在先用频段分布分开宽带爆发与低频浊音，再按类型细分。报告表格里直接显示
  低频/高频占比，听到的声音和标签不符时以此定位。
- **合并成“段”**：同类型、间隔 ≤1.2 秒的事件算一次（`episode_gap_s`）。触发会把一次呼吸
  切成 0.3–0.6 秒的碎片，报告里的“鼾声段”是合并后的数，`events.csv` 仍是原始事件。
- **置信度**：取判定规则里最贴近门槛那一项的余量，按特征本身的尺度归一（时差 0.2 s、
  占比 0.10、过零率 0.10、质心 800 Hz、平坦度 0.05）。0 = 刚好压线，1 = 离门槛很远。
  报告把置信度最低的 12 段列在最前面，先听这些就能判断标签对不对。
- **疑似呼吸间隙**：鼾声结束 → 8–45 秒安静（峰值不超过底噪 +5 dB）→ 下一次声音。
  这是候选，不是 AHI；没有血氧时无法区分低通气与安静。

阈值都在 `analyze/sleepaudio/config.py`，可用 `--config your.json` 覆盖，例如：

```json
{"on_db": 20.0, "min_event_s": 1.0}
```

## 已知限制

- 床伴的鼾声会被算进来；基线夜最好单独睡，或每天早上把不属于自己的片段标出来（听一遍即可）。
- 中枢性呼吸暂停可能完全无声，音频方法必然漏检。
- 自己的翻身、床响、空调会被记为 `noise`，不影响鼾声统计，但会出现在事件表里。
- 分类是启发式：低沉浊音归鼾声、宽带爆发归咳嗽，中间地带的短声会落到 `noise`。
  一段声音里既有呼噜又有碰撞声时只能给一个标签；以回放为准，看表格里的高低频占比。
- 低电平下不要相信音高特征：25 ms 帧只有 40 Hz 分辨率，−60 dBFS 时 50–400 Hz 就是噪声底座。
  先把录音电平修好（`meta.json` 的 `audio_source` 必须是 `UNPROCESSED`，底噪 −60 ~ −75 dBFS），
  再谈分类精度。
- 目前没有任何 precision/recall 数字。用“最值得回听的 12 段”逐条核对，把结果记下来；
  攒够约 100 条标签再换数据驱动分类器（kNN / 逻辑回归，跨夜留出一晚验证）。

如果出现憋醒、白天嗜睡、晨起头痛，或床伴看到呼吸停顿：直接去做 HSAT/PSG，
把 `report.html` 和 `clips/` 带给医生。这个工具的价值是让就诊时有证据，而不是替代检查。

示例报告（合成夜，仅看排版）：`analyze/sample-report/report.html`

## 核验标签、统计修正与离线校准

在 App 的报告页里听完片段可以「判对了 / 判错了 + 实际更像什么」（事件可选梦话、咳嗽、鼾声、呼吸声、环境声、听不清；间隙可选不是间隙、安静超过 45 秒、期间有声音、呼吸声、听不清）。
标签写回该晚的 `labels.csv`，**重分析不会覆盖**。

- **即时修正展示与统计**：判错的事件行用「实际：呼吸声」替代自动标签，并从原类别的段数与鼾声占比中扣除，同时出现在「已修正」标签页；候选间隙若标为“不是间隙 / 期间有声音 / 呼吸声”，不再计入间隙次数与最长时长。撤销后自动恢复。
- **离线校准（先校准）**：把各晚 `summary.json` 和 `labels.csv` 汇总成混淆矩阵、逐类判对率、误判样本的阈值余量与单阈值反推建议（样本内提示，需留出夜晚验证）：
  ```bash
  cd analyze
  ../.venv/Scripts/python -m sleepaudio calibrate ../nights --out calibration
  ```
  输出 `calibration/calibration.md`、`labeled_events.csv`、`labeled_gaps.csv`、`calibration.json`。
  可评估标签不足 20 条时不做阈值建议；`呼吸声 / 听不清` 没有对应规则输出，只进入混淆矩阵和训练数据。
- **训练（后训练）**：`labeled_events.csv` 含原始特征与人工实际类型，建议累计 ≥100 条事件标签后再训练数据驱动分类器，并按夜晚留出验证集。

## WebDAV 直传飞牛 NAS（已实测）

录音时每 5 分钟封一段就 PUT 到 NAS，**校验远端字节数一致后**才删本地。
本地峰值占用 = 1–2 段 ≈ 20–40 MB，不再需要 920 MB。

### 已配置

手机 App 里已写入：

```
http://192.168.10.4:5005/webdav/sleep
用户 hhy
☑ 录音时自动上传到 NAS
☑ 上传成功后删除本地文件
```

前提：手机和 NAS 在同一 WiFi。手机没连 WiFi 时上传会失败并保留本地文件，
下次连上再录不受影响。段长 300 秒，且**在安静时刻切段**（到点后最多等 15 秒），
避免一次鼾声被切断。

**本地零占用**：每段上传后按远端字节数校验；停止录音时把 `meta.json`、
`segments.jsonl`、`level.csv` 也上传并逐一校验，全部一致才删除整个本地会话目录。
任何一步不一致就保留本地文件，并显示原因。

### NAS 侧边录边分析（已部署并跑通）

已在这台飞牛上运行：

| 项目 | 值 |
|---|---|
| 容器 | `sleepaudio`，`restart: always`，内存 29 MB / 1 GB |
| 目录 | `/vol1/1000/data/docker/docker_compose_home/sleepaudio/` |
| 数据 | `/vol1/1000/webdav/sleep` → 容器 `/data` |
| 报告 | <http://192.168.10.4:8099/> （手机、电脑同 WiFi 直接开） |
| 轮询 | 20 秒；新分段并入 `analysis-state.npz` 后重写图片段与报告 |

重部署（改完代码后）：

```bash
NAS_PASS='***' .venv/Scripts/python analyze/tools/deploy_nas.py
```

脚本走 SSH（`192.168.10.4:821`）上传 `sleepaudio/*.py`、`Dockerfile`、
`compose.yaml`，再执行 `docker compose up -d --build`。

**为什么镜像里没有 ffmpeg**：录音本身就是 16 kHz PCM WAV，分析器改为原生
`wave` 解码 + 手写 WAV 切片，所以镜像只依赖 numpy。numpy 以 wheel 形式
放在 `analyze/wheels/` 一并打包，构建时**不访问 PyPI**——这台 NAS 的
apt/pip 出口被代理拦截，联网安装会失败。

**报告服务不暴露原始录音**：`8099` 只允许 `/index.html`、
`/session-*/report/` 下的文件（报告 + 片段）和 `/session-*/listen/`
（回放流），裸 `part-*.wav` 与 `meta.json` 返回 403；要取**未增益**的原始
音频请走 WebDAV（有账号认证）。该端口本身无鉴权，仅限内网。

**手机上听整晚**：首页每个 session 旁边有「听整夜」。页面按 5 分钟分段
播放，点事件可直接跳到对应位置，放完一段自动接下一段；增益可选
0 / +12 / +18 / +24 / +30 dB。录音本身很轻（本例多数时间低于 -60 dBFS），
默认 +24 dB 只为人耳听清，**不是原始电平**，响度判断仍看报告里的数值。
回放流由服务端实时做 16-bit 增益（带 Range，可拖动进度条），不落地副本。
`clips/*.wav` 也在导出时峰值归一到 -3 dBFS，避免在手机上点了没声音。

### 为什么是增量而不是等录完

分析器把每段压成「每秒最大电平 + 每秒底噪」两个数组存进 `.npz`，
跨段间隙（鼾声 → 安静 → 恢复）在合并后的整条时间线上算。
实测（300 秒样本切成 4 段，切点落在间隙中间）：增量与整段一次性分析的
候选间隙、事件数、鼾声秒数完全一致。

已知偏差：若切点正好落在一次发声中间，该事件会被截断（最多差一个
事件，时长误差 ≤0.2 秒，间隙起点随之偏移 ≤0.2 秒）。
录音端已改为**在安静时刻切段**（到点后等最多 15 秒，遇静音立即切），
正常整夜不会出现这种切点。

### 网络拓扑

```
手机  ──WiFi──>  飞牛 WebDAV  ──>  /vol1/1000/webdav/sleep
                                        │
                                   容器挂载同一目录
                                        │
                              sleepaudio watch（每 20 秒）
                                        │
                              session-*/report/report.html
```

异地时把 WebDAV 地址换成 Tailscale 的 `100.82.150.63`，手机装 Tailscale 即可，
不用暴露公网端口。

## NAS 网页版 App（与手机 App 功能一致）

`http://<NAS>:8099/app/` 与手机 App 共用同一份前端（`analyze/sleepaudio/appui/`），
功能对齐：

- **今晚**：浏览器直接录音 — 测 2 秒环境电平 → 10 秒倒计时 → 录音中每 ~2 秒把
  16 kHz PCM16 单声道通过 `POST /api/record/chunk` 写入 NAS（自动按 5 分钟切
  `part-NNN.wav`）→ 停止后 NAS 立即用 `watch.py` 同一条分析管线生成报告 → 看报告。
  中途关页面/断网超过 90 秒的会话会被自动收尾成待分析录音。
- **待分析的录音**：WebDAV 上传或中断留下的原始会话显示在「今晚」页，可一键
  `POST /api/analyze` 让 NAS 分析（否则也会被后台 20 秒扫描自动处理）。
- **报告 / 回放 / 我的**：与手机相同（核验写回 `labels.csv`、统计修正、已修正页、
  跳过安静连放、清空核验）；「我的」页的录音参数换成 NAS 的真实值，并提供
  「NAS 服务与网页录音」信息面板；NAS 版一次加载全部历史夜晚（`/api/nights?limit=200`，
  默认仍为 12 以免手机 API 负载变大）。

**浏览器麦克风需要安全上下文**：Chrome/Safari 只允许 `https://` 或 `localhost`
使用 `getUserMedia`。因此服务额外在 **8098** 端口提供 HTTPS（自签证书），
`http://<NAS>:8099/app/` 的「今晚」页会引导到 `https://<NAS>:8098/app/`
（首次需点「高级 → 继续前往」，之后可在该页直接录音）。
证书由 `analyze/tools/deploy_nas.py` 首次部署时用 `cryptography` 生成到
`analyze/tls/`（已 `.gitignore`，不入库），随部署上传到 NAS 的 `tls/` 并挂载进容器。
若没有证书，HTTP 版仍然可用，只是「今晚」页显示网页录音未启用，并保留待分析
会话分析等功能。网页录音会被标注为 `audio_source: browser-webaudio`，报告里会
提示浏览器可能做了 AGC/降噪。

**新增接口**（`analyze/sleepaudio/webapi.py`，由 `appapi.py` 转发）：

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/record/start` | 创建 `session-<时间>` 并打开 `part-000.wav` |
| POST | `/api/record/chunk?session=ID` | 追加 PCM16 LE 16 kHz 单声道原始字节（≤1 MB/次） |
| POST | `/api/record/stop` | 封段写 `meta.json`，后台分析 |
| POST | `/api/record/abort` | 仅丢弃本次进程内创建且仍在录的会话 |
| GET | `/api/status` | 当前分析任务、进行中录音、待分析会话、TLS 端口、版本 |
| POST | `/api/analyze` | `{session?}` 触发 NAS 分析（缺省取最新待分析会话） |

分析任务与 `watch` 主循环共用 `webapi.ANALYZE_LOCK`；`watch` 会跳过仍在上传分片的
活动录音，避免把未写完的分段提前固化进增量状态。
