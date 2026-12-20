"""生成沉浸模式格子跟踪用的「内置白色角标模板」（bd2guide/track_templates.py）。

纯开发期工具（需要 samples/ 下的实机截图样本，样本不入 git）：
对同一机位（默认视角）的多张截图，在默认标定的 6 个内部交点处裁剪白色角标 mask，
取平均得到去除场景背景/偶发干扰的通用角标图案模板，用于：
- 首次进入规划画面时的格点初始捕获；
- 周期锚点校验（镜头复位 / 累计漂移纠正）；
- 帧间模板跟丢后的重捕获。

用法：python tools/build_track_templates.py [--write]
（不带 --write 只打印/验证；带 --write 覆盖写入 bd2guide/track_templates.py）
"""
from __future__ import annotations

import base64
import os
import sys
import zlib

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bd2guide import immersion as imm  # noqa: E402

SAMPLES = {
    "3d": [
        "imm3d_s1.png", "imm3d_s2.png", "imm3d_s3.png", "imm3d_s4.png", "imm3d_s5.png",
        "imm3d_s6.png", "imm3d_s7.png", "imm3d_s8.png", "imm3d_s9.png",
        "drag3_0.png", "drag_plan0.png",
    ],
    "2d": ["imm_plan_2d.png", "imm_stage2_2d.png", "imm2d_game0.png"],
}
OUT_PATH = os.path.join(ROOT, "bd2guide", "track_templates.py")


def _load_gray(path: str):
    import cv2
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def build(view: str):
    half_ref = imm.ANCHOR_HALF_REF
    stacks = {key: [] for key in imm._INNER_JUNCTIONS}
    used = []
    for name in SAMPLES[view]:
        path = os.path.join(ROOT, "samples", name)
        if not os.path.exists(path):
            print(f"  skip missing {name}")
            continue
        gray = _load_gray(path)
        H, W = gray.shape[:2]
        sx, sy = W / imm.REF_W, H / imm.REF_H
        half = int(round(half_ref * max(sx, sy)))
        lat = imm.default_lattice(view)
        wm = imm._white_mask(gray)
        ok = True
        for k, m in imm._INNER_JUNCTIONS:
            px = int(round(float(lat[m][k][0]) * sx))
            py = int(round(float(lat[m][k][1]) * sy))
            if px - half < 0 or py - half < 0 or px + half + 1 > W or py + half + 1 > H:
                ok = False
                break
            stacks[(k, m)].append(wm[py - half:py + half + 1, px - half:px + half + 1].copy())
        if ok:
            used.append(name)
    tpls = []
    for key in imm._INNER_JUNCTIONS:
        arrs = stacks[key]
        if not arrs:
            raise SystemExit(f"{view}: no sample for {key}")
        mean = np.stack(arrs).mean(axis=0)
        mean[mean < 0.12] = 0.0
        tpls.append(np.clip(mean * 255.0, 0, 255).astype(np.uint8))
    print(f"{view}: used {len(used)} samples {used}, shape {tpls[0].shape}")
    return np.stack(tpls)


def encode(arr: np.ndarray) -> str:
    comp = zlib.compress(arr.tobytes(), 9)
    return base64.b64encode(comp).decode("ascii")


def main() -> None:
    arr3 = build("3d")
    arr2 = build("2d")
    blobs = {"3d": encode(arr3), "2d": encode(arr2)}
    h, w = arr3.shape[1], arr3.shape[2]
    lines = [
        f'"""沉浸模式格子跟踪内置模板：6 个内部十字交点的白色角标 mask 图案（标定帧尺度 {h}×{w}）。',
        "",
        "由 tools/build_track_templates.py 从 samples/ 默认机位样本平均生成（uint8 zlib+base64）。",
        "每个视角按 immersion._INNER_JUNCTIONS 顺序：(1,1),(2,1),(3,1),(1,2),(2,2),(3,2)。",
        '"""',
        "from __future__ import annotations",
        "",
        "import base64",
        "import zlib",
        "",
        "import numpy as np",
        "",
        "# 模板对应的参考半宽（与 immersion.ANCHOR_HALF_REF 一致）",
        f"ANCHOR_HALF_REF = {imm.ANCHOR_HALF_REF}",
        f"TEMPLATE_SHAPE = ({h}, {w})",
        "",
        "_ENCODED = {",
    ]
    for view in ("3d", "2d"):
        b64 = blobs[view]
        chunks = [b64[i:i + 96] for i in range(0, len(b64), 96)]
        lines.append(f'    "{view}": (')
        for c in chunks:
            lines.append(f'        "{c}"')
        lines.append("    ),")
    lines += [
        "}",
        "",
        "_CACHE: dict = {}",
        "",
        "",
        "def load_builtin_templates() -> dict:",
        '    """返回 {"3d": {key: float32 mask}, "2d": {...}}；key 为 (k, m)。"""',
        "    if _CACHE:",
        "        return _CACHE",
        "    from .immersion import _INNER_JUNCTIONS",
        "    for view, b64 in _ENCODED.items():",
        "        raw = zlib.decompress(base64.b64decode(b64))",
        "        arr = np.frombuffer(raw, dtype=np.uint8).reshape(",
        "            (len(_INNER_JUNCTIONS), TEMPLATE_SHAPE[0], TEMPLATE_SHAPE[1]))",
        "        _CACHE[view] = {",
        "            key: (arr[i].astype(np.float32) / 255.0)",
        "            for i, key in enumerate(_INNER_JUNCTIONS)",
        "        }",
        "    return _CACHE",
        "",
    ]
    text = "\n".join(lines)
    if "--write" in sys.argv:
        with open(OUT_PATH, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("wrote", OUT_PATH, len(text), "bytes")
    else:
        print("(dry run; pass --write to save)", len(text), "bytes")


if __name__ == "__main__":
    main()
