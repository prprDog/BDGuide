"""PyInstaller 打包入口（等价于 python -m bd2guide）。"""
from bd2guide.app import main

if __name__ == "__main__":
    raise SystemExit(main())
