"""启动 Fix Master:  python run.py [--host 127.0.0.1] [--port 8765] [--open-browser]"""
import argparse
import threading
import webbrowser

import uvicorn

from workbench.app import create_app


def main() -> None:
    ap = argparse.ArgumentParser(description="Fix Master 工作台")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机；0.0.0.0 会暴露给局域网，请谨慎）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open-browser", action="store_true", help="启动后自动打开浏览器")
    ap.add_argument("--data-dir", default=None, help="配置/快照目录（默认 ./data）")
    a = ap.parse_args()
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '::') else a.host}:{a.port}"
    print("=" * 56)
    print(f"  Fix Master 已启动  →  {url}")
    if a.host not in ("127.0.0.1", "localhost"):
        print("  ⚠ 警告：当前监听非本机地址，局域网内任何人都可操控目标机！")
    print("=" * 56)
    if a.open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(a.data_dir), host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
