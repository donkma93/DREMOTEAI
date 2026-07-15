from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path


logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
_TS_CANDIDATES = (
    Path(r"C:\Program Files\Tailscale\tailscale.exe"),
    Path(r"C:\Program Files (x86)\Tailscale\tailscale.exe"),
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
)


def _find_tailscale_exe() -> Path | None:
    for p in _TS_CANDIDATES:
        if p and p.is_file():
            return p
    # PATH fallback
    which = os.environ.get("PATH", "")
    for folder in which.split(os.pathsep):
        cand = Path(folder) / "tailscale.exe"
        if cand.is_file():
            return cand
    return None


# Kept for callers that import the constant; may be stale until refresh
TS_EXE = _TS_CANDIDATES[0]


@dataclass
class HostStatus:
    running: bool
    pid: int | None
    local_url: str
    public_url: str
    qr_url: str
    tailscale_ip: str | None
    tailscale_dns: str | None
    serve_active: bool
    message: str = ""
    # Extra diagnostics (shown in UI / logs)
    tailscale_state: str = ""
    serve_detail: str = ""


class HostManager:
    """Start/stop DRemoteAI host process and build phone QR payload."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else ROOT
        self._proc: subprocess.Popen[str] | None = None
        self._last_serve_msg: str = ""
        self._load_pid_if_alive()

    @property
    def pid_file(self) -> Path:
        # Always under install/root dir (not the import path of this module alone)
        return self.root / "data" / "host.pid"

    def ts_exe(self) -> Path | None:
        return _find_tailscale_exe()

    def _ts_run(
        self,
        *args: str,
        timeout: float = 30,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        exe = self.ts_exe()
        if not exe:
            raise FileNotFoundError("tailscale.exe not found")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        # Prefer UTF-8; some older Windows locales break CLI capture otherwise
        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        return subprocess.run(
            [str(exe), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=flags,
            check=check,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

    # ----- settings -----
    def _read_env(self) -> dict[str, str]:
        env_path = self.root / ".env"
        data: dict[str, str] = {}
        if not env_path.exists():
            return data
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
        return data

    def host_token(self) -> str:
        return self._read_env().get("HOST_TOKEN", "").strip()

    def host_port(self) -> int:
        raw = self._read_env().get("HOST_PORT", "8787").strip()
        try:
            return int(raw)
        except ValueError:
            return 8787

    def host_bind(self) -> str:
        return self._read_env().get("HOST_BIND", "127.0.0.1").strip() or "127.0.0.1"

    # ----- process -----
    def _load_pid_if_alive(self) -> None:
        pf = self.pid_file
        if not pf.exists():
            return
        try:
            pid = int(pf.read_text(encoding="utf-8").strip())
        except ValueError:
            pf.unlink(missing_ok=True)
            return
        if self._pid_alive(pid):
            # Adopt external process handle loosely
            self._proc = None
            return
        pf.unlink(missing_ok=True)

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        try:
            import psutil

            return psutil.pid_exists(pid) and psutil.Process(pid).is_running()
        except Exception:
            # Fallback: Windows tasklist
            try:
                out = subprocess.check_output(
                    ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return str(pid) in out
            except Exception:
                return False

    def _pids_on_port(self, port: int) -> list[int]:
        pids: set[int] = set()
        try:
            import psutil

            for c in psutil.net_connections(kind="inet"):
                if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port:
                    if c.pid:
                        pids.add(c.pid)
            return sorted(pids)
        except Exception:
            pass
        # Fallback netstat
        try:
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "TCP"],
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in out.splitlines():
                if f":{port}" in line and "LISTENING" in line:
                    parts = line.split()
                    if parts:
                        try:
                            pids.add(int(parts[-1]))
                        except ValueError:
                            pass
        except Exception:
            pass
        return sorted(pids)

    def is_running(self) -> bool:
        if self.health_ok():
            return True
        port = self.host_port()
        if self._pids_on_port(port):
            return True
        pf = self.pid_file
        if pf.exists():
            try:
                pid = int(pf.read_text(encoding="utf-8").strip())
                return self._pid_alive(pid)
            except ValueError:
                return False
        return False

    def health_ok(self) -> bool:
        port = self.host_port()
        url = f"http://127.0.0.1:{port}/api/health"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status != 200:
                    return False
                body = json.loads(resp.read().decode("utf-8"))
                return bool(body.get("ok"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return False

    def _find_host_pids(self) -> set[int]:
        """PIDs listening on host port + pidfile + processes running our run.py."""
        pids: set[int] = set(self._pids_on_port(self.host_port()))
        pf = self.pid_file
        if pf.exists():
            try:
                pids.add(int(pf.read_text(encoding="utf-8").strip()))
            except ValueError:
                pass
        if self._proc and self._proc.pid:
            pids.add(self._proc.pid)
        # Match run.py under this install (handles orphaned hosts)
        try:
            import psutil

            marker = str(self.root / "run.py").lower()
            root_s = str(self.root).lower()
            for proc in psutil.process_iter(["pid", "cmdline"]):
                try:
                    cmd = proc.info.get("cmdline") or []
                    joined = " ".join(str(x) for x in cmd).lower()
                    if "run.py" in joined and (marker in joined or root_s in joined):
                        pids.add(int(proc.info["pid"]))
                except (psutil.Error, TypeError, ValueError):
                    continue
        except Exception:
            pass
        return {p for p in pids if p and p > 0}

    def start(self) -> None:
        """Start local FastAPI host (quick). Funnel is separate — call ensure_tailscale_serve after."""
        if self.health_ok():
            pids = self._find_host_pids()
            if pids:
                self.pid_file.parent.mkdir(parents=True, exist_ok=True)
                self.pid_file.write_text(str(sorted(pids)[0]), encoding="utf-8")
            return
        # If something else holds the port, treat as already up
        pids = self._pids_on_port(self.host_port())
        if pids:
            self.pid_file.parent.mkdir(parents=True, exist_ok=True)
            self.pid_file.write_text(str(pids[0]), encoding="utf-8")
            # Still verify health shortly
            for _ in range(10):
                if self.health_ok():
                    return
                time.sleep(0.3)
            raise RuntimeError(
                f"Port {self.host_port()} dang bi dung nhung /api/health khong tra loi. "
                f"Bam Stop Host roi Start lai. Xem data/host.log"
            )

        python = self.root / ".venv" / "Scripts" / "python.exe"
        if not python.is_file():
            python = Path(sys.executable)
        run_py = self.root / "run.py"
        if not run_py.is_file():
            raise RuntimeError(f"Khong thay run.py tai {self.root}")

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        creation = 0
        if sys.platform == "win32":
            creation = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )

        log_path = self.root / "data" / "host.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_f = open(log_path, "a", encoding="utf-8")  # noqa: SIM115 - kept open for child lifetime
        log_f.write(f"\n--- host start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        log_f.write(f"python={python}\nroot={self.root}\n")
        log_f.flush()

        self._proc = subprocess.Popen(
            [str(python), str(run_py)],
            cwd=str(self.root),
            env=env,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=creation,
            text=True,
        )
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        self.pid_file.write_text(str(self._proc.pid), encoding="utf-8")

        # Wait until healthy (up to ~20s)
        for _ in range(40):
            if self.health_ok():
                return
            if self._proc.poll() is not None:
                tail = ""
                try:
                    tail = log_path.read_text(encoding="utf-8", errors="replace")[-800:]
                except OSError:
                    pass
                raise RuntimeError(
                    f"Host process exited early (code {self._proc.returncode}). "
                    f"See data/host.log\n{tail}"
                )
            time.sleep(0.5)
        raise RuntimeError("Host started but health check timed out. See data/host.log")

    def stop(self) -> None:
        """Force-stop host: port listeners + pidfile + run.py under this install."""
        pids = self._find_host_pids()
        for pid in sorted(pids):
            self._kill_pid(pid)

        self._proc = None
        self.pid_file.unlink(missing_ok=True)

        # Wait until down
        for _ in range(20):
            if not self.health_ok() and not self._pids_on_port(self.host_port()):
                return
            # Second pass kill if still alive
            for pid in self._find_host_pids():
                self._kill_pid(pid)
            time.sleep(0.25)

    @staticmethod
    def _kill_pid(pid: int) -> None:
        if pid <= 0:
            return
        try:
            import psutil

            proc = psutil.Process(pid)
            for child in proc.children(recursive=True):
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except psutil.TimeoutExpired:
                proc.kill()
            return
        except Exception:
            pass
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass

    # ----- Tailscale / URLs -----
    def tailscale_backend_state(self) -> str:
        """BackendState string: Running | NeedsLogin | Stopped | ... | missing."""
        if not self.ts_exe():
            return "NotInstalled"
        try:
            p = self._ts_run("status", "--json", timeout=8)
            if p.returncode != 0 or not (p.stdout or "").strip():
                return "Unknown"
            data = json.loads(p.stdout)
            return str(data.get("BackendState") or "Unknown")
        except Exception as e:
            logger.debug("tailscale status failed: %s", e)
            return "Error"

    def _serve_status_json(self) -> dict:
        """
        Parse `tailscale serve|funnel status --json`.
        Funnel-on config looks like:
          Web.<host:443>.Handlers./.Proxy = http://127.0.0.1:PORT
          AllowFunnel.<host:443> = true
        Note: AllowFunnel=true only means *policy allows* Funnel — not that proxy is live.
        """
        for args in (("serve", "status", "--json"), ("funnel", "status", "--json")):
            try:
                p = self._ts_run(*args, timeout=10)
                raw = (p.stdout or "").strip()
                if not raw:
                    continue
                data = json.loads(raw)
                if isinstance(data, dict) and data:
                    return data
            except Exception as e:
                logger.debug("serve json %s failed: %s", args, e)
        return {}

    def _parse_serve_config(self, data: dict, port: str) -> tuple[bool, bool, str]:
        """
        Returns (proxy_active, funnel_allowed, detail).
        proxy_active: Web handler proxies to our local port (or any local proxy).
        funnel_allowed: AllowFunnel has any true entry (admin policy).
        """
        if not data:
            return False, False, "no serve config"
        allow = data.get("AllowFunnel") or {}
        funnel_allowed = any(bool(v) for v in allow.values()) if isinstance(allow, dict) else False

        proxy_active = False
        proxy_targets: list[str] = []
        web = data.get("Web") or {}
        if isinstance(web, dict):
            for _host, cfg in web.items():
                handlers = (cfg or {}).get("Handlers") or {}
                if not isinstance(handlers, dict):
                    continue
                for _path, hcfg in handlers.items():
                    if not isinstance(hcfg, dict):
                        continue
                    proxy = str(hcfg.get("Proxy") or "")
                    if proxy:
                        proxy_targets.append(proxy)
                        # Match our port or any localhost proxy (still "on")
                        if port in proxy or "127.0.0.1" in proxy or "localhost" in proxy:
                            proxy_active = True
        # TCP HTTPS listener is a strong signal config exists
        tcp = data.get("TCP") or {}
        has_https = isinstance(tcp, dict) and any(
            isinstance(v, dict) and v.get("HTTPS") for v in tcp.values()
        )
        if has_https and proxy_targets:
            proxy_active = True

        detail = ""
        if proxy_active:
            detail = f"proxy={proxy_targets[0]}" if proxy_targets else "proxy on"
            if funnel_allowed:
                detail = "Funnel+proxy " + detail
            else:
                detail = "Serve " + detail
        elif funnel_allowed:
            detail = "Funnel duoc phep (admin) nhung CHUA gan port local - can bat Funnel trong app"
        else:
            detail = "Chua co config serve/funnel tren may nay"
        return proxy_active, funnel_allowed, detail

    def tailscale_info(self) -> tuple[str | None, str | None, bool, str]:
        """Return (ipv4, dns_name, serve_active, backend_state)."""
        state = self.tailscale_backend_state()
        if state == "NotInstalled":
            return None, None, False, state

        ip = None
        dns = None
        try:
            p = self._ts_run("status", "--json", timeout=8)
            data = json.loads(p.stdout or "{}")
            self_node = data.get("Self") or {}
            ips = self_node.get("TailscaleIPs") or []
            for x in ips:
                if isinstance(x, str) and x.count(".") == 3:
                    ip = x
                    break
            # Prefer DNSName; strip trailing dots
            dns_raw = (self_node.get("DNSName") or "").rstrip(".")
            dns = dns_raw or None
            # CertDomains sometimes has cleaner public name
            if not dns:
                certs = data.get("CertDomains") or self_node.get("CertDomains") or []
                if isinstance(certs, list) and certs:
                    dns = str(certs[0]).rstrip(".")
            state = str(data.get("BackendState") or state)
        except Exception as e:
            logger.debug("tailscale status parse failed: %s", e)
            return None, None, False, state

        if state != "Running":
            return ip, dns, False, state

        port = str(self.host_port())
        cfg = self._serve_status_json()
        proxy_on, _allowed, detail = self._parse_serve_config(cfg, port)
        if not proxy_on:
            # Text fallback for older CLI
            proxy_on = self._detect_serve_or_funnel_text(port)
        if detail:
            self._last_serve_msg = self._last_serve_msg or detail
        return ip, dns, proxy_on, state

    def _detect_serve_or_funnel_text(self, port: str) -> bool:
        """Legacy text parse fallback."""
        markers_on = (
            "Funnel on",
            "Available on the internet",
            "proxy http://127.0.0.1",
            "proxy http://localhost",
        )
        for cmd in (("funnel", "status"), ("serve", "status")):
            try:
                p = self._ts_run(*cmd, timeout=8)
                out = (p.stdout or "") + "\n" + (p.stderr or "")
                if "No serve config" in out and "Funnel on" not in out:
                    continue
                low = out.lower()
                if any(m.lower() in low for m in markers_on) or (port and port in out):
                    return True
            except Exception:
                continue
        return False

    def ensure_tailscale_running(self) -> str:
        """Make sure Tailscale backend is Running (logged in + connected)."""
        exe = self.ts_exe()
        if not exe:
            return (
                "Tailscale chua cai. Cai lai Setup (tick Tailscale) hoac: "
                "https://tailscale.com/download/windows"
            )
        state = self.tailscale_backend_state()
        if state == "Running":
            return "Tailscale Connected (Running)"

        try:
            p = self._ts_run("up", timeout=45)
            out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            time.sleep(1.2)
            state2 = self.tailscale_backend_state()
            if state2 == "Running":
                return "Tailscale da ket noi (up OK)"
            gui = exe.parent / "tailscale-ipn.exe"
            try:
                if gui.is_file():
                    subprocess.Popen([str(gui)])
                else:
                    self._ts_run("login", timeout=15)
            except Exception:
                pass
            return (
                f"Tailscale chua dang nhap (state={state2}). "
                "Mo app Tailscale -> Log in -> Connected, roi bam Start Host / Bat Funnel."
                + (f" | {out[:100]}" if out else "")
            )
        except Exception as e:
            return f"Khong start duoc Tailscale: {e}"

    def ensure_tailscale_serve(self, *, public: bool = True) -> str:
        """
        Attach local host port to Tailscale Serve/Funnel.

        Important:
        - Admin "Funnel enabled" on the website only ALLOWS Funnel.
        - This machine still needs: tailscale funnel --bg <port>
        """
        if not self.ts_exe():
            msg = "Tailscale chua cai (khong thay tailscale.exe)"
            self._last_serve_msg = msg
            return msg

        up_msg = self.ensure_tailscale_running()
        state = self.tailscale_backend_state()
        if state != "Running":
            self._last_serve_msg = up_msg
            return up_msg

        port = self.host_port()
        port_s = str(port)
        # Already configured?
        cfg0 = self._serve_status_json()
        on0, allowed0, det0 = self._parse_serve_config(cfg0, port_s)
        if on0:
            msg = f"Funnel/Serve da BAT ({det0})"
            self._last_serve_msg = msg
            return msg

        errors: list[str] = []

        def _combined(proc: subprocess.CompletedProcess[str]) -> str:
            return ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()

        def _now_on() -> bool:
            time.sleep(0.6)
            cfg = self._serve_status_json()
            on, _a, _d = self._parse_serve_config(cfg, port_s)
            return on or self._detect_serve_or_funnel_text(port_s)

        # Try several CLI forms (Tailscale 1.9x syntax varies slightly)
        attempts: list[tuple[str, ...]] = []
        if public:
            attempts.extend(
                [
                    ("funnel", "--bg", port_s),
                    ("funnel", "--bg", f"http://127.0.0.1:{port_s}"),
                    ("funnel", "--bg", f"127.0.0.1:{port_s}"),
                ]
            )
        attempts.extend(
            [
                ("serve", "--bg", port_s),
                ("serve", "--bg", f"http://127.0.0.1:{port_s}"),
            ]
        )

        for args in attempts:
            try:
                p = self._ts_run(*args, timeout=35)
                out = _combined(p)
                low = out.lower()
                if _now_on():
                    kind = "Funnel PUBLIC" if args[0] == "funnel" else "Serve (tailnet)"
                    msg = f"{kind} OK -> :{port_s}"
                    self._last_serve_msg = msg
                    return msg
                if any(
                    k in low
                    for k in (
                        "funnel is not enabled",
                        "access denied",
                        "not allowed",
                        "disabled",
                    )
                ):
                    errors.append(
                        "Funnel bi tat tren tailnet — bat tai "
                        "https://login.tailscale.com/admin/settings/features"
                    )
                elif out:
                    errors.append(f"{' '.join(args)}: {out[:120]}")
                elif p.returncode != 0:
                    errors.append(f"{' '.join(args)} exit {p.returncode}")
            except subprocess.TimeoutExpired:
                errors.append(f"{' '.join(args)} timeout")
            except Exception as e:
                errors.append(f"{' '.join(args)}: {e}")

        # Final re-check (config may apply async)
        if _now_on():
            msg = f"Funnel/Serve OK -> :{port_s}"
            self._last_serve_msg = msg
            return msg

        cfg = self._serve_status_json()
        _on, allowed, det = self._parse_serve_config(cfg, port_s)
        if allowed0 or allowed:
            msg = (
                "Funnel duoc phep tren web nhung MAY NAY chua gan port. "
                f"Chi tiet: {det}. Thu: mo PowerShell Admin chay: "
                f'tailscale funnel --bg {port_s}'
            )
        else:
            msg = (
                "Khong bat duoc Serve/Funnel. "
                + ("; ".join(errors[:3]) if errors else det)
            )
        self._last_serve_msg = msg
        return msg

    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.host_port()}/"

    def public_url(self) -> str:
        ip, dns, serve, _state = self.tailscale_info()
        if dns and serve:
            return f"https://{dns}/"
        if dns:
            # Prefer HTTPS MagicDNS when we have a name; phone may still reach via funnel
            # even if detection lagged. If not funnel, http://dns:port for tailnet.
            if serve:
                return f"https://{dns}/"
            bind = self.host_bind()
            if bind in ("0.0.0.0", "::"):
                return f"http://{dns}:{self.host_port()}/"
            # Default: still show https link (user expects funnel URL); health is separate
            return f"https://{dns}/"
        if ip:
            return f"http://{ip}:{self.host_port()}/"
        lan = self._lan_ip()
        if lan:
            return f"http://{lan}:{self.host_port()}/"
        return self.local_url()

    def join_code(self) -> str:
        """Short code for QR auth (same trust as HOST_TOKEN while valid)."""
        from app.join_codes import JoinCodeStore

        return JoinCodeStore(self.root / "data" / "join_code.json").get_or_create()

    def rotate_join_code(self) -> str:
        from app.join_codes import JoinCodeStore

        return JoinCodeStore(self.root / "data" / "join_code.json").rotate()

    def qr_url(self, include_token: bool = True) -> str:
        """
        Phone QR payload.

        With auth embedded we use a SHORT path /j/CODE (not long ?token=...).
        Long tokens in query strings often fail to scan or break mobile browsers.
        """
        base = self.public_url().rstrip("/")
        if not include_token:
            return base + "/"
        code = self.join_code()
        # Path form is shortest + most reliable for camera QR scanners
        return f"{base}/j/{code}"

    @staticmethod
    def _lan_ip() -> str | None:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        return None

    def status(self) -> HostStatus:
        ip, dns, serve, ts_state = self.tailscale_info()
        running = self.is_running()
        pid = None
        pf = self.pid_file
        if pf.exists():
            try:
                pid = int(pf.read_text(encoding="utf-8").strip())
            except ValueError:
                pid = None
        if pid is None:
            pids = sorted(self._find_host_pids())
            pid = pids[0] if pids else None

        msg_parts: list[str] = []
        if running:
            msg_parts.append("Host: BAT")
        else:
            msg_parts.append("Host: TAT")

        if ts_state == "NotInstalled":
            msg_parts.append("Tailscale: chua cai")
            serve_detail = "Cai Tailscale + Log in"
        elif ts_state == "NeedsLogin":
            msg_parts.append("Tailscale: chua dang nhap")
            serve_detail = "Mo app Tailscale -> Log in"
        elif ts_state != "Running":
            msg_parts.append(f"Tailscale: {ts_state}")
            serve_detail = "Doi Connected trong app Tailscale"
        elif dns:
            msg_parts.append(f"TS: {dns}")
            serve_detail = ""
        elif ip:
            msg_parts.append(f"TS IP: {ip}")
            serve_detail = ""
        else:
            msg_parts.append("Tailscale: Running (chua co DNS)")
            serve_detail = "Bat MagicDNS tren admin console"

        if serve:
            msg_parts.append("Funnel: BAT")
            serve_detail = serve_detail or "OK - quet QR tren phone"
        else:
            msg_parts.append("Funnel: TAT")
            if ts_state == "Running":
                serve_detail = (
                    self._last_serve_msg
                    or "Web admin chi CHO PHEP Funnel. Bam 'Bat Funnel' de gan port may nay."
                )
            elif not serve_detail:
                serve_detail = "Can Tailscale Connected truoc"

        if self._last_serve_msg and not serve:
            short = self._last_serve_msg.replace("\n", " ")
            if len(short) > 120:
                short = short[:117] + "..."
            if short not in " · ".join(msg_parts):
                msg_parts.append(short)

        return HostStatus(
            running=running,
            pid=pid,
            local_url=self.local_url(),
            public_url=self.public_url(),
            qr_url=self.qr_url(include_token=True),
            tailscale_ip=ip,
            tailscale_dns=dns,
            serve_active=serve,
            message=" · ".join(msg_parts),
            tailscale_state=ts_state,
            serve_detail=serve_detail,
        )

    def make_qr_image(self, payload: str | None = None, box_size: int = 10):
        """Return PIL Image of QR code (high error correction, no blurry resize)."""
        import qrcode
        from qrcode.constants import ERROR_CORRECT_H

        data = payload or self.qr_url()
        qr = qrcode.QRCode(
            version=None,
            error_correction=ERROR_CORRECT_H,
            box_size=box_size,
            border=3,
        )
        qr.add_data(data)
        qr.make(fit=True)
        return qr.make_image(fill_color="#000000", back_color="#FFFFFF").convert("RGB")
