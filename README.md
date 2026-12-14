[Uploading README.md…]()
# -# 假时钟（Fake Clock）

一个用于**自有软件时间逻辑测试**的 Windows 桌面工具。它提供一个可手动设定、可推进的“假时间”，并通过本地只读接口对外提供该时间，方便你在自己开发的应用中验证试用期、定时任务、超时逻辑等行为。

> **合规声明**：本项目仅用于你**自己开发或有权修改、测试**的软件。禁止用于绕过任何第三方商业软件的试用期或授权保护。本地时间接口只读、仅监听 `127.0.0.1`，不会注入、劫持或修改任何其他进程。

## 功能

- 设定假日期 / 假时间，一键设为真实此刻
- 按 `+1 小时 / +1 天 / +30 天` 推进时间
- 试用期场景演示：安装日期、试用天数、剩余天数、过期状态
- 开机自动启动开关（写入当前用户的注册表启动项）
- 本地时间接口（HTTP + 共享文件），供自研应用读取假时间
- 设置本地保存，重启后恢复

## 环境要求

- Windows 10 / 11
- Python 3.10+（开发/打包用；运行 exe 不需要 Python）
- 依赖：PySide6、PyInstaller（见 `requirements.txt`）

## 快速开始

### 方式一：直接运行（源码）

```bash
pip install -r requirements.txt
python main.py
```

### 方式二：打包为 exe

```bash
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "假时钟" main.py
```

生成的 `dist/假时钟.exe` 可直接双击运行，无需 Python 环境。

## 本地时间接口

勾选界面中的“启用本地时间接口”后：

- HTTP：`GET http://127.0.0.1:17890/now`（端口可在界面修改）
- 共享文件：`%APPDATA%\FakeClock\shared_time.json`

返回示例：

```json
{
  "fakeTime": "2026-01-01 09:00:00",
  "fakeTimeIso": "2026-01-01T09:00:00",
  "fakeUnix": 1767248400,
  "trialStatus": "试用中，未过期",
  "remainingDays": 30,
  "expireDate": "2026-01-31",
  "updatedAt": "2026-01-01T09:00:00"
}
```

自研应用侧如何接入（Python / C# / Java 示例）见 `examples/` 目录。

## 目录结构

```
.
├── main.py                 # 主程序
├── requirements.txt        # Python 依赖
├── examples/               # 自研应用对接示例
├── .gitignore
├── LICENSE
└── README.md
```

## 许可

MIT License，详见 `LICENSE`。
