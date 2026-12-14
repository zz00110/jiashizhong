import json
import math
import os
import sys
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import winreg
except ImportError:  # 非 Windows 环境下仅影响开机自启功能
    winreg = None

from PySide6.QtCore import QDate, QTime, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDateEdit,
    QFrame,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "假时钟"
APP_VERSION = "v1.2"
STATE_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "FakeClock"
STATE_FILE = STATE_DIR / "state.json"
SHARED_FILE = STATE_DIR / "shared_time.json"
AUTOSTART_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "FakeClock"
DEFAULT_PORT = 17890

# 供外部自研应用读取的时间快照，仅包含时间信息，不含任何控制指令
_snapshot_lock = threading.Lock()
_snapshot = {}
_http_server = None
_http_thread = None


def launch_command():
    """返回写入开机自启注册表用的启动命令。"""
    if getattr(sys, "frozen", False):
        return '"{}"'.format(sys.executable)
    script = str(Path(__file__).resolve())
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    interpreter = str(pythonw) if pythonw.exists() else sys.executable
    return '"{}" "{}"'.format(interpreter, script)


def is_autostart_enabled():
    if winreg is None:
        return False
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_PATH, 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, AUTOSTART_NAME)
            return True
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False


def set_autostart(enabled):
    """开启/关闭当前用户的开机自启。"""
    if winreg is None:
        raise RuntimeError("仅 Windows 支持开机自启")
    if enabled:
        key = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, AUTOSTART_PATH, 0, winreg.KEY_SET_VALUE
        )
        try:
            winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, launch_command())
        finally:
            winreg.CloseKey(key)
    else:
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, AUTOSTART_PATH, 0, winreg.KEY_SET_VALUE
            )
            try:
                winreg.DeleteValue(key, AUTOSTART_NAME)
            finally:
                winreg.CloseKey(key)
        except FileNotFoundError:
            pass


def fmt_datetime(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def update_snapshot(data):
    global _snapshot
    with _snapshot_lock:
        _snapshot = dict(data)
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        SHARED_FILE.write_text(
            json.dumps(_snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


class _TimeRequestHandler(BaseHTTPRequestHandler):
    """只提供 GET /now 与 GET /，返回当前假时间快照；只监听本机回环地址。"""

    def _send_payload(self):
        with _snapshot_lock:
            body = json.dumps(_snapshot, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/now", "/time"):
            self._send_payload()
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        pass  # 静默，避免刷屏


def start_http_server(port):
    global _http_server, _http_thread
    stop_http_server()
    server = ThreadingHTTPServer(("127.0.0.1", port), _TimeRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _http_server = server
    _http_thread = thread


def stop_http_server():
    global _http_server, _http_thread
    if _http_server is not None:
        try:
            _http_server.shutdown()
            _http_server.server_close()
        except Exception:
            pass
        _http_server = None
        _http_thread = None


class FakeClockWindow(QWidget):
    def __init__(self):
        super().__init__()
        self._updating = False
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.setMinimumWidth(520)
        self.setStyleSheet(
            """
            QWidget { background: #f5f7fa; color: #1f2329; }
            QLabel { font-family: 'Microsoft YaHei'; }
            QFrame#card { background: #ffffff; border: 1px solid #e5e8eb; border-radius: 10px; }
            QFrame#clock { background: #f2f7ff; border: 1px solid #cfe0ff; border-radius: 10px; }
            QPushButton {
                font-family: 'Microsoft YaHei'; font-size: 10pt;
                padding: 7px 12px; border: 1px solid #dcdfe6;
                border-radius: 6px; background: #ffffff;
            }
            QPushButton:hover { background: #f2f3f5; }
            QPushButton#primary { background: #1769e0; color: #ffffff; border-color: #1769e0; }
            QDateEdit, QTimeEdit, QSpinBox {
                font-family: 'Microsoft YaHei'; font-size: 10pt;
                padding: 5px; border: 1px solid #dcdfe6; border-radius: 6px;
                background: #ffffff;
            }
            """
        )
        self._build_ui()
        self.autostart_check.setChecked(is_autostart_enabled())
        self._load_state()
        self._wire_signals()
        self._recompute()
        self._refresh_endpoint_label()
        if self.bridge_check.isChecked():
            self._start_bridge()

        self.real_timer = QTimer(self)
        self.real_timer.timeout.connect(self._update_real_time)
        self.real_timer.start(1000)
        self._update_real_time()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        title = QLabel(APP_NAME)
        title.setFont(QFont("Microsoft YaHei", 20, QFont.Bold))
        subtitle = QLabel("可控时间源，用于自有软件的时间逻辑自测")
        subtitle.setStyleSheet("color: #646a73;")
        root.addWidget(title)
        root.addWidget(subtitle)

        clock_card = QFrame()
        clock_card.setObjectName("clock")
        clock_layout = QVBoxLayout(clock_card)
        clock_layout.setContentsMargins(18, 18, 18, 18)
        clock_layout.setSpacing(6)
        clock_label = QLabel("当前假时间")
        clock_label.setStyleSheet("color: #646a73;")
        self.fake_time_label = QLabel()
        self.fake_time_label.setFont(QFont("Consolas", 22, QFont.Bold))
        self.fake_time_label.setStyleSheet("color: #1769e0;")
        self.real_time_label = QLabel()
        self.real_time_label.setStyleSheet("color: #8a9099;")
        clock_layout.addWidget(clock_label)
        clock_layout.addWidget(self.fake_time_label)
        clock_layout.addWidget(self.real_time_label)
        root.addWidget(clock_card)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(18, 18, 18, 18)
        settings_layout.setSpacing(10)

        section1 = QLabel("设置假时间")
        section1.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        settings_layout.addWidget(section1)

        form1 = QFormLayout()
        self.date_edit = QDateEdit()
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setCalendarPopup(True)
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm:ss")
        form1.addRow("假日期", self.date_edit)
        form1.addRow("假时间", self.time_edit)
        settings_layout.addLayout(form1)

        button_row = QHBoxLayout()
        self.now_button = QPushButton("真实此刻")
        self.now_button.setObjectName("primary")
        self.plus_hour_button = QPushButton("+1 小时")
        self.plus_day_button = QPushButton("+1 天")
        self.plus_30_button = QPushButton("+30 天")
        for button in (self.now_button, self.plus_hour_button, self.plus_day_button, self.plus_30_button):
            button_row.addWidget(button)
        settings_layout.addLayout(button_row)

        autostart_row = QHBoxLayout()
        self.autostart_check = QCheckBox("开机自动启动（登录后直接运行本程序）")
        self.autostart_check.setStyleSheet("font-family: 'Microsoft YaHei'; font-size: 10pt;")
        autostart_row.addWidget(self.autostart_check)
        settings_layout.addLayout(autostart_row)
        root.addWidget(settings_card)

        trial_card = QFrame()
        trial_card.setObjectName("card")
        trial_layout = QVBoxLayout(trial_card)
        trial_layout.setContentsMargins(18, 18, 18, 18)
        trial_layout.setSpacing(10)

        section2 = QLabel("试用期场景演示")
        section2.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        trial_layout.addWidget(section2)

        form2 = QFormLayout()
        self.install_date_edit = QDateEdit()
        self.install_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.install_date_edit.setCalendarPopup(True)
        self.trial_days_spin = QSpinBox()
        self.trial_days_spin.setRange(1, 3650)
        form2.addRow("安装日期", self.install_date_edit)
        form2.addRow("试用天数", self.trial_days_spin)
        trial_layout.addLayout(form2)

        self.status_label = QLabel()
        self.status_label.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        self.remaining_label = QLabel()
        self.expire_label = QLabel()
        self.remaining_label.setStyleSheet("color: #646a73;")
        self.expire_label.setStyleSheet("color: #646a73;")
        trial_layout.addWidget(self.status_label)
        trial_layout.addWidget(self.remaining_label)
        trial_layout.addWidget(self.expire_label)
        root.addWidget(trial_card)

        bridge_card = QFrame()
        bridge_card.setObjectName("card")
        bridge_layout = QVBoxLayout(bridge_card)
        bridge_layout.setContentsMargins(18, 18, 18, 18)
        bridge_layout.setSpacing(10)

        section3 = QLabel("应用对接设置（供自研应用读取假时间）")
        section3.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        bridge_layout.addWidget(section3)

        self.bridge_check = QCheckBox("启用本地时间接口（仅监听 127.0.0.1）")
        self.bridge_check.setStyleSheet("font-family: 'Microsoft YaHei'; font-size: 10pt;")
        bridge_layout.addWidget(self.bridge_check)

        form3 = QFormLayout()
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(DEFAULT_PORT)
        form3.addRow("端口", self.port_spin)
        bridge_layout.addLayout(form3)

        self.endpoint_label = QLabel()
        self.endpoint_label.setStyleSheet("color: #1769e0; font-family: 'Consolas';")
        self.endpoint_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bridge_layout.addWidget(self.endpoint_label)

        bridge_btn_row = QHBoxLayout()
        self.copy_endpoint_button = QPushButton("复制接口地址")
        self.open_shared_button = QPushButton("打开快照文件位置")
        bridge_btn_row.addWidget(self.copy_endpoint_button)
        bridge_btn_row.addWidget(self.open_shared_button)
        bridge_btn_row.addStretch(1)
        bridge_layout.addLayout(bridge_btn_row)

        bridge_hint = QLabel(
            "对接方式：自研应用可 GET http://127.0.0.1:<端口>/now 取 JSON，"
            "或读取快照文件 shared_time.json。本接口只读、仅限本机，"
            "不会劫持或修改任何第三方进程。"
        )
        bridge_hint.setWordWrap(True)
        bridge_hint.setStyleSheet("color: #8a9099; font-size: 9pt;")
        bridge_layout.addWidget(bridge_hint)
        root.addWidget(bridge_card)

        action_row = QHBoxLayout()
        self.copy_button = QPushButton("复制假时间")
        self.reset_button = QPushButton("重置")
        self.hint_label = QLabel()
        self.hint_label.setStyleSheet("color: #8a9099;")
        action_row.addWidget(self.copy_button)
        action_row.addWidget(self.reset_button)
        action_row.addStretch(1)
        action_row.addWidget(self.hint_label)
        root.addLayout(action_row)

        notice = QLabel(
            "合规说明：本程序仅用于自研软件或有权测试代码的时间逻辑验证，"
            "禁止用于绕过第三方商业软件的试用期或授权保护。"
        )
        notice.setWordWrap(True)
        notice.setStyleSheet("color: #8a9099; font-size: 9pt;")
        root.addWidget(notice)

    def _wire_signals(self):
        self.date_edit.dateChanged.connect(lambda: self._on_change())
        self.time_edit.timeChanged.connect(lambda: self._on_change())
        self.install_date_edit.dateChanged.connect(lambda: self._on_change())
        self.trial_days_spin.valueChanged.connect(lambda: self._on_change())
        self.now_button.clicked.connect(self._set_to_now)
        self.plus_hour_button.clicked.connect(lambda: self._advance(hours=1))
        self.plus_day_button.clicked.connect(lambda: self._advance(days=1))
        self.plus_30_button.clicked.connect(lambda: self._advance(days=30))
        self.copy_button.clicked.connect(self._copy_fake_time)
        self.reset_button.clicked.connect(self._reset)
        self.autostart_check.toggled.connect(self._on_autostart_toggled)
        self.bridge_check.toggled.connect(self._on_bridge_toggled)
        self.port_spin.valueChanged.connect(self._on_port_changed)
        self.copy_endpoint_button.clicked.connect(self._copy_endpoint)
        self.open_shared_button.clicked.connect(self._open_shared)

    def _load_state(self):
        now = datetime.now()
        state = {}
        try:
            if STATE_FILE.exists():
                state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {}

        fake = self._parse_datetime(
            state.get("fakeDate", now.strftime("%Y-%m-%d")),
            state.get("fakeTime", now.strftime("%H:%M:%S")),
        )
        install = QDate.fromString(
            state.get("installDate", now.strftime("%Y-%m-%d")), "yyyy-MM-dd"
        )
        if not install.isValid():
            install = QDate.currentDate()
        days = int(state.get("trialDays", 30) or 30)
        port = int(state.get("bridgePort", DEFAULT_PORT) or DEFAULT_PORT)
        if not 1024 <= port <= 65535:
            port = DEFAULT_PORT
        bridge_enabled = bool(state.get("bridgeEnabled", False))

        self._updating = True
        self.date_edit.setDate(QDate(fake.year, fake.month, fake.day))
        self.time_edit.setTime(QTime(fake.hour, fake.minute, fake.second))
        self.install_date_edit.setDate(install)
        self.trial_days_spin.setValue(days)
        self.port_spin.setValue(port)
        self.bridge_check.setChecked(bridge_enabled)
        self._updating = False

    def _save_state(self):
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            data = {
                "fakeDate": self.date_edit.date().toString("yyyy-MM-dd"),
                "fakeTime": self.time_edit.time().toString("HH:mm:ss"),
                "installDate": self.install_date_edit.date().toString("yyyy-MM-dd"),
                "trialDays": self.trial_days_spin.value(),
                "bridgeEnabled": self.bridge_check.isChecked(),
                "bridgePort": self.port_spin.value(),
            }
            STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _parse_datetime(self, date_text, time_text):
        date = QDate.fromString(date_text, "yyyy-MM-dd")
        time = QTime.fromString(time_text, "HH:mm:ss")
        if not date.isValid():
            date = QDate.currentDate()
        if not time.isValid():
            time = QTime(0, 0, 0)
        return datetime(date.year(), date.month(), date.day(), time.hour(), time.minute(), time.second())

    def _fake_datetime(self):
        d = self.date_edit.date()
        t = self.time_edit.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second())

    def _set_datetime(self, dt):
        self._updating = True
        self.date_edit.setDate(QDate(dt.year, dt.month, dt.day))
        self.time_edit.setTime(QTime(dt.hour, dt.minute, dt.second))
        self._updating = False
        self._recompute()

    def _on_change(self):
        if self._updating:
            return
        self._recompute()

    def _recompute(self):
        fake = self._fake_datetime()
        install_date = self.install_date_edit.date()
        install = datetime(install_date.year(), install_date.month(), install_date.day())
        expire = install + timedelta(days=self.trial_days_spin.value())
        diff_seconds = (expire - fake).total_seconds()
        remaining = math.ceil(diff_seconds / 86400)

        if remaining > 0:
            status, color = "试用中，未过期", "#2e7d32"
            remaining_text = f"剩余 {remaining} 天"
        elif remaining == 0:
            status, color = "今天到期", "#b26a00"
            remaining_text = "剩余 0 天"
        else:
            status, color = "试用期已结束", "#c62828"
            remaining_text = f"已过期 {abs(remaining)} 天"

        self.fake_time_label.setText(fmt_datetime(fake))
        self.status_label.setText(status)
        self.status_label.setStyleSheet(f"color: {color};")
        self.remaining_label.setText(remaining_text)
        self.expire_label.setText("到期日：" + expire.strftime("%Y-%m-%d"))
        self._save_state()
        update_snapshot({
            "fakeTime": fmt_datetime(fake),
            "fakeTimeIso": fake.isoformat(),
            "fakeUnix": int(fake.timestamp()),
            "trialStatus": status,
            "remainingDays": remaining,
            "expireDate": expire.strftime("%Y-%m-%d"),
            "updatedAt": datetime.now().isoformat(timespec="seconds"),
        })

    def _update_real_time(self):
        self.real_time_label.setText("真实时间：" + fmt_datetime(datetime.now()))

    def _set_to_now(self):
        self._set_datetime(datetime.now())

    def _advance(self, days=0, hours=0):
        self._set_datetime(self._fake_datetime() + timedelta(days=days, hours=hours))

    def _copy_fake_time(self):
        QApplication.clipboard().setText(self.fake_time_label.text())
        self.hint_label.setText("已复制")
        QTimer.singleShot(1500, lambda: self.hint_label.setText(""))

    def _reset(self):
        now = datetime.now()
        self._updating = True
        self.date_edit.setDate(QDate(now.year, now.month, now.day))
        self.time_edit.setTime(QTime(now.hour, now.minute, now.second))
        self.install_date_edit.setDate(QDate(now.year, now.month, now.day))
        self.trial_days_spin.setValue(30)
        self._updating = False
        self._recompute()
        self.hint_label.setText("已重置")
        QTimer.singleShot(1500, lambda: self.hint_label.setText(""))

    def _on_autostart_toggled(self, checked):
        try:
            set_autostart(checked)
            self.hint_label.setText("已开启开机自启" if checked else "已关闭开机自启")
        except Exception as exc:
            self.hint_label.setText("开机自启设置失败：" + str(exc))
            self._updating = True
            self.autostart_check.setChecked(not checked)
            self._updating = False
        QTimer.singleShot(2500, lambda: self.hint_label.setText(""))

    def _endpoint_url(self):
        return "http://127.0.0.1:{}/now".format(self.port_spin.value())

    def _refresh_endpoint_label(self):
        if self.bridge_check.isChecked():
            self.endpoint_label.setText("接口已启动：" + self._endpoint_url())
        else:
            self.endpoint_label.setText("接口未启动（勾选上方开关启用）")

    def _start_bridge(self):
        try:
            start_http_server(self.port_spin.value())
            self.hint_label.setText("本地时间接口已启动")
            self._refresh_endpoint_label()
        except Exception as exc:
            self.hint_label.setText("接口启动失败：" + str(exc))
            self._updating = True
            self.bridge_check.setChecked(False)
            self._updating = False
            self._refresh_endpoint_label()

    def _on_bridge_toggled(self, checked):
        if self._updating:
            return
        if checked:
            self._start_bridge()
        else:
            stop_http_server()
            self.hint_label.setText("本地时间接口已关闭")
            self._refresh_endpoint_label()
        self._save_state()

    def _on_port_changed(self, value):
        if self._updating or not self.bridge_check.isChecked():
            self._refresh_endpoint_label()
            return
        self._start_bridge()
        self._save_state()

    def _copy_endpoint(self):
        QApplication.clipboard().setText(self._endpoint_url())
        self.hint_label.setText("接口地址已复制")
        QTimer.singleShot(1500, lambda: self.hint_label.setText(""))

    def _open_shared(self):
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            QApplication.clipboard().setText(str(SHARED_FILE))
            self.hint_label.setText("快照文件路径已复制：" + str(SHARED_FILE))
        except Exception as exc:
            self.hint_label.setText("获取路径失败：" + str(exc))
        QTimer.singleShot(2500, lambda: self.hint_label.setText(""))

    def closeEvent(self, event):
        stop_http_server()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = FakeClockWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
