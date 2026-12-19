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
| `ui/*.png` | `tools/ui_snapshot.py` 离线渲染的界面状态 | 420×850 |

离线验证：`python tools/offline_test.py`
