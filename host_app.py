"""
DRemoteAI Host App - desktop control panel.

- Start / Stop host
- QR code for phone (Tailscale URL + token)
- Copy link, open local UI, ensure Tailscale Serve
"""

from __future__ import annotations

import logging
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path

# Project root on path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows consoles often use cp1252/cp1258 - avoid UnicodeEncodeError: charmap
from app.win_utf8 import configure as _configure_utf8

_configure_utf8()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    force=True,
)
logger = logging.getLogger("host_app")


def main() -> None:
    try:
        import customtkinter as ctk
        from PIL import Image
    except ImportError:
        print("Missing deps. Run:")
        print(r"  .\.venv\Scripts\pip install customtkinter qrcode[pil] pillow psutil")
        raise SystemExit(1)

    from app import read_version_file
    from app.host_manager import HostManager

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("green")

    mgr = HostManager(ROOT)
    app_version = read_version_file()

    app = ctk.CTk()
    app.title(f"DRemoteAI Host v{app_version}")
    # Fit common laptop screens; content scales with window
    app.geometry("480x700+60+40")
    app.minsize(360, 520)
    try:
        app.lift()
        app.attributes("-topmost", True)
        app.after(600, lambda: app.attributes("-topmost", False))
        app.focus_force()
    except Exception:
        pass

    # Outer scroll so short screens still reach QR / buttons
    scroll = ctk.CTkScrollableFrame(app, fg_color="transparent")
    scroll.pack(fill="both", expand=True, padx=0, pady=0)
    body = scroll

    # --- header ---
    header = ctk.CTkFrame(body, fg_color="transparent")
    header.pack(fill="x", padx=16, pady=(14, 6))
    title_row = ctk.CTkFrame(header, fg_color="transparent")
    title_row.pack(fill="x")
    ctk.CTkLabel(
        title_row,
        text="DRemoteAI",
        font=ctk.CTkFont(size=20, weight="bold"),
    ).pack(side="left")
    ctk.CTkLabel(
        title_row,
        text=f"v{app_version}",
        text_color=("gray40", "gray60"),
        font=ctk.CTkFont(size=12),
    ).pack(side="left", padx=(10, 0), pady=(6, 0))
    subtitle = ctk.CTkLabel(
        header,
        text="Start host · quét QR trên điện thoại · ra lệnh Grok agent",
        text_color=("gray40", "gray70"),
        font=ctk.CTkFont(size=12),
        wraplength=400,
        justify="left",
    )
    subtitle.pack(anchor="w", pady=(2, 0))

    # --- status ---
    status_frame = ctk.CTkFrame(body)
    status_frame.pack(fill="x", padx=16, pady=6)
    status_dot = ctk.CTkLabel(status_frame, text="●", font=ctk.CTkFont(size=16), text_color="gray")
    status_dot.grid(row=0, column=0, padx=(12, 6), pady=10, sticky="nw")
    status_label = ctk.CTkLabel(
        status_frame,
        text="Đang kiểm tra…",
        font=ctk.CTkFont(size=12),
        anchor="w",
        justify="left",
        wraplength=360,
    )
    status_label.grid(row=0, column=1, padx=(0, 12), pady=10, sticky="ew")
    status_frame.grid_columnconfigure(1, weight=1)

    # --- controls ---
    controls = ctk.CTkFrame(body, fg_color="transparent")
    controls.pack(fill="x", padx=16, pady=4)

    btn_start = ctk.CTkButton(
        controls,
        text="▶  START",
        height=48,
        font=ctk.CTkFont(size=15, weight="bold"),
        fg_color="#1f7a4c",
        hover_color="#26965d",
    )
    btn_start.pack(side="left", expand=True, fill="x", padx=(0, 6))
    btn_stop = ctk.CTkButton(
        controls,
        text="■  STOP",
        height=48,
        fg_color="#8b2e2e",
        hover_color="#a83838",
        font=ctk.CTkFont(size=15, weight="bold"),
    )
    btn_stop.pack(side="left", expand=True, fill="x", padx=(6, 0))

    # --- secondary actions ---
    secondary = ctk.CTkFrame(body, fg_color="transparent")
    secondary.pack(fill="x", padx=16, pady=4)
    btn_serve = ctk.CTkButton(
        secondary,
        text="Bat Funnel",
        height=34,
        fg_color="#1e3a5f",
        hover_color="#2a4f7a",
    )
    btn_serve.pack(side="left", expand=True, fill="x", padx=(0, 4))
    btn_refresh = ctk.CTkButton(
        secondary,
        text="Lam moi",
        height=34,
        fg_color="#2a2a2a",
        hover_color="#3a3a3a",
    )
    btn_refresh.pack(side="left", expand=True, fill="x", padx=4)
    btn_local = ctk.CTkButton(
        secondary, text="UI local", height=34, fg_color="#2a2a2a", hover_color="#3a3a3a"
    )
    btn_local.pack(side="left", expand=True, fill="x", padx=4)
    btn_copy = ctk.CTkButton(
        secondary, text="Copy link", height=34, fg_color="#2a2a2a", hover_color="#3a3a3a"
    )
    btn_copy.pack(side="left", expand=True, fill="x", padx=(4, 0))

    # --- URL ---
    url_frame = ctk.CTkFrame(body)
    url_frame.pack(fill="x", padx=16, pady=6)
    ctk.CTkLabel(
        url_frame,
        text="Link điện thoại (Tailscale / Funnel)",
        text_color="gray70",
        font=ctk.CTkFont(size=11),
    ).pack(anchor="w", padx=12, pady=(8, 2))
    url_var = tk.StringVar(value="")
    url_entry = ctk.CTkEntry(url_frame, textvariable=url_var, height=34, font=ctk.CTkFont(size=11))
    url_entry.pack(fill="x", padx=12, pady=(0, 8))

    # --- QR (responsive) ---
    qr_frame = ctk.CTkFrame(body)
    qr_frame.pack(fill="both", expand=True, padx=16, pady=6)
    ctk.CTkLabel(
        qr_frame,
        text="Quét QR bằng camera điện thoại",
        font=ctk.CTkFont(size=13, weight="bold"),
    ).pack(pady=(10, 2))
    qr_sub = ctk.CTkLabel(
        qr_frame,
        text="QR tự co theo cửa sổ — kéo to cửa sổ nếu cần quét dễ hơn",
        text_color="gray60",
        font=ctk.CTkFont(size=11),
        wraplength=360,
    )
    qr_sub.pack(padx=10)

    # White panel keeps quiet zone readable on dark theme
    qr_canvas_wrap = ctk.CTkFrame(qr_frame, fg_color="#ffffff", corner_radius=12)
    qr_canvas_wrap.pack(padx=12, pady=10)
    qr_label = ctk.CTkLabel(qr_canvas_wrap, text="", fg_color="#ffffff")
    qr_label.pack(padx=10, pady=10)

    qr_hint = ctk.CTkLabel(
        qr_frame,
        text="",
        text_color="gray60",
        font=ctk.CTkFont(size=10),
        wraplength=360,
        justify="left",
    )
    qr_hint.pack(padx=12, pady=(0, 6))

    include_token = ctk.CTkCheckBox(
        qr_frame,
        text="Nhúng mã vào QR (link /j/XXXX — vào chat ngay)",
        font=ctk.CTkFont(size=12),
    )
    include_token.select()
    include_token.pack(pady=(0, 6), padx=12, anchor="w")

    btn_rotate = ctk.CTkButton(
        qr_frame,
        text="Đổi mã QR (thu hồi mã cũ)",
        height=30,
        fg_color="#2a2a2a",
        hover_color="#3a3a3a",
        font=ctk.CTkFont(size=12),
    )
    btn_rotate.pack(pady=(0, 12), padx=12, fill="x")

    # --- footer ---
    footer = ctk.CTkLabel(
        body,
        text="Host localhost · Funnel public HTTPS · bảo vệ bằng mã QR/token",
        text_color="gray50",
        font=ctk.CTkFont(size=10),
        wraplength=400,
    )
    footer.pack(pady=(0, 14), padx=16)

    state: dict = {
        "qr_img": None,
        "busy": False,
        "last_payload": "",
        "last_side": 0,
        "resize_after": None,
        "pil_base": None,  # minimal-module PIL for crisp rescale
    }

    def content_width() -> int:
        try:
            w = int(app.winfo_width())
        except Exception:
            w = 480
        if w < 100:
            w = 480
        return max(280, w - 48)

    def qr_target_side() -> int:
        """Pick QR pixel size from window size — readable without maximizing."""
        w = content_width()
        try:
            h = int(app.winfo_height())
        except Exception:
            h = 700
        if h < 100:
            h = 700
        # Leave room for buttons/status; bias toward larger QR on tall windows
        by_width = w - 56
        by_height = max(160, h - 420)
        side = min(by_width, by_height, 420)
        # Floor so phone cameras still resolve modules on small windows
        return max(180, int(side))

    def apply_wraplengths() -> None:
        wrap = max(240, content_width() - 24)
        status_label.configure(wraplength=wrap - 40)
        subtitle.configure(wraplength=wrap)
        qr_sub.configure(wraplength=wrap)
        qr_hint.configure(wraplength=wrap)
        footer.configure(wraplength=wrap)

    def render_qr(payload: str, *, force: bool = False) -> None:
        side = qr_target_side()
        if (
            not force
            and payload == state["last_payload"]
            and abs(side - state["last_side"]) < 12
            and state["qr_img"] is not None
        ):
            return

        try:
            # Generate small sharp modules, then NEAREST-scale to target size
            if state["pil_base"] is None or payload != state["last_payload"]:
                base = mgr.make_qr_image(payload, box_size=2)
                state["pil_base"] = base
            else:
                base = state["pil_base"]

            bw, bh = base.size
            # Integer scale when possible (crisp); else NEAREST free scale
            if bw > 0 and side >= bw:
                factor = max(1, side // bw)
                out_side = bw * factor
                # Prefer filling most of target without overshooting much
                if out_side < side * 0.85:
                    pil = base.resize((side, side), Image.Resampling.NEAREST)
                    out_side = side
                else:
                    pil = base.resize((out_side, out_side), Image.Resampling.NEAREST)
            else:
                pil = base.resize((side, side), Image.Resampling.NEAREST)
                out_side = side

            ctk_img = ctk.CTkImage(light_image=pil, dark_image=pil, size=(out_side, out_side))
            state["qr_img"] = ctk_img
            state["last_payload"] = payload
            state["last_side"] = out_side
            qr_label.configure(image=ctk_img, text="")
            # Panel hugs QR so quiet zone is visible
            pad = max(8, min(16, out_side // 24))
            qr_label.pack_configure(padx=pad, pady=pad)
        except Exception as e:
            state["qr_img"] = None
            state["pil_base"] = None
            qr_label.configure(image=None, text=f"QR lỗi: {e}")

    def set_busy(busy: bool, *, keep_stop: bool = True) -> None:
        """While busy, keep STOP usable so user can recover if start hangs."""
        state["busy"] = busy
        if busy:
            btn_start.configure(state="disabled")
            btn_serve.configure(state="disabled")
            # Always allow Stop during ops (kill stuck host)
            if keep_stop:
                btn_stop.configure(state="normal")
        else:
            st = mgr.status()
            btn_start.configure(state="disabled" if st.running else "normal")
            btn_stop.configure(state="normal" if st.running else "disabled")
            btn_serve.configure(state="normal")

    def set_status_text(text: str, color: str | None = None) -> None:
        status_label.configure(text=text)
        if color:
            status_dot.configure(text_color=color)

    def refresh_ui(*, force_qr: bool = False) -> None:
        apply_wraplengths()
        st = mgr.status()
        if st.running and st.serve_active:
            status_dot.configure(text_color="#3dd68c")
        elif st.running:
            status_dot.configure(text_color="#f0c14b")  # host on, funnel off
        else:
            status_dot.configure(text_color="#ff6b6b")

        extra = ""
        if st.pid:
            extra += f" · PID {st.pid}"
        if st.serve_detail and not st.serve_active:
            extra += f"\n=> {st.serve_detail}"
        status_label.configure(text=st.message + extra)

        payload = mgr.qr_url(include_token=bool(include_token.get()))
        url_var.set(st.public_url)

        render_qr(payload, force=force_qr)

        token_note = "co ma join" if include_token.get() else "chi URL"
        show = payload
        if len(show) > 72:
            show = show[:34] + "..." + show[-28:]
        qr_hint.configure(text=f"QR ({token_note}): {show}")

        if not state.get("busy"):
            btn_start.configure(state="disabled" if st.running else "normal")
            btn_stop.configure(state="normal" if st.running else "disabled")
            btn_serve.configure(state="normal")

    def on_resize(_event=None) -> None:
        aid = state.get("resize_after")
        if aid is not None:
            try:
                app.after_cancel(aid)
            except Exception:
                pass

        def later() -> None:
            state["resize_after"] = None
            if state["busy"]:
                return
            try:
                apply_wraplengths()
                if state["last_payload"]:
                    render_qr(state["last_payload"], force=False)
                else:
                    refresh_ui()
            except Exception:
                logger.exception("resize refresh failed")

        state["resize_after"] = app.after(120, later)

    def run_bg(fn, on_done=None, *, progress: str | None = None) -> None:
        def worker() -> None:
            err = None
            try:
                fn()
            except Exception as e:
                err = e
                logger.exception("background task failed")

            def done() -> None:
                set_busy(False)
                refresh_ui(force_qr=True)
                if err:
                    set_status_text(f"Loi: {err}", "#f0c14b")
                if on_done:
                    on_done(err)

            app.after(0, done)

        if progress:
            set_status_text(progress, "#f0c14b")
        set_busy(True, keep_stop=True)
        threading.Thread(target=worker, daemon=True).start()

    def on_start() -> None:
        """Start host first (fast), then attach Funnel (may take a few seconds)."""
        notes: dict[str, str] = {"serve": ""}

        def work() -> None:
            # 1) Local host first so phone UI works even if Funnel fails later
            mgr.start()
            # 2) Funnel after host is healthy (admin web only ALLOWS; this attaches port)
            notes["serve"] = mgr.ensure_tailscale_serve(public=True)
            logger.info("tailscale expose: %s", notes["serve"])

        def after(err) -> None:
            if err:
                return
            st = mgr.status()
            serve_msg = notes.get("serve") or ""
            if st.running and st.serve_active:
                set_status_text(f"{st.message}\n=> {serve_msg or 'San sang - quet QR'}", "#3dd68c")
            elif st.running:
                set_status_text(
                    f"{st.message}\n=> Host BAT nhung Funnel TAT. {serve_msg or st.serve_detail}",
                    "#f0c14b",
                )
            else:
                set_status_text(f"{st.message}\n=> Start that bai", "#ff6b6b")

        run_bg(work, on_done=after, progress="Dang START host + Funnel...")

    def on_stop() -> None:
        def work() -> None:
            mgr.stop()

        def after(err) -> None:
            if err:
                return
            st = mgr.status()
            if st.running:
                set_status_text(f"{st.message}\n=> Stop chua het - bam STOP lai", "#f0c14b")
            else:
                set_status_text("Host: TAT · da dung", "#ff6b6b")

        run_bg(work, on_done=after, progress="Dang STOP host...")

    def on_serve() -> None:
        result: dict[str, str] = {"msg": ""}

        def work() -> None:
            # Ensure host is up first (Funnel without local server is useless for phone)
            if not mgr.health_ok():
                mgr.start()
            result["msg"] = mgr.ensure_tailscale_serve(public=True)
            logger.info("tailscale expose: %s", result["msg"])

        def after(err) -> None:
            if err:
                return
            msg = result.get("msg") or ""
            st = mgr.status()
            if st.serve_active:
                set_status_text(f"{st.message}\n=> {msg}", "#3dd68c")
            else:
                set_status_text(f"{st.message}\n=> {msg or st.serve_detail}", "#f0c14b")

        run_bg(work, on_done=after, progress="Dang bat Funnel...")

    def on_refresh() -> None:
        state["pil_base"] = None
        refresh_ui(force_qr=True)
        st = mgr.status()
        set_status_text(
            st.message + (f"\n=> {st.serve_detail}" if st.serve_detail else ""),
            "#3dd68c" if (st.running and st.serve_active) else "#f0c14b" if st.running else "#ff6b6b",
        )

    def on_local() -> None:
        webbrowser.open(mgr.local_url())

    def on_copy() -> None:
        payload = mgr.qr_url(include_token=bool(include_token.get()))
        app.clipboard_clear()
        app.clipboard_append(payload)
        set_status_text("Da copy link vao clipboard", "#3dd68c")

    def on_toggle_token() -> None:
        state["pil_base"] = None
        refresh_ui(force_qr=True)

    def on_rotate() -> None:
        def work() -> None:
            mgr.rotate_join_code()

        def after(_err) -> None:
            state["pil_base"] = None

        run_bg(work, on_done=after, progress="Doi ma QR...")

    btn_start.configure(command=on_start)
    btn_stop.configure(command=on_stop)
    btn_serve.configure(command=on_serve)
    btn_refresh.configure(command=on_refresh)
    btn_local.configure(command=on_local)
    btn_copy.configure(command=on_copy)
    include_token.configure(command=on_toggle_token)
    btn_rotate.configure(command=on_rotate)

    app.bind("<Configure>", on_resize)

    def tick() -> None:
        if not state["busy"]:
            try:
                refresh_ui(force_qr=False)
            except Exception:
                logger.exception("refresh failed")
        app.after(3000, tick)

    # First paint after widgets have real sizes
    def first_paint() -> None:
        refresh_ui(force_qr=True)

    app.after(80, first_paint)
    app.after(3000, tick)
    app.mainloop()


if __name__ == "__main__":
    main()
