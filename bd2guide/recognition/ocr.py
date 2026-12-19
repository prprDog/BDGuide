"""OCR 封装：只做单行文本识别（rec-only），速度快（~100ms/次）。"""
from __future__ import annotations

from typing import Optional


class RecOCR:
    """RapidOCR 的识别模型包装（懒加载）。"""

    def __init__(self) -> None:
        self._engine = None
        self._init_failed = False

    def _ensure(self) -> bool:
        if self._engine is not None:
            return True
        if self._init_failed:
            return False
        try:
            from rapidocr_onnxruntime import RapidOCR  # 延迟导入
            # 识别模型只跑单行小图：2 线程比默认（全部核心）更快且几乎不抢 CPU（实测 ~60ms vs 160-250ms）
            self._engine = RapidOCR(intra_op_num_threads=2)
            return True
        except Exception:
            self._init_failed = True
            return False

    def read(self, img_bgr) -> tuple[str, float]:
        """识别一张已裁好的单行文本图片，返回 (文本, 置信度)。失败返回 ("", 0.0)。"""
        if img_bgr is None or getattr(img_bgr, "size", 0) == 0:
            return "", 0.0
        if not self._ensure():
            return "", 0.0
        try:
            res, _ = self._engine(img_bgr, use_det=False, use_cls=False, use_rec=True)
        except Exception:
            return "", 0.0
        if not res:
            return "", 0.0
        first = res[0]
        if not first:
            return "", 0.0
        if isinstance(first, str):
            return first, 1.0
        try:
            return str(first[0]), float(first[1])
        except Exception:
            return "", 0.0
