"""游戏内图标（角色头像 / 技能图标 / 击退图标）的缓存、收集与后台下载。

图标 URL 来自 gamekee 阵容模拟器数据（currentSkin.icon / skill_icon / repel 等）。
下载注意：cdnimg-v2.gamekee.com 对 https 不友好，统一把主机名改写为 cdnimg.gamekee.com，
并带浏览器图片请求头 + Referer https://www.gamekee.com/。
下载后统一转成 PNG（RGBA）存到 data/icons/<key>.png，之后离线可用。
"""
from __future__ import annotations

import hashlib
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Iterable, Optional

from PySide6.QtCore import QThread, Signal

from .store import ICONS_DIR

DOWNLOAD_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.gamekee.com/",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Sec-Fetch-Dest": "image",
    "Sec-Fetch-Mode": "no-cors",
    "Sec-Fetch-Site": "cross-site",
}


def fix_image_url(url: str) -> str:
    """把数据里的协议相对 / 被墙主机名的图片 URL 改写成可下载的 https 地址。"""
    if not url:
        return ""
    u = str(url).strip()
    if u.startswith("//"):
        u = "https:" + u
    u = u.replace("https://cdnimg-v2.gamekee.com/", "https://cdnimg.gamekee.com/")
    u = u.replace("http://cdnimg-v2.gamekee.com/", "https://cdnimg.gamekee.com/")
    return u


def icon_key(url: str) -> str:
    return hashlib.sha1(fix_image_url(url).encode("utf-8")).hexdigest()[:20]


def icon_path(url: str):
    return ICONS_DIR / (icon_key(url) + ".png")


def collect_urls(guide) -> list[str]:
    """收集攻略里用到的全部图标 URL（去重，保持出现顺序）。"""
    urls: list[str] = []
    for st in getattr(guide, "stages", []) or []:
        for r in st.rounds:
            for c in r.cells:
                if c.kind == "empty":
                    continue
                urls.extend([c.avatar_url, c.skill_icon_url, c.repel_url])
            for o in r.order:
                urls.extend([o.avatar_url, o.skill_icon_url, o.repel_url])
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        key = fix_image_url(u)
        if key and key not in seen:
            seen.add(key)
            out.append(u)
    return out


def missing_urls(urls: Iterable[str]) -> list[str]:
    return [u for u in urls if u and not icon_path(u).exists()]


def download_icon(url: str, timeout: float = 20.0) -> bool:
    """下载单个图标并保存为 160px 以内的 PNG。已存在则直接返回 True。"""
    target = icon_path(url)
    if target.exists():
        return True
    fixed = fix_image_url(url)
    if not fixed:
        return False
    try:
        import requests
        from io import BytesIO
        from PIL import Image

        r = requests.get(fixed, headers=DOWNLOAD_HEADERS, timeout=timeout)
        if r.status_code != 200 or not r.content or r.content[:1] == b"<":
            return False
        im = Image.open(BytesIO(r.content)).convert("RGBA")
        w, h = im.size
        longest = max(w, h)
        if longest > 160:
            s = 160 / longest
            im = im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
        ICONS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        im.save(tmp, format="PNG")
        tmp.replace(target)
        return True
    except Exception:
        return False


class IconDownloadThread(QThread):
    """后台并发下载缺失图标；每下好几个就通知界面重绘一次。"""

    icons_changed = Signal()
    finished_batch = Signal(int, int)  # (downloaded, failed)

    def __init__(self, urls: Iterable[str], max_workers: int = 6, parent=None) -> None:
        super().__init__(parent)
        self.urls = [u for u in urls if u]
        self.max_workers = max(1, int(max_workers))
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:  # noqa: D401
        ok = fail = 0
        done_since_emit = 0
        executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="bd2icon")
        try:
            pending = {executor.submit(download_icon, u) for u in self.urls}
            # 轮询式等待：既能及时通知界面，也能在关闭窗口时快速退出线程
            while pending and not self._stop:
                done, pending = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
                for fut in done:
                    try:
                        success = bool(fut.result())
                    except Exception:
                        success = False
                    if success:
                        ok += 1
                    else:
                        fail += 1
                    done_since_emit += 1
                if done_since_emit >= 4:
                    done_since_emit = 0
                    self.icons_changed.emit()
            for fut in pending:
                fut.cancel()
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        self.icons_changed.emit()
        self.finished_batch.emit(ok, fail)
