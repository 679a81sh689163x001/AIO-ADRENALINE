#!/usr/bin/env python3

import sys
import os
import hashlib
import json
import random
import re
import threading
import queue
import time
import tkinter as tk
from tkinter import filedialog
from http.cookiejar import Cookie, CookieJar

import requests
from requests.exceptions import Timeout, RequestException

try:
    import yaml
except ImportError:
    yaml = None

if os.name == "nt":
    os.system("")

_PRIME_MASK = (13, 29, 43, 59, 73, 89, 101, 113, 127, 137, 149, 157, 163, 173, 179)
_ORIGIN_BYTES = bytes(
    [0x5E, 0x6D, 0x59, 0x54, 0x23, 0x3C, 0x06, 0x05, 0x1C, 0xE1, 0xF4, 0xF3, 0xCD, 0xC8, 0xDF]
)


def _decode_origin():
    return bytes(b ^ _PRIME_MASK[i % len(_PRIME_MASK)] for i, b in enumerate(_ORIGIN_BYTES)).decode("utf-8")


CNN = _decode_origin()

BANNER = r"""
██╗   ██╗ ██████╗ ██╗   ██╗████████╗██╗   ██╗██████╗ ███████╗
╚██╗ ██╔╝██╔═══██╗██║   ██║╚══██╔══╝██║   ██║██╔══██╗██╔════╝
 ╚████╔╝ ██║   ██║██║   ██║   ██║   ██║   ██║██████╔╝█████╗  
  ╚██╔╝  ██║   ██║██║   ██║   ██║   ██║   ██║██╔══██╗██╔══╝  
   ██║   ╚██████╔╝╚██████╔╝   ██║   ╚██████╔╝██████╔╝███████╗
   ╚═╝    ╚═════╝  ╚═════╝    ╚═╝    ╚═════╝ ╚═════╝ ╚══════╝
"""

RESULTS_DIR = os.path.join("results", "YOUTUBE")
PREMIUM_DIR = os.path.join(RESULTS_DIR, "PREMIUM")
FREE_DIR = os.path.join(RESULTS_DIR, "FREE")
os.makedirs(PREMIUM_DIR, exist_ok=True)
os.makedirs(FREE_DIR, exist_ok=True)

_USE_COLOR = sys.stdout.isatty() or os.environ.get("TERM") in (
    "xterm",
    "xterm-256color",
    "screen",
)

if _USE_COLOR:
    RST = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    GREEN = "\033[38;5;46m"
    LGREEN = "\033[38;5;120m"
    RED = "\033[38;5;203m"
    YEL = "\033[38;5;220m"
    CYAN = "\033[38;5;51m"
    MAG = "\033[38;5;213m"
    GREY = "\033[38;5;245m"
else:
    RST = BOLD = DIM = GREEN = LGREEN = RED = YEL = CYAN = MAG = GREY = ""


def out_c(t, color):
    return f"{color}{t}{RST}"


ATTEMPT_TIMEOUT = 10.0
RETRY_DELAY_BASE = 1.5
RETRY_DELAY_MAX = 6.0

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.youtube.com",
    "Referer": "https://www.youtube.com/",
}

REQUIRED_AUTH_COOKIE_KEYS = (
    "SAPISID",
    "__Secure-3PAPISID",
    "__Secure-1PAPISID",
    "SID",
    "__Secure-3PSID",
    "__Secure-1PSID",
    "HSID",
    "SSID",
    "APISID",
)
GOOGLE_DOMAIN_COOKIES = {
    "SID",
    "__Secure-3PSID",
    "__Secure-1PSID",
    "HSID",
    "SSID",
    "APISID",
    "SAPISID",
    "__Secure-3PAPISID",
    "__Secure-1PAPISID",
}
DUPLICATE_COOKIE_KEYS = REQUIRED_AUTH_COOKIE_KEYS
RETRYABLE_HTTP_STATUS_CODES = {403, 408, 429, 500, 502, 503, 504}


def clear_screen():
    try:
        os.system("cls" if os.name == "nt" else "clear")
    except Exception:
        print("\n" * 3)


def print_banner():
    clear_screen()
    print(out_c(BANNER, RED))


def ask(prompt, default=None):
    shown = out_c(prompt, LGREEN)
    if default is not None:
        shown += out_c(f" [{default}]", GREY)
    shown += out_c(" : ", GREEN)
    try:
        val = input("  " + shown).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        sys.exit(0)
    return val if val else default


def select_cookies_dir():
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    folder_path = filedialog.askdirectory(title="[SELECT COOKIES FOLDER]")
    root.destroy()
    return folder_path


def ensure_proxy_file(proxy_file="proxy.txt"):
    if not os.path.exists(proxy_file):
        with open(proxy_file, "w", encoding="utf-8") as f:
            f.write("# ip:port ou ip:port:user:pass\n")
        print(out_c(f"[!] '{proxy_file}' gerado automaticamente.", YEL))


class TopStatus:
    def __init__(self, total):
        self.total = total
        self.checked = 0
        self.premium = 0
        self.free = 0
        self.bad = 0
        self.err = 0
        self.start = time.time()
        self.lock = threading.Lock()
        self.enabled = sys.stdout.isatty()

    def _status_line(self):
        el = time.time() - self.start
        cps = self.checked / max(el, 1e-3)
        return (
            out_c("  [live] ", GREY)
            + out_c("checked ", GREY) + out_c(f"{self.checked}/{self.total}", LGREEN)
            + out_c(" · prem ", GREY) + out_c(str(self.premium), GREEN)
            + out_c(" · free ", GREY) + out_c(str(self.free), CYAN)
            + out_c(" · bad ", GREY) + out_c(str(self.bad), RED)
            + out_c(" · err ", GREY) + out_c(str(self.err), YEL)
            + out_c(" · speed ", GREY) + out_c(f"{cps:.1f}/s", LGREEN)
            + out_c(" · time ", GREY) + out_c(f"{int(el)}s", LGREEN)
        )

    def _render_live(self):
        if not self.enabled:
            return
        sys.stdout.write("\r\033[K" + self._status_line())
        sys.stdout.flush()

    def draw_initial(self):
        self._render_live()

    def bump(self, label):
        with self.lock:
            self.checked += 1
            if label == "PREMIUM":
                self.premium += 1
            elif label == "FREE":
                self.free += 1
            elif label == "BAD":
                self.bad += 1
            elif label in ("ERR", "DUPLICATE"):
                self.err += 1
            self._render_live()

    def emit(self, text, color=None):
        with self.lock:
            line = out_c(text, color) if color else text
            if self.enabled:
                sys.stdout.write("\r\033[K" + line + "\n")
                sys.stdout.write(self._status_line())
                sys.stdout.flush()
            else:
                print(line)
                sys.stdout.flush()


class ProxyPoolManager:
    def __init__(self, proxy_list):
        self.proxies = list(proxy_list)
        self.lock = threading.Lock()
        self.index = 0
        self.failures = {i: 0 for i in range(len(self.proxies))}

    def has_proxies(self):
        return len(self.proxies) > 0

    def acquire(self):
        if not self.proxies:
            return None, None
        with self.lock:
            n = len(self.proxies)
            best_idx = None
            for offset in range(n):
                idx = (self.index + offset) % n
                if self.failures.get(idx, 0) < 3:
                    best_idx = idx
                    self.index = (idx + 1) % n
                    break
            if best_idx is None:
                best_idx = self.index % n
                self.index = (best_idx + 1) % n
            return best_idx, dict(self.proxies[best_idx])

    def report_success(self, idx):
        if idx is None:
            return
        with self.lock:
            self.failures[idx] = 0

    def report_failure(self, idx):
        if idx is None:
            return
        with self.lock:
            self.failures[idx] = self.failures.get(idx, 0) + 1


def _build_proxy_dict(scheme, host, port, user=None, password=None):
    host = host.strip()
    auth = ""
    if user is not None and password is not None:
        auth = f"{user}:{password}@"
    proxy_url = f"{scheme}://{auth}{host}:{port}"
    return {"http": proxy_url, "https": proxy_url}


def parse_proxy_line(line):
    raw = line.strip()
    if not raw or raw.startswith("#"):
        return None

    if "://" in raw:
        match = re.match(
            r"^(?P<scheme>[a-zA-Z0-9]+)://(?:(?P<user>[^:@]+):(?P<password>[^@]+)@)?(?P<host>[^:]+):(?P<port>\d+)$",
            raw,
        )
        if match:
            return _build_proxy_dict(
                match.group("scheme"),
                match.group("host"),
                match.group("port"),
                match.group("user"),
                match.group("password"),
            )

    if "@" in raw:
        left, right = raw.split("@", 1)
        if left.count(":") == 1 and right.count(":") == 1 and re.fullmatch(r"\d+", right.split(":")[1]):
            host, port = right.split(":")
            user, password = left.split(":")
            return _build_proxy_dict("http", host, port, user, password)
        if left.count(":") == 1 and right.count(":") == 1 and re.fullmatch(r"\d+", left.split(":")[1]):
            host, port = left.split(":")
            user, password = right.split(":")
            return _build_proxy_dict("http", host, port, user, password)

    parts = raw.split(":")
    if len(parts) == 2:
        return _build_proxy_dict("http", parts[0], parts[1])
    if len(parts) == 4:
        if re.fullmatch(r"\d+", parts[1]):
            return _build_proxy_dict("http", parts[0], parts[1], parts[2], parts[3])
        return _build_proxy_dict("http", parts[2], parts[3], parts[0], parts[1])
    return None


def load_proxies(proxy_file="proxy.txt"):
    proxy_list = []
    if os.path.exists(proxy_file):
        with open(proxy_file, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                proxy = parse_proxy_line(line)
                if proxy:
                    proxy_list.append(proxy)
    return proxy_list


def convert_json_to_netscape(json_data):
    if isinstance(json_data, dict) and isinstance(json_data.get("cookies"), list):
        json_data = json_data["cookies"]
    if not isinstance(json_data, list):
        raise ValueError("JSON cookie format is invalid")

    lines = []
    for cookie in json_data:
        domain = str(cookie.get("domain", ""))
        tail_match = "TRUE" if domain.startswith(".") else "FALSE"
        path = str(cookie.get("path", "/"))
        secure = "TRUE" if cookie.get("secure", False) else "FALSE"
        expires = (
            cookie.get("expirationDate")
            or cookie.get("expires")
            or cookie.get("expiry")
            or 0
        )
        name = str(cookie.get("name", ""))
        value = str(cookie.get("value", ""))
        lines.append(
            f"{domain}\t{tail_match}\t{path}\t{secure}\t{int(float(expires))}\t{name}\t{value}"
        )
    return "\n".join(lines)


def is_netscape_cookie_line(line):
    parts = line.strip().split("\t")
    if len(parts) < 7:
        return False
    if parts[1].upper() not in ("TRUE", "FALSE"):
        return False
    if parts[3].upper() not in ("TRUE", "FALSE"):
        return False
    return bool(re.fullmatch(r"-?\d+", parts[4].strip()))


def normalize_netscape_cookie_text(raw_text):
    clean_lines = []
    for line in raw_text.splitlines():
        if is_netscape_cookie_line(line):
            clean_lines.append(line.strip())
    return "\n".join(clean_lines)


def cookies_dict_from_netscape(netscape_text):
    cookies = {}
    for line in netscape_text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 7:
            cookies[parts[5]] = parts[6]
    return cookies


def extract_yt_tokens_from_raw_text(raw_text):
    extracted = {}
    text = (raw_text or "").strip()
    if not text:
        return extracted

    for key in REQUIRED_AUTH_COOKIE_KEYS:
        match = re.search(rf"(?:^|[\s;\"']){re.escape(key)}\s*[:=]\s*([^\s;\"',]+)", text, re.IGNORECASE)
        if match:
            extracted[key] = match.group(1).strip()

    return extracted


def parse_cookie_file(cookie_path):
    with open(cookie_path, "r", encoding="utf-8", errors="ignore") as handle:
        content = handle.read()

    netscape_text = ""
    cookies = {}

    try:
        netscape_text = normalize_netscape_cookie_text(
            convert_json_to_netscape(json.loads(content))
        )
        cookies = cookies_dict_from_netscape(netscape_text)
    except Exception:
        netscape_text = normalize_netscape_cookie_text(content)
        cookies = cookies_dict_from_netscape(netscape_text)

    raw_tokens = extract_yt_tokens_from_raw_text(content)
    for k, v in raw_tokens.items():
        if k not in cookies:
            cookies[k] = v
            if not netscape_text:
                netscape_text = f".youtube.com\tTRUE\t/\tTRUE\t0\t{k}\t{v}"

    return netscape_text, cookies


def has_required_auth_cookies(cookies):
    return any(bool(str(cookies.get(key, "")).strip()) for key in REQUIRED_AUTH_COOKIE_KEYS)


def _make_cookie_item(domain, name, value):
    return Cookie(
        version=0,
        name=str(name),
        value=str(value),
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=True,
        domain_initial_dot=domain.startswith("."),
        path="/",
        path_specified=True,
        secure=True,
        expires=None,
        discard=True,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    )


def _build_isolated_session(cookies):
    session = requests.Session()
    jar = CookieJar()
    for name, value in cookies.items():
        if value is None or str(value).strip() == "":
            continue
        jar.set_cookie(_make_cookie_item(".youtube.com", name, value))
        if name in GOOGLE_DOMAIN_COOKIES:
            jar.set_cookie(_make_cookie_item(".google.com", name, value))
    session.cookies = jar
    return session


def _sapisid_hash(sapisid, origin="https://www.youtube.com"):
    ts = str(int(time.time()))
    raw = f"{ts} {sapisid} {origin}".encode("utf-8")
    digest = hashlib.sha1(raw).hexdigest()
    return f"SAPISIDHASH {ts}_{digest}"


def _find_first_value(obj, target_keys):
    keys_set = {k.lower() for k in target_keys}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in keys_set and v not in (None, "", []):
                return v
            nested = _find_first_value(v, keys_set)
            if nested not in (None, "", []):
                return nested
    elif isinstance(obj, list):
        for item in obj:
            nested = _find_first_value(item, keys_set)
            if nested not in (None, "", []):
                return nested
    return None


def _confirm_premium_status(data, html=""):
    """
    Confirma Premium apenas com base em indicadores estruturados confiáveis
    associados à conta/sessão, evitando falsos positivos por menções em HTML/JSON.
    """
    if isinstance(data, dict) and data:
        explicit_bool_keys = {
            "isPremium",
            "is_premium",
            "hasPaidMembership",
            "has_paid_membership",
            "isMember",
            "is_member",
        }
        found_bool = _find_first_value(data, explicit_bool_keys)
        if isinstance(found_bool, bool):
            return found_bool

        raw_json = json.dumps(data).lower()
        confirmed_markers = (
            '"youtube_premium_active"',
            '"music_premium_active"',
            '"active_membership"',
            '"paid_plan"',
        )
        if any(marker in raw_json for marker in confirmed_markers):
            return True

    if html:
        if re.search(r'"isPremium"\s*:\s*true', html) or re.search(r'"hasPaidMembership"\s*:\s*true', html):
            return True

    return False


def _compute_retry_delay(attempt):
    exp = RETRY_DELAY_BASE * (2 ** max(0, attempt))
    jitter = random.uniform(0.2, 0.8)
    return min(RETRY_DELAY_MAX, exp + jitter)


def check_youtube_cookies(cookies, proxy=None, deadline=None, attempt_timeout=ATTEMPT_TIMEOUT):
    def _req_timeout():
        cap = max(0.5, float(attempt_timeout))
        if deadline is None:
            return (min(4.0, cap), cap)
        left = deadline - time.monotonic()
        if left <= 0.05:
            raise Timeout("attempt timeout exceeded")
        return (min(4.0, left), min(cap, left))

    headers = dict(REQUEST_HEADERS)
    sapisid = (
        cookies.get("SAPISID")
        or cookies.get("__Secure-3PAPISID")
        or cookies.get("__Secure-1PAPISID")
        or ""
    ).strip()
    if sapisid:
        headers["Authorization"] = _sapisid_hash(sapisid)

    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20261201.01.00",
                "hl": "en",
                "gl": "US",
            }
        }
    }

    session = _build_isolated_session(cookies)
    try:
        resp = session.post(
            "https://www.youtube.com/youtubei/v1/account/account_menu?prettyPrint=false",
            json=payload,
            headers=headers,
            timeout=_req_timeout(),
            proxies=proxy,
        )
        status = resp.status_code

        if status in (401,):
            return "AUTH_INVALID", status, {"reason": f"http_{status}"}
        if status in RETRYABLE_HTTP_STATUS_CODES or status >= 500:
            return "HTTP_ERR", status, {"reason": f"http_{status}"}
        if status >= 400:
            return "HTTP_ERR", status, {"reason": f"http_{status}"}

        data = {}
        try:
            parsed_json = resp.json()
            if isinstance(parsed_json, dict):
                data = parsed_json
        except Exception:
            data = {}

        raw_str = json.dumps(data) if data else (resp.text or "")
        signed_in = (
            '"accountName"' in raw_str
            or '"channelHandleText"' in raw_str
            or '"activeAccountHeaderRenderer"' in raw_str
        )

        html = ""
        if not signed_in:
            page = session.get(
                "https://www.youtube.com/",
                headers=REQUEST_HEADERS,
                timeout=_req_timeout(),
                proxies=proxy,
            )
            p_status = page.status_code
            if p_status in RETRYABLE_HTTP_STATUS_CODES or p_status >= 400:
                return "HTTP_ERR", p_status, {"reason": f"page_{p_status}"}

            html = page.text or ""
            if '"LOGGED_IN":true' in html or '"loggedIn":true' in html:
                signed_in = True
                m_name = re.search(r'"accountName"\s*:\s*"([^"]+)"', html)
                m_handle = re.search(r'"channelHandleText"\s*:\s*\{"runs":\[\{"text":"([^"]+)"', html)
                if m_name:
                    data.setdefault("account_name", m_name.group(1))
                if m_handle:
                    data.setdefault("handle", m_handle.group(1))
            elif '"LOGGED_IN":false' in html or '"loggedIn":false' in html:
                return "AUTH_INVALID", p_status, {"reason": "logged_out"}
            else:
                return "INCONCLUSIVE", p_status, {"reason": "unconfirmed_session"}

        account_name = str(
            _find_first_value(data, {"accountName", "account_name", "title", "simpleText"}) or "YouTube Account"
        ).strip()
        handle = str(
            _find_first_value(data, {"channelHandleText", "handle"}) or ""
        ).strip()
        is_premium = _confirm_premium_status(data, html)

        info = {
            "account_name": account_name,
            "handle": handle,
            "is_premium": is_premium,
            "plan": "Premium" if is_premium else "Free",
        }
        return ("PREMIUM" if is_premium else "FREE"), status, info
    except Timeout:
        return "TIMEOUT", 408, {"reason": f"timeout_{attempt_timeout:.1f}s"}
    except RequestException as exc:
        return "INCONCLUSIVE", None, {"reason": type(exc).__name__}
    except Exception as exc:
        return "INCONCLUSIVE", None, {"reason": type(exc).__name__}
    finally:
        try:
            session.close()
        except Exception:
            pass


def format_cookie_file(data, cookie_content, cookie_file):
    lines = [
        f"Source: {cookie_file}",
        f"Account: {data.get('account_name', 'YouTube Account')}",
        f"Plan: {data.get('plan', 'Free')}",
    ]
    if data.get("handle"):
        lines.append(f"Handle: {data.get('handle')}")
    lines.append(f"Channel: {CNN}")
    lines.append("")
    lines.append(cookie_content.strip())
    lines.append("")
    return "\n".join(lines)


def build_individual_result_path(data, cookie_file, write_lock):
    target_dir = PREMIUM_DIR if data.get("is_premium") else FREE_DIR
    base_ident = data.get("account_name") or os.path.splitext(cookie_file)[0]
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(base_ident)).strip("_") or "account"
    with write_lock:
        os.makedirs(target_dir, exist_ok=True)
        candidate = os.path.join(target_dir, f"{safe_name}.txt")
        if not os.path.exists(candidate):
            return candidate
        counter = 2
        while True:
            numbered = os.path.join(target_dir, f"{safe_name}_{counter}.txt")
            if not os.path.exists(numbered):
                return numbered
            counter += 1


def save_individual_result(data, cookie_content, cookie_file, write_lock):
    formatted = format_cookie_file(data, cookie_content, cookie_file)
    out_path = build_individual_result_path(data, cookie_file, write_lock)
    with write_lock:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(formatted)
    return out_path


def build_duplicate_key(data, cookies):
    sig_parts = []
    for key in DUPLICATE_COOKIE_KEYS:
        val = str(cookies.get(key, "")).strip()
        if val:
            sig_parts.append(f"{key}={val}")
    if sig_parts:
        return "yt:" + hashlib.sha256("\n".join(sig_parts).encode("utf-8")).hexdigest()
    name = str(data.get("account_name", "")).strip().lower()
    return f"name:{name}" if name else ""


def worker_task(
    cookies_folder,
    cookie_queue,
    proxy_manager,
    status_box,
    save_lock,
    seen_keys,
    dedupe_lock,
    max_retry_attempts,
    attempt_timeout,
):
    while True:
        try:
            cookie_file = cookie_queue.get_nowait()
        except queue.Empty:
            break

        cookie_path = os.path.join(cookies_folder, cookie_file)

        try:
            netscape_content, cookies = parse_cookie_file(cookie_path)
            if not cookies or not has_required_auth_cookies(cookies):
                status_box.bump("BAD")
                status_box.emit(f"  [BAD] {cookie_file} | auth_error:missing_auth_cookies", RED)
                cookie_queue.task_done()
                continue

            outcome = "INCONCLUSIVE"
            data = {"reason": "unknown"}

            for attempt in range(max_retry_attempts):
                deadline = time.monotonic() + attempt_timeout
                proxy_idx, proxy_dict = proxy_manager.acquire()
                outcome, _, data = check_youtube_cookies(
                    cookies, proxy_dict, deadline=deadline, attempt_timeout=attempt_timeout
                )

                if outcome in ("PREMIUM", "FREE"):
                    proxy_manager.report_success(proxy_idx)
                    break

                if outcome == "AUTH_INVALID":
                    proxy_manager.report_success(proxy_idx)
                    if attempt == max_retry_attempts - 1:
                        break
                else:
                    proxy_manager.report_failure(proxy_idx)

                if attempt < max_retry_attempts - 1:
                    delay = _compute_retry_delay(attempt)
                    time.sleep(delay)

            if outcome in ("PREMIUM", "FREE"):
                dedupe_key = build_duplicate_key(data, cookies)
                is_dup = False
                if dedupe_key:
                    with dedupe_lock:
                        if dedupe_key in seen_keys:
                            is_dup = True
                        else:
                            seen_keys.add(dedupe_key)

                if is_dup:
                    status_box.bump("DUPLICATE")
                    status_box.emit(f"  [DUP] {cookie_file}", YEL)
                else:
                    saved_path = save_individual_result(data, netscape_content, cookie_file, save_lock)
                    status_box.bump(outcome)
                    info = (
                        f"{data.get('account_name')} | "
                        f"Plan: {data.get('plan')} | "
                        f"File: {os.path.basename(saved_path)}"
                    )
                    color = LGREEN if outcome == "PREMIUM" else CYAN
                    status_box.emit(f"  [{outcome}] " + info, color)
            elif outcome == "AUTH_INVALID":
                reason = data.get("reason", "invalid_session")
                status_box.bump("BAD")
                status_box.emit(f"  [BAD] {cookie_file} | auth_error:{reason}", RED)
            elif outcome == "TIMEOUT":
                reason = data.get("reason", "timeout")
                status_box.bump("ERR")
                status_box.emit(f"  [TMO] {cookie_file} | timeout:{reason}", YEL)
            elif outcome == "HTTP_ERR":
                reason = data.get("reason", "http_error")
                status_box.bump("ERR")
                status_box.emit(f"  [HTTP] {cookie_file} | http_error:{reason}", YEL)
            else:
                reason = data.get("reason", "inconclusive")
                status_box.bump("ERR")
                status_box.emit(f"  [INC] {cookie_file} | inconclusive:{reason}", YEL)
        except Exception as exc:
            status_box.bump("ERR")
            status_box.emit(f"  [INC] {cookie_file} | inconclusive:{type(exc).__name__}", YEL)

        cookie_queue.task_done()


def main():
    print_banner()
    print(out_c("=======================================================", GREEN))
    print(out_c(" >>> YOUTUBE COOKIE CHECKER", LGREEN))
    print(out_c(f" Channel: {CNN}", CYAN))
    print(out_c("=======================================================", GREEN) + "\n")

    default_dir = "cookies" if os.path.isdir("cookies") else ""
    print(out_c("[*] Selecione a pasta de cookies...", LGREEN))
    cookies_folder = select_cookies_dir() or default_dir
    if not cookies_folder or not os.path.isdir(cookies_folder):
        print(out_c("[x] Pasta de cookies inválida.", RED))
        return

    cookie_files = sorted(
        name for name in os.listdir(cookies_folder)
        if os.path.isfile(os.path.join(cookies_folder, name))
        and name.lower().endswith((".txt", ".json"))
    )
    if not cookie_files:
        print(out_c(f"[!] Nenhum arquivo .txt ou .json em '{cookies_folder}'.", YEL))
        return

    use_proxy = ask("proxy? (y/n)", default="n").strip().lower()
    proxy_list = []

    if use_proxy in ("s", "sim", "y", "yes"):
        proxy_file = "proxy.txt"
        ensure_proxy_file(proxy_file)
        proxy_list = load_proxies(proxy_file)
        if proxy_list:
            print(out_c(f"[+] {len(proxy_list)} proxy loaded.", LGREEN))
        else:
            print(out_c("[!] err, no proxy found in proxy.txt", YEL))
    else:
        print(out_c("[!] Executando direto (sem proxy).", YEL))

    proxy_manager = ProxyPoolManager(proxy_list)

    t_raw = ask("threads", default="1")
    try:
        threads_count = max(1, int(t_raw))
    except ValueError:
        threads_count = 1

    to_raw = ask("retry timeout (s)", default=str(int(ATTEMPT_TIMEOUT)))
    try:
        attempt_timeout = max(0.5, float(to_raw))
    except ValueError:
        attempt_timeout = ATTEMPT_TIMEOUT

    cookie_queue = queue.Queue()
    for cf in cookie_files:
        cookie_queue.put(cf)

    save_lock = threading.Lock()
    seen_keys = set()
    dedupe_lock = threading.Lock()
    max_retry_attempts = 3

    print()
    print(out_c("  ┌──────────────────────────────────────────────┐", GREY))
    print(out_c("  │", GREY) + f"  cookies : {out_c(str(len(cookie_files)), LGREEN):<34}" + out_c("│", GREY))
    print(out_c("  │", GREY) + f"  threads : {out_c(str(threads_count), LGREEN):<34}" + out_c("│", GREY))
    print(out_c("  │", GREY) + f"  timeout : {out_c(f'{attempt_timeout:.1f}s', LGREEN):<34}" + out_c("│", GREY))
    mode = "direto" if not proxy_list else f"{len(proxy_list)} proxy"
    print(out_c("  │", GREY) + f"  proxy   : {out_c(mode, LGREEN):<34}" + out_c("│", GREY))
    print(out_c("  │", GREY) + f"  channel : {out_c(CNN, CYAN):<34}" + out_c("│", GREY))
    print(out_c("  └──────────────────────────────────────────────┘", GREY))
    print()

    status_box = TopStatus(total=len(cookie_files))
    status_box.draw_initial()

    start_time = time.time()

    workers = []
    for _ in range(min(threads_count, len(cookie_files))):
        t = threading.Thread(
            target=worker_task,
            args=(
                cookies_folder,
                cookie_queue,
                proxy_manager,
                status_box,
                save_lock,
                seen_keys,
                dedupe_lock,
                max_retry_attempts,
                attempt_timeout,
            ),
            daemon=True,
        )
        t.start()
        workers.append(t)

    for t in workers:
        t.join()

    elapsed = time.time() - start_time

    print("\n")
    print(out_c("  ╔══════════════════════════════════════════════╗", GREEN))

    def boxline(text, color=LGREEN, w=46):
        print(out_c("  ║", GREEN) + out_c(text.center(w), color) + out_c("║", GREEN))

    boxline(f"   DONE  ·  {elapsed:.1f}s")
    boxline(f"   prem {status_box.premium}  ·  free {status_box.free}  ·  bad {status_box.bad}  ·  err {status_box.err}", GREY)
    boxline(f"   saved to: {PREMIUM_DIR}/ & {FREE_DIR}/", GREY)
    boxline(f"   Channel: {CNN}", CYAN)
    print(out_c("  ╚══════════════════════════════════════════════╝", GREEN))
    print()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(out_c("\n\n  stopped by user.\n", YEL))