"""最小 WebSocket 服务端（stdlib 实现），给 OASX 界面推送状态/日志。

OASX 的协议（从 lib/service/script_service.dart 读出）：
- 客户端发文本帧：`start` / `stop` / `get_state`
- 服务端推：
  · 纯文本行 = 日志（界面直接 append 到日志面板）
  · JSON：`{"state": "running"|"idle"}`、`{"schedule": {...}}`（可选）

实现要点：ThreadingHTTPServer 每条连接一个线程，所以在 do_GET 里做 101 握手后
直接进入该连接的循环即可（阻塞不影响其它请求）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import time

MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def handshake_response(key: str) -> bytes:
    """根据 Sec-WebSocket-Key 生成 101 响应头。"""
    accept = base64.b64encode(hashlib.sha1((key + MAGIC).encode()).digest()).decode()
    return (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
    ).encode()


def encode_text(payload: str) -> bytes:
    """服务端→客户端：不加掩码的文本帧。"""
    data = payload.encode("utf-8")
    header = bytearray([0x81])
    length = len(data)
    if length < 126:
        header.append(length)
    elif length < (1 << 16):
        header.append(126)
        header += struct.pack(">H", length)
    else:
        header.append(127)
        header += struct.pack(">Q", length)
    return bytes(header) + data


def read_frame(sock):
    """读一帧客户端消息（带掩码）；返回 (opcode, payload) 或 (None, None)。"""
    try:
        first = sock.recv(2)
        if len(first) < 2:
            return None, None
        opcode = first[0] & 0x0F
        masked = first[1] & 0x80
        length = first[1] & 0x7F
        if length == 126:
            length = struct.unpack(">H", sock.recv(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", sock.recv(8))[0]
        mask = sock.recv(4) if masked else b"\x00\x00\x00\x00"
        payload = bytearray()
        while len(payload) < length:
            chunk = sock.recv(length - len(payload))
            if not chunk:
                break
            payload += chunk
        if masked:
            payload = bytearray(b ^ mask[i % 4] for i, b in enumerate(payload))
        return opcode, bytes(payload)
    except OSError:
        return None, None


def serve_connection(sock, name: str, on_message) -> None:
    """连接循环：处理客户端消息 + 定时推送状态/日志。"""
    last_push = 0.0
    sock.settimeout(1.0)
    while True:
        try:
            opcode, payload = read_frame(sock)
        except Exception:  # noqa: BLE001
            break
        if opcode is None:
            continue
        if opcode == 0x8:  # close
            break
        if opcode in (0x1, 0x2) and payload:
            text = payload.decode("utf-8", "replace").strip()
            try:
                reply = on_message(name, text)
            except Exception as error:  # noqa: BLE001
                reply = [f'error: {error!r}']
            for line in reply or []:
                sock.sendall(encode_text(line))
        now = time.time()
        if now - last_push >= 2.0:
            last_push = now
            try:
                for line in on_message(name, "__tick__") or []:
                    sock.sendall(encode_text(line))
            except Exception:  # noqa: BLE001
                break
    try:
        sock.close()
    except OSError:
        pass
