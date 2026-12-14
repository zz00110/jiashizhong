"""自研应用读取假时钟的示例（Python）。

仅用于你自有软件的时间逻辑测试。运行前请在假时钟程序中勾选“启用本地时间接口”。
"""

import json
import os
import urllib.request
from datetime import datetime
from pathlib import Path

HOST = "127.0.0.1"
PORT = 17890
SHARED_FILE = Path(os.getenv("APPDATA", str(Path.home()))) / "FakeClock" / "shared_time.json"


def read_via_http():
    """方式一：通过本地 HTTP 接口读取（推荐）。"""
    with urllib.request.urlopen(f"http://{HOST}:{PORT}/now", timeout=2) as resp:
        return json.loads(resp.read().decode("utf-8"))


def read_via_file():
    """方式二：直接读取共享快照文件。"""
    return json.loads(SHARED_FILE.read_text(encoding="utf-8"))


def main():
    # 你的应用可通过一个开关决定用真实时间还是假时钟：
    # 生产环境用 datetime.now()，测试环境用下面的假时间。
    try:
        data = read_via_http()
        source = "HTTP"
    except Exception:
        try:
            data = read_via_file()
            source = "FILE"
        except Exception as exc:
            print("假时钟不可用，回退到真实时间：", exc)
            print("now =", datetime.now())
            return

    fake = datetime.fromisoformat(data["fakeTimeIso"])
    print(f"时间来源：{source}")
    print("假时间：", fake)
    print("试用状态：", data["trialStatus"], "| 剩余天数：", data["remainingDays"])


if __name__ == "__main__":
    main()
