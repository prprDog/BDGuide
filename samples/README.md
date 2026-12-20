# samples

实机采样截图（被 `.gitignore` 忽略，仅本地保留），用于离线调识别器与检查界面。

| 文件 | 内容 | 客户区尺寸 |
|---|---|---|
| `01_lobby.png` | 大厅（右上角「战术教材」入口） | 2035×1146 |
| `02_stage_list.png` | 塔洛斯战术教材关卡列表（3×3，第 8/9 关已通关） | 2035×1146 |
| `03_stage_popup.png` | 选关弹窗「关卡1 普通」+ 战斗按钮 | 2035×1146 |
| `04_planning_turn1.png` | 第 1 关规划画面 TURN.1 | 2035×1146 |
| `05_planning_turn3.png` | 第 1 关规划画面 TURN.3（点 BATTLE 后） | 2035×1146 |
| `06_defeat.png` | DEFEAT 结算画面（返回 / 重新挑战） | 2035×1146 |
| `guide_ui*.png`、`e2e_*.png` | 指南窗口实机/联调截图 | 331/420×850 |
| `ui/*.png` | `tools/ui_snapshot.py` 离线渲染的界面状态（含 `costume_*` 服装攻略视图） | 420/330×850 |
| `char_01_enter.png` | 「更换角色」网格页（不触发服装攻略） | 2047×1155 |
| `char_02_detail.png` | 角色详情「信息」页（不触发服装攻略） | 2047×1155 |
| `char_03_costume.png` | 角色详情「服装」页：厄尔比斯「救赎之手 +5」，左下角「选择服装」 | 2047×1155 |
| `char_09_costume3.png` | 达非「暑假 +5」（多服装 chibi：暑假/另一套） | 2047×1155 |
| `char_10_costume4.png` | 达非「明月」（点击第二个 chibi 后左上角名称变化） | 2047×1155 |
| `e2e_costume_*.png` | 服装攻略实机联调（自动识别/换服装/手动/恢复） | 404×850 |
| `imm3d_s1..s9.png` | 9 关 3D 规划画面（沉浸模式 3D 通用格点标定用） | 1837×1037 |
| `imm_plan_2d.png`、`imm_stage2_2d.png` | 2D 俯视网格规划画面（2D 标定与视角判别样本） | 1837×1037 |
| `imm_preview_*.png` | `tools/imm_preview.py` 生成的沉浸蒙版叠加预览（`imm_preview_costume_*.png` 为服装页简略标签预览） | 1837×1037 / 2047×1155 |
| `role_app*.png`、`role_imm*.png`、`role_cur*.png` | 角色服装页沉浸标签实机联调截图（专家/忠直管家切换、信息页隐藏恢复） | 420×850 / 1885×1108 |
| `imm_live_full*.png` | 沉浸模式实机全屏截图（含点击穿透切 2D 视角） | 2560×1440 |
| `imm2d_game0.png`、`imm2d_game_now.png` | 2D 默认机位 / 拖动后（+26px）纯净游戏帧（内置模板生成与锚点验证） | 1837×1037 |
| `drag3_0..2.png`、`drag_plan0..5*.png` | 3D 默认机位 / 鼠标拖动后 / 2D 拖动前后样本（跟踪算法验证） | 1837×1037 |
| `drag2_*.png`、`live3_*`、`live4_*` | 拖动跟踪实机复测（沉浸蒙版叠加截屏，含 3D/2D 拖动帧序列） | 1837×1037 / 2560×1440 |

离线验证：`python tools/offline_test.py`
