"""Trạng thái thiết bị ESP32 và hàng đợi lệnh điều khiển từ web.

Lưu trong bộ nhớ của tiến trình: đủ cho 1 instance. Nếu chạy nhiều worker/instance
thì chuyển sang Redis hoặc bảng DB (giao diện của lớp này giữ nguyên).
"""
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from ..core.config import settings
from ..schemas.device import DeviceCommand, DeviceStatus, Heartbeat


@dataclass
class _Device:
    hb: Heartbeat
    last_seen: float
    commands: deque = field(default_factory=deque)   # (hạn_dùng, DeviceCommand)
    offline_notified: bool = False                   # đã báo "mất kết nối" cho đợt offline hiện tại
    door: int | None = None                          # cảm biến cửa: 1 mở, 0 đóng, None = chưa biết / không có cảm biến
    door_open_since: float | None = None
    held_notified: bool = False                      # đã báo "cửa mở quá lâu" cho lần mở hiện tại
    last_relay_on: float = 0.0                       # lần cuối relay còn mở khóa (để phân biệt mở hợp lệ với cạy cửa)
    last_forced_alert: float | None = None           # lần cuối báo cạy cửa (chống dồn cảnh báo khi cửa rung)


class DeviceRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._devices: dict[str, _Device] = {}

    def heartbeat(self, hb: Heartbeat, events: list[str] | None = None) -> list[DeviceCommand]:
        """Cập nhật trạng thái và trả các lệnh còn hạn đang chờ thiết bị này.

        Nếu truyền `events`, các chuyển trạng thái đáng báo được thêm vào: "online" (lần đầu thấy thiết bị hoặc
        kết nối lại sau khi mất) và "lockout" (vừa chuyển sang khóa tạm)."""
        now = time.time()
        with self._lock:
            dev = self._devices.get(hb.device_id)
            if dev is None:
                dev = self._devices[hb.device_id] = _Device(hb=hb, last_seen=now)
                prev_state, was_offline = "", True
            else:
                prev_state = dev.hb.state
                was_offline = dev.offline_notified or now - dev.last_seen > settings.device_offline_after_s
            prev_relay = 0 if prev_state == "" else dev.hb.relay
            if events is not None:
                if was_offline:
                    events.append("online")
                if hb.state == "LOCKOUT" and prev_state != "LOCKOUT":
                    events.append("lockout")
                if hb.relay != prev_relay:     # relay thật sự đóng / nhả (khác với "xác thực thành công")
                    events.append("door_unlocked" if hb.relay else "door_locked")
            if hb.relay or prev_relay:
                dev.last_relay_on = now
            if hb.door is not None:
                self._door(dev, hb, now, events)
            dev.hb, dev.last_seen, dev.offline_notified = hb, now, False
            pending = [cmd for expires, cmd in dev.commands if expires > now]
            dev.commands.clear()
            return pending

    @staticmethod
    def _door(dev: "_Device", hb: Heartbeat, now: float, events: list[str] | None) -> None:
        """Cánh cửa mở khi khóa đang đóng (quá thời gian ân hạn sau lần mở khóa gần nhất) = cạy cửa.
        Mở lâu hơn door_open_alert_s thì báo một lần cho mỗi lần mở."""
        prev, dev.door = dev.door, hb.door
        out = events if events is not None else []
        if hb.door and not prev:
            dev.door_open_since, dev.held_notified = now, False
            if prev == 0:                              # lần đầu thấy thiết bị: chỉ ghi nhận trạng thái, không báo
                out.append("door_opened")
                cooled = dev.last_forced_alert is None or now - dev.last_forced_alert >= settings.door_forced_cooldown_s
                if not hb.relay and now - dev.last_relay_on > settings.door_forced_grace_s and cooled:
                    dev.last_forced_alert = now
                    out.append("door_forced")
        elif not hb.door and prev:
            dev.door_open_since = None
            out.append("door_closed")
        if hb.door and dev.door_open_since and not dev.held_notified and now - dev.door_open_since >= settings.door_open_alert_s:
            dev.held_notified = True
            out.append("door_held_open")

    def pop_newly_offline(self) -> list[str]:
        """Các thiết bị vừa quá hạn heartbeat kể từ lần gọi trước (mỗi đợt offline chỉ trả một lần)."""
        now, gone = time.time(), []
        with self._lock:
            for device_id, dev in self._devices.items():
                if not dev.offline_notified and now - dev.last_seen > settings.device_offline_after_s:
                    dev.offline_notified = True
                    gone.append(device_id)
        return gone

    def is_online(self, device_id: str) -> bool:
        with self._lock:
            dev = self._devices.get(device_id)
            return bool(dev) and time.time() - dev.last_seen <= settings.device_offline_after_s

    def enqueue(self, device_id: str, command: DeviceCommand) -> bool:
        """Đưa lệnh vào hàng đợi. Trả False nếu thiết bị chưa từng/không còn kết nối."""
        if not self.is_online(device_id):
            return False
        with self._lock:
            self._devices[device_id].commands.append((time.time() + settings.command_ttl_s, command))
        return True

    def statuses(self) -> list[DeviceStatus]:
        now = time.time()
        with self._lock:
            out = []
            for device_id, dev in sorted(self._devices.items()):
                age = now - dev.last_seen
                out.append(DeviceStatus(
                    device_id=device_id, online=age <= settings.device_offline_after_s, last_seen_s=int(age),
                    state=dev.hb.state, relay=dev.hb.relay, rssi=dev.hb.rssi, uptime_s=dev.hb.uptime_s,
                    ip=dev.hb.ip, tries=dev.hb.tries, door=dev.door))
            return out

    def clear(self) -> None:
        with self._lock:
            self._devices.clear()


registry = DeviceRegistry()
