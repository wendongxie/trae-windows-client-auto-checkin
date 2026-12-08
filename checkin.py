# -*- coding: utf-8 -*-
"""
TRAE CN 每日签到（静默直连接口版）

只读取本机 TRAE 桌面客户端已保存的登录态，解密出 token 和设备号，
调用官方签到接口完成查询/领取。不修改客户端文件，不弹窗、不用浏览器。

用法：
    python checkin.py              # 查询，未签到则领取
    python checkin.py --verify     # 只查询，不领取（安全验证）
    python checkin.py --no-usage   # 不查询积分余额

注意：本项目仅供本人账号使用。使用前请阅读 README 中的合规与风险声明。
"""

import base64
import datetime
import hashlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from Crypto.Cipher import AES

VERSION = "1.0.0"
LOG_PATH = Path(__file__).resolve().parent / "checkin.log"

AUTH_KEY = "iCubeAuthInfo://icube.cloudide"
DEVICE_KEY = "aha.device.device_id"

# iCube 加密格式固定混淆字节（公开算法常量，不含用户数据）
URE = bytes([
    82, 9, 106, 213, 48, 54, 165, 56, 191, 64, 163, 158, 129, 243, 215, 251,
    124, 227, 57, 130, 155, 47, 255, 135, 52, 142, 67, 68, 196, 222, 233, 203,
    84, 123, 148, 50, 166, 194, 35, 61, 238, 76, 149, 11, 66, 250, 195, 78,
    8, 46, 161, 102, 40, 217, 36, 178, 118, 91, 162, 73, 109, 139, 209, 37,
])
DRE = bytes([
    31, 221, 168, 51, 136, 7, 199, 49, 177, 18, 16, 89, 39, 128, 236, 95,
    96, 81, 127, 169, 25, 181, 74, 13, 45, 229, 122, 159, 147, 201, 156, 239,
    160, 224, 59, 77, 174, 42, 245, 176, 200, 235, 187, 60, 131, 83, 153, 97,
    23, 43, 4, 126, 186, 119, 214, 38, 225, 105, 20, 99, 85, 33, 12, 125,
])

STATUS_URL = "https://api.trae.cn/trae/api/v2/ug/checkin_credits/status"
CLAIM_URL = "https://api.trae.cn/trae/api/v2/ug/checkin_credits/claim"
USAGE_URL = "https://api.trae.cn/trae/api/v2/pay/ide_user_ent_usage"

RATE_LIMIT_CODES = (9074, 429)
MAX_RETRIES = 10
BASE_SLEEP = 15
JITTER = 15
REQUEST_TIMEOUT = 25


def log(message: str) -> None:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {message}"
    print(line)
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def find_storage_path() -> Path:
    """兼容 TRAE CN 与 TRAE SOLO CN 的存储目录。"""
    appdata = Path(os.environ.get("APPDATA", ""))
    candidates = [
        appdata / "Trae CN" / "User" / "globalStorage" / "storage.json",
        appdata / "TRAE SOLO CN" / "User" / "globalStorage" / "storage.json",
    ]
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError(
        "未找到 TRAE 登录态。请先安装并登录 TRAE 桌面客户端，再运行本脚本。"
    )


def find_tiny_storage() -> Path:
    appdata = Path(os.environ.get("APPDATA", ""))
    candidates = [
        appdata / "Trae CN" / "aha" / "TinyStorage",
        appdata / "TRAE SOLO CN" / "aha" / "TinyStorage",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def icube_decrypt(b64: str) -> str:
    """解密 iCube 加密串：header[6] + key[32] + ciphertext。"""
    raw = bytearray(base64.b64decode(b64))
    if len(raw) < 6 + 32:
        raise ValueError("加密串长度异常")
    key = bytes(raw[6:38])
    sha = hashlib.sha512(key).digest()
    xor = bytes(a ^ b for a, b in zip(URE, DRE))
    derived = hashlib.sha512(sha + xor).digest()
    aes_key = derived[0:16]
    iv = derived[16:32]
    ciphertext = bytes(raw[38:])
    plain = AES.new(aes_key, AES.MODE_CBC, iv).decrypt(ciphertext)
    text = plain[64:].decode("utf-8", "ignore").rstrip("\x00").lstrip()
    # 解密明文可能带尾随噪声，截取第一个完整 JSON 对象
    if text.startswith("{"):
        depth = 0
        in_string = False
        escaped = False
        for i, ch in enumerate(text):
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return text[: i + 1]
    return text


def load_auth():
    storage_path = find_storage_path()
    storage = json.loads(storage_path.read_text(encoding="utf-8"))
    encrypted = storage.get(AUTH_KEY)
    if not encrypted:
        raise RuntimeError("NO_AUTH_DATA：登录态中未找到 iCubeAuthInfo")
    auth = json.loads(icube_decrypt(encrypted))
    token = auth.get("token")
    if not token:
        raise RuntimeError("NO_TOKEN：登录态中未找到 token")
    return auth, token


def load_device_id() -> str:
    try:
        tiny_path = find_tiny_storage()
        if not tiny_path:
            return ""
        tiny = json.loads(tiny_path.read_text(encoding="utf-8"))
        encrypted = tiny.get("tiny_storage_data", {}).get(DEVICE_KEY)
        if not encrypted:
            return ""
        info = json.loads(icube_decrypt(encrypted))
        return str(info.get("device_id_str", ""))
    except Exception:
        return ""


def post(url, headers, body, operation, max_retries=MAX_RETRIES):
    data = json.dumps(body).encode("utf-8")
    for attempt in range(1, max_retries + 1):
        try:
            request = urllib.request.Request(
                url, data=data, headers=headers, method="POST"
            )
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                parsed = json.loads(response.read().decode("utf-8"))
            # 限流码在 HTTP 200 的 body 里，不能只看 HTTP 状态
            if isinstance(parsed, dict) and parsed.get("code") in RATE_LIMIT_CODES:
                log(f"{operation} 限流 code={parsed.get('code')} ({attempt}/{max_retries})")
            else:
                return parsed
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise PermissionError(f"HTTP {error.code}，登录态可能已失效")
            try:
                parsed = json.loads(error.read().decode("utf-8"))
                if parsed.get("code") in RATE_LIMIT_CODES:
                    pass
                elif parsed.get("code"):
                    return parsed
            except Exception:
                pass
        except (urllib.error.URLError, TimeoutError):
            pass
        if attempt < max_retries:
            time.sleep(BASE_SLEEP + random.uniform(0, JITTER))
    raise RuntimeError(f"{operation} 超过 {max_retries} 次重试")


def build_headers(auth, token, device_id):
    headers = {
        "Authorization": f"Cloud-IDE-JWT {token}",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    }
    region = (auth.get("userRegion") or {}).get("region")
    if region:
        headers["X-User-Region"] = str(region)
    uid = auth.get("userId")
    if uid:
        headers["x-user-id"] = str(uid)
    if device_id:
        headers["x-device-id"] = device_id
    return headers


def main() -> int:
    verify_only = "--verify" in sys.argv
    query_usage = "--no-usage" not in sys.argv
    try:
        auth, token = load_auth()
        device_id = load_device_id()
        headers = build_headers(auth, token, device_id)
        log(f"TOKEN_OK device={bool(device_id)} uid={bool(auth.get('userId'))}")

        status = post(STATUS_URL, headers, {"req_source": 1}, "STATUS")
        if status.get("code") not in (0, None):
            log(f"STATUS_FAIL code={status.get('code')} msg={status.get('message')}")
            return 1

        if status.get("checked_in"):
            log(
                f"ALREADY_CHECKED credits={status.get('credits')} "
                f"extra={status.get('extra_credits', 0)}"
            )
        else:
            if verify_only:
                log("VERIFY_NOT_CHECKED：当前未签到，--verify 模式跳过领取")
                return 0
            claim = post(CLAIM_URL, headers, {"req_source": 1}, "CLAIM")
            if claim.get("code") == 0:
                log("CHECKIN_SUCCESS")
            else:
                log(f"CLAIM_FAIL code={claim.get('code')} msg={claim.get('message')}")
                return 1

        if query_usage:
            try:
                usage = post(
                    USAGE_URL,
                    headers,
                    {"require_usage": True, "req_source": 1},
                    "USAGE",
                    max_retries=2,
                )
                summary = usage.get("usage_summary", {}) if isinstance(usage, dict) else {}
                if summary:
                    balance = summary.get("total_amount", 0) - summary.get("consumed_amount", 0)
                    log(f"BALANCE={balance}")
            except Exception:
                log("USAGE_FAIL（不影响签到结果）")
        return 0
    except PermissionError as error:
        log(f"LOGIN_EXPIRED {error}")
    except FileNotFoundError as error:
        log(f"ERROR {error}")
    except RuntimeError as error:
        log(f"ERROR {error}")
    except Exception as error:
        log(f"ERROR {type(error).__name__}: {error}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
