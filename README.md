# BD2 战术指南 · 棕色尘埃2「塔洛斯战术教材」外置指南

挂在游戏窗口旁边的外置攻略面板：进入战术教材、点开关卡、进入战斗规划画面后，**自动跳到当前关卡、当前回合的攻略卡片**，告诉你怎么摆位、按什么顺序、放什么技能、开几级爆发。

- 只支持 **官方 PC 客户端窗口模式**（`BrownDust II.exe`），简体中文界面
- **纯外部**：只截游戏窗口画面 + 固定区域 OCR，不读内存、不注入、不改游戏文件、不向游戏发送任何输入
- 攻略数据实时取自 [gamekee 棕色尘埃2 wiki 战术教材攻略帖](https://www.gamekee.com/zsca2/697611.html)（同一篇帖子按赛季更新），本地缓存、可离线浏览，随赛季自动刷新

---

## 快速开始

```bat
:: 1) 安装依赖（Python 3.10+）
pip install -r requirements.txt
:: 国内网络可用镜像： pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

:: 2) （可选）先抓一次攻略，程序启动时也会自动抓
python tools/fetch_guide.py

:: 3) 启动（无控制台窗口）
start.bat
:: 或带控制台日志： start_debug.bat
```

要求：

- Windows 10/11，Python 3.10+（当前开发环境 3.10.5）
- 游戏以窗口模式运行；指南窗口默认自动吸附在游戏窗口旁边（优先右侧，放不下自动切左侧；空间不足时按可用宽度收窄到 330px）
- 首次启动若本地没有攻略缓存，会自动抓取；之后启动只在 `updated_at/version` 变化时重抓

---

## 功能

| 功能 | 说明 |
|---|---|
| 挂载吸附 | 默认贴在游戏窗口旁、垂直顶部对齐、始终置顶、跟随移动；游戏最小化自动隐藏；拖拽标题栏可解除吸附并记住位置，“吸附游戏”按钮重新贴回；“置顶”可切换 |
| 自动识别与跳转 | 进入 `塔洛斯战术教材` → 关卡弹窗显示 `关卡N` → 规划画面右下 `TURN. N`；自动切到「第 N 关 · 回合 M」卡片 |
| 回合卡片 | 4×3 摆位网格（行动顺序小圆标 + 角色/服装/技能/行动类型）、行动顺序表（N 号位、技能、普通攻击、击退、无法战斗、皮肤、坐标、SP/CD、养成档位）、本回合要点（原文 + 结构化「爆发 X 级 ｜ 角色（N号位）」「剩余 SP」标签）、关卡备注、原帖链接 |
| 关卡概览 | 选关弹窗出现时显示本关概览：标记（不开爆发 / 忽略SP）、各回合行动顺序一览、作者备注 |
| 手动模式 | 手动选关 / 点回合按钮 → 顶部出现「手动模式 · 已暂停自动跟随」，自动跟随暂停；点「恢复自动跟随」或重新进入活动页面后恢复自动 |
| 攻略更新 | 启动自动检查 + 右上角「刷新」；正文赛季标题与日期区间校验；与游戏内「活动 还剩 N 天」交叉校验，不一致显示黄色提示条但不阻断使用 |
| 状态提示 | 等待游戏窗口 / 未在战术教材页面 / 已进入战术教材·关卡列表 / 已识别关卡·第 N 关 / 已跟随·第 N 关·回合 M / 战斗中·下一回合自动跟随 / 关卡未知提示 |
| 赛季切换 | 定位方式：wiki 目录树「战术教材攻略」节点 → 帖子元数据 → 正文 `header4` 赛季标题与日期 → `tabs/battle-array` 的 tempId。**不信帖子标题**（会滞后），正文是「第十一赛季攻略（12月17日~1月14日）」即为准 |

---

## 识别原理（纯外部视觉）

1. **窗口捕获**：`PrintWindow(PW_RENDERFULLCONTENT)` 截整窗后裁出游戏客户区（被遮挡也可截），后台线程约 0.3~0.5s 一轮。
2. **固定 ROI + 单行 OCR（rec-only）**：所有 ROI 以 1920×1080 为参考坐标，按实际客户区尺寸等比缩放；使用 RapidOCR 的识别模型单行识别（约 100ms/次，不跑检测模型）。读取内容：
   - 规划画面右下 `TURN. N | BATTLE` 胶囊里的回合文字 → 回合号
   - 关卡列表/弹窗左上标题「塔洛斯战术教材」→ 是否在活动页；「活动 还剩 N 天」→ 活动剩余天数
   - 选关弹窗标题「关卡N 普通」→ 关卡号
3. **状态平滑（`recognition/tracker.py`）**：
   - 回合号：从非规划画面首次进入直接接受；规划画面内切换需连续两帧一致（防误读/抖动）
   - 关卡号：来自选关弹窗，连续两帧一致才更新；进入战斗后记忆沿用直到下一次弹窗
   - 相位：离开规划画面 2.5s 无信号 → `battle`（卡片保持最后一次回合）；长时间无信号 → `not_in_tactics`
   - 如果启动时已经在关卡内（没经过弹窗）→ 关卡未知：**不猜**，提示在关卡列表点一下目标关卡，或手动选择
4. **实测映射**：游戏规划画面的 `TURN. N` 与攻略模拟器的「回合 1 / 3 / 5 …」编号**一致**（不是 2N-1 映射）；第 1 关第 1 回合弹窗初始 SP 8 与攻略 `spSetting.total=8` 也一致。

---

## 攻略数据与解析

- **接口**（来自前端 bundle 逆向，2026-12 实测；无需登录/无验证码）：
  - `GET /v1/wiki/entry?alias=zsca2` → 目录树，找「战术教材攻略」节点的 `content_id`（当前 697611）
  - `GET /v1/content/detail/{id}` → `updated_at / version / content_cdn`（用于变更检测）
  - `GET {content_cdn}`（必须 `Referer: https://www.gamekee.com/`）→ 正文 Slate JSON
  - `GET /v1/userBattleTemp/detail?id={tempId}` → 每关阵容模拟器数据（`content` 为 JSON 字符串）
  - 通用请求头 `game-alias: zsca2`；串行请求、失败退避重试
- **正文结构**：`header4`「第X赛季攻略（M月D日~M月D日）」→ 若干 `tabs` → `tab-item.title` 为关卡号、内含 `battle-array.data.tempId`
- **每关数据**：`roundInfos[i]` 对应我方行动回合 `2i+1`；`ourPositionData` 12 格 = 4 列 × 3 行（`row=idx//4+1, col=idx%4+1`）；`ourSortData` 为行动顺序（下标+1 = 「N号位」）；角色含 `currentSkin`（服装/技能名）、`currentStrengthen`（养成档位、SP/CD）、`actionType`（skills 技能 / damage 普通攻击 / repel 击退 / dead 无法战斗）；召唤物 `type=pet`
- **弱结构化信息**（`notes.py` 规则解析，原文始终完整展示、解析失败不猜）：
  - `第?\d+回合，…` → 归到对应回合卡片
  - `开?<别名>（N号位）K级爆发` → `who = 本回合行动顺序第 N 位`（最可靠）；无号位时用 `data/aliases.json` 别名兜底
  - `剩Ksp` → 剩余 SP 标签
  - `不开爆发 / 无爆发 / 忽略SP` → 关卡标记
- **别名映射**：`data/aliases.json` 可自行编辑（`global` 全局、`stages."3"` 按关卡），偶尔补充作者新简称即可
- **缓存**：`data/guide_cache.json`（结构化，程序读取）、`data/guide_raw.json`（原始正文与各关 temp 快照，便于对比/排查）

---

## 目录结构

```
bd2guide/
  model.py           攻略数据模型（Guide/Season/Stage/RoundInfo/Cell/OrderItem/NoteHint…）
  notes.py           关卡注释 → 按回合要点（爆发/SP/标记）
  gamekee.py         抓取 + 正文/关卡数据解析（build_stage）
  store.py           缓存、别名、路径
  recognition/
    window.py        Win32 窗口查找/截图/前台切换/开发期点击（ctypes，纯外部）
    ocr.py           RapidOCR 单行识别封装（懒加载）
    detector.py      单帧检测（ROI + OCR + 容错解析）
    tracker.py       状态平滑/记忆（回合、关卡、相位）
  ui/
    theme.py         配色与 QSS
    widgets.py       FlowLayout / BoardWidget（4×3 摆位网格）/ HintCard
    render.py        行动顺序、关卡概览、备注富文本
    main_window.py   主窗口 + TrackerThread + RefreshThread + 吸附/手动模式/刷新
  app.py / __main__.py
tools/
  fetch_guide.py     命令行抓取/刷新攻略（--show 打印摘要）
  offline_test.py    用 samples/ 实机截图离线跑检测器+状态平滑
  ui_snapshot.py     离线渲染若干界面状态到 samples/ui/*.png（不污染运行时状态）
  grab_window.py     截取游戏窗口客户区（采样用）
  grab_app.py        截取指南窗口（检查界面用）
  game_click.py      向游戏窗口发送真实鼠标/键盘（仅开发采样联调，指南运行时不使用）
tests/test_core.py   13 个单元测试（不依赖游戏/网络）
data/                本地缓存与别名（gitignore）
samples/             实机截图样本（gitignore）
```

常用命令：

```bat
python -m unittest discover -s tests -v      :: 单元测试
python tools/offline_test.py                 :: 离线检测 samples 里的实机截图
python tools/ui_snapshot.py                  :: 离线渲染界面状态到 samples/ui/
python tools/fetch_guide.py --show           :: 抓取并打印解析摘要
```

---

## 已验证（2026-12-19 实机，游戏 2.41.13，窗口 2035×1146）

- 大厅点「战术教材」→ 列表页：标题「塔洛斯战术教材」+「活动 还剩25天」、3×3 九宫格（8、9 关已通关）
- 点第 1 关 → 弹窗「关卡1 普通」、初始 SP 8 / 回合内回复 0（与攻略 `spSetting` 一致）
- 规划画面 `TURN. 1` → 点 BATTLE 后（约 17s 回合结算）回到规划画面 `TURN. 3`：与攻略回合 1 / 3 一致；第 1 关三单位 `r1c2/r1c3/r1c4` 与游戏画面上「艾尼尔→卢班希亚→莱维亚」的斜向排列一致
- 端到端：关卡列表 → 弹窗识别「第 1 关」→ 概览 → 点战斗 → 规划 TURN.1 自动跳「第 1 关 · 回合 1」→ 点 BATTLE 期间状态「战斗中」→ TURN.3 自动跳「第 1 关 · 回合 3」
- 手动模式：点「回合 3」出现手动横幅并停跟随 → 点「恢复自动跟随」回到当前 TURN.1 卡片
- 刷新：点「刷新」进度提示 → 重新抓取 9 关数据 → 状态恢复
- 窗口吸附：游戏窗口在 (508,121) 宽 2035 时，指南 420 宽自动贴左侧 (82,121)；游戏窗口在 x=337 时自动收窄为 330 宽贴左侧
- 离线：13 个单元测试通过；`tools/offline_test.py` 对 6 张实机截图检测结果正确

样本截图（`samples/`，已被 gitignore）：`01_lobby.png`、`02_stage_list.png`、`03_stage_popup.png`、`04_planning_turn1.png`、`05_planning_turn3.png`、`06_defeat.png`、`guide_ui*.png`、`e2e_*.png`、`ui/*.png`。

---

## 待实机校准 / 已知限制

1. **摆位网格的行方向**：卡片按 gamekee 模拟器的 4 列 × 3 行网格原样展示（列 1→4 左到右、行 1→3 上到下）。第 1 关验证了「同一行内列 2→3→4 的斜向关系」与游戏一致；**行 1/2/3 与游戏内三条车道（上/中/下）的对应关系尚未用多行站位关卡逐一核对**（建议下次用第 3 关或第 5 关对照一次；若需翻转只改 `render`/`BoardWidget` 的映射即可）。
2. **两位数回合**：当前赛季最多到回合 13，`TURN. 10~13` 未实机采样（OCR 已做 `O→0 / I→1 / S→5` 纠错）；若识别不稳可再加数字模板匹配。
3. **赛季换盘**：当前赛季为 3×3（9 关）。换 4×4（16 关）/5×5（25 关）后：关卡号来自弹窗、回合来自胶囊，识别逻辑不依赖棋盘尺寸；但列表页固定 ROI 只验证过 3×3 左上标题区域，**4×4/5×5 未实机验证**（关卡格点击由玩家自己操作，程序不点击）。
4. **仅简体中文**；游戏 UI 大改版或换语言可能导致 OCR 失效（ROI 集中在 `recognition/detector.py: ROIS`，可重新标定）。
5. **启动时已在关卡内**：没经过选关弹窗 → 关卡未知，不猜测；在关卡列表点一下目标关卡或手动选关即可。
6. **战斗动画/胜利/失败/结算页**：不识别具体画面，状态保持「战斗中」，卡片保留最后一次回合；下一个规划画面出现时恢复跟随。
7. **注释解析是规则式**：作者写法变化时对应爆发/SP 不会结构化，但原文始终完整显示；别名表偶尔需要手动补。
8. gamekee 接口为前端逆向的非公开契约，WAF/字段可能变化；失败时程序保留本地缓存并在顶部黄条提示。
9. 本程序**只读不操作游戏**；`tools/game_click.py` 仅用于开发期实机采样与联调。

---

## 后续可做

- 用第 3/5 关实机对照并固化 4×3 网格方向（或加「视角翻转」开关）
- 4×4 / 5×5 赛季盘面与两位数回合实机采样
- 托盘图标/全局快捷键显示隐藏、打包成免 Python 的 exe（PyInstaller）
- 多套阵容方案切换（当前每个 tab 只取第一套 `battle-array`，本期均为单套）
- 攻略版本差异提示（`logList` 历史版本）
