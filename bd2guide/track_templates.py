"""沉浸模式格子跟踪内置模板：6 个内部十字交点的白色角标 mask 图案（标定帧尺度 27×27）。

由 tools/build_track_templates.py 从 samples/ 默认机位样本平均生成（uint8 zlib+base64）。
每个视角按 immersion._INNER_JUNCTIONS 顺序：(1,1),(2,1),(3,1),(1,2),(2,2),(3,2)。
"""
from __future__ import annotations

import base64
import zlib

import numpy as np

# 模板对应的参考半宽（与 immersion.ANCHOR_HALF_REF 一致）
ANCHOR_HALF_REF = 13.5
TEMPLATE_SHAPE = (27, 27)

_ENCODED = {
    "3d": (
        "eNqtV+11xSAIzURs4RZukTHcIluwhVs4BlWMCSrYJK2nPxrxAuLl423bRrSZKy1kkeK82c6PSpPY6GTUa7kMptmtgxIDguYN"
        "EUsvPbbfq/uuYwGWwEQdtjbbhfTFN1sWaBWM/h7qSWDLivnUzg8ylN+JvHm32zX6z3fab6+15Zwj4dQo8xrQ5T1g4Mw7uJSi"
        "zA6CvJrSCwgkBFVYPU3DPh8GyHooCgEJmSt/alCKRejddItgoiVYhNlYSNtbZWQlVl7+BQvI+KCy0L649qaqidCfTJdS5W5f"
        "2YvWY1zAGMCI15E5dCjCTBUfM5HSJMsEchtgIVmnFXZM9VIYExPwBpRoJi7aFeihGAAGZAH6erYBKyBGrPAaSAYygAoA2EcQ"
        "wAZgDGfGaTAbQOc68jQgzJUg25957/1Wk7AXAdsmrIkFXZDYXzj9lJjqLJU4DhnHknTAsM1rj5Es1teg9s9+SKWyKJHoPdnJ"
        "gcCiVWIDoMrlweL1FeZu24o7ve+tvzH7DyUf7fOr5tT/n9SeuiuWsZy1OjWtiq3xsIrsywizGEXS9n4tSvanUQSfjiK2uyWp"
        "yJ6b9slCMor5Pb0MMpwud04UulNP3mnFXfeS9HAr3c0G63pio6o0qSPdsSR295r/P2OTlRGLUcR2A7e3s4j77vjihZ+Y5sfQ"
        "RnV6MmTLijNa2G8F/mVVdevypM8U3DE9dzE3jbNYkpdbIw4tlqrfIUrg2Xnbj0QGHrUNn3MIuqs1VuA1h0jjpxbe30eW1BZ+"
        "axIpna8RMegBg8PD0w6HepwhBOMBQghqJri8ryvLEixTnIbaWWa8ZtZosqAAh3uQAA60lrIxJqPTZLdhVHu72trqHr6rJb/n"
        "8g+mlLac"
    ),
    "2d": (
        "eNrlloESwiAIhnlJXpKXpJg6QcRcVqvF3arzM4/9/iIAKZih/IImTka8hx+JESwHSoQAFUY7+BrkIHw8djFRj0guM8p/r6P+"
        "wdihYZybELsuxH7EZBGdb+xZ5c92lKhFxJweKmfyPpYlJUGUjmka24uNzNnm3f9IO9lWlVUKanaDOA/6csQEbn+rYjHytrB+"
        "NI61RtWDvRopX+gNV3yWnw7CMRos2EcQ+337IP2SjeKhd4mMD9AgLa7OnazuGlVj54RXUMqCphGqBekXynJ2sK4bKf33FauT"
        "egA80BH1pz9flvkXy/Il+g1c6DdwYF9lkC/pAWbSeHDwphO+uLGFiBakDXQYYYC2W672Gwp1JJSJPZQuIVAXIbfepRq+4gXu"
        "nW15D5yXZ6+FxaZ88MoDoYzyYORtEHnlFSrr6V2GjJoLxiMMUW2xGqQ7J4uSGjefdtCv"
    ),
}

_CACHE: dict = {}


def load_builtin_templates() -> dict:
    """返回 {"3d": {key: float32 mask}, "2d": {...}}；key 为 (k, m)。"""
    if _CACHE:
        return _CACHE
    from .immersion import _INNER_JUNCTIONS
    for view, b64 in _ENCODED.items():
        raw = zlib.decompress(base64.b64decode(b64))
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(
            (len(_INNER_JUNCTIONS), TEMPLATE_SHAPE[0], TEMPLATE_SHAPE[1]))
        _CACHE[view] = {
            key: (arr[i].astype(np.float32) / 255.0)
            for i, key in enumerate(_INNER_JUNCTIONS)
        }
    return _CACHE
