"""离线验证：用 samples/ 里的实机截图跑 检测器 + 状态平滑。

用法：python tools/offline_test.py [--frames 每帧重复次数]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bd2guide.recognition.detector import Detector  # noqa: E402
from bd2guide.recognition.tracker import Tracker  # noqa: E402

SEQUENCE = [
    ("01_lobby.png", "大厅"),
    ("02_stage_list.png", "关卡列表"),
    ("02_stage_list.png", "关卡列表(稳定)"),
    ("03_stage_popup.png", "选关弹窗-关卡1"),
    ("03_stage_popup.png", "选关弹窗-关卡1(稳定)"),
    ("04_planning_turn1.png", "规划画面 TURN.1"),
    ("04_planning_turn1.png", "规划画面 TURN.1(稳定)"),
    ("01_lobby.png", "过渡帧(模拟无信号)"),
    ("05_planning_turn3.png", "规划画面 TURN.3(第1帧)"),
    ("05_planning_turn3.png", "规划画面 TURN.3(稳定)"),
    ("02_stage_list.png", "返回关卡列表"),
]


def load(path: Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(path)
    return img


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=str(ROOT / "samples"))
    args = ap.parse_args()
    samples = Path(args.samples)

    detector = Detector()
    tracker = Tracker()
    t_now = 1000.0
    ok = True
    for fname, desc in SEQUENCE:
        path = samples / fname
        if not path.exists():
            print(f"[跳过] 缺少样本 {fname}")
            continue
        frame = load(path)
        t0 = time.time()
        det = detector.detect(frame)
        dt = (time.time() - t0) * 1000
        t_now += 0.35
        st = tracker.update(det, now=t_now)
        print(f"{desc:24s} {dt:5.0f}ms | turn={det.turn} stage={det.stage} title={det.title_seen} "
              f"days={det.period_days} => phase={st.phase:15s} stage={st.stage} turn={st.turn} "
              f"last={st.last_turn} changed(stage={st.stage_changed},turn={st.turn_changed})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
