from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class StreamEvent:
    type: str  # text | thought | tool | end | error | status
    data: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    text: str
    session_id: str | None
    stop_reason: str | None = None
    error: str | None = None
    raw_end: dict[str, Any] | None = None


EventCallback = Callable[[StreamEvent], Any]


class GrokRunner:
    """Run Grok Build headless mode and stream NDJSON events."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._sem = asyncio.Semaphore(max(1, settings.max_concurrent_jobs))
        self._active: dict[str, asyncio.subprocess.Process] = {}
        self._lock = asyncio.Lock()

    def resolve_bin(self) -> str:
        configured = (self.settings.grok_bin or "grok").strip()
        if Path(configured).is_file():
            return str(Path(configured).resolve())
        found = shutil.which(configured)
        if found:
            return found
        home_bin = Path.home() / ".grok" / "bin" / "grok.exe"
        if home_bin.is_file():
            return str(home_bin)
        home_bin_unix = Path.home() / ".grok" / "bin" / "grok"
        if home_bin_unix.is_file():
            return str(home_bin_unix)
        return configured

    @staticmethod
    def _with_workspace_context(prompt: str, cwd: Path) -> str:
        """
        Tell the agent the active workspace on every turn.

        Grok may still hold prior chat memory; an explicit path reduces
        confusion after remote folder switches.
        """
        root = str(cwd)
        header = (
            f"[Active workspace on host PC: {root}]\n"
            "Treat this directory as the project root for listing, reading, editing, "
            "and running commands unless the user names a different absolute path.\n"
            "Do not assume Desktop or a previous project unless that is the path above.\n\n"
        )
        return header + prompt

    def build_command(
        self,
        prompt: str,
        *,
        cwd: Path,
        resume_session_id: str | None = None,
        stream: bool = True,
    ) -> list[str]:
        # Always reinforce workspace via rules (merged with user GROK_RULES)
        workspace_rule = (
            f"Your working directory (cwd) is exactly: {cwd}. "
            "Prefer relative paths under this directory. "
            "If you need to inspect the project, list this directory first."
        )
        rules = workspace_rule
        if self.settings.grok_rules.strip():
            rules = workspace_rule + " " + self.settings.grok_rules.strip()

        cmd: list[str] = [
            self.resolve_bin(),
            "-p",
            prompt,
            "--cwd",
            str(cwd),
            "--output-format",
            "streaming-json" if stream else "json",
            "--no-auto-update",
            "--rules",
            rules,
        ]
        if self.settings.grok_model.strip():
            cmd.extend(["-m", self.settings.grok_model.strip()])
        if self.settings.grok_yolo:
            cmd.append("--yolo")
        if resume_session_id:
            cmd.extend(["--resume", resume_session_id])
        return cmd

    async def run(
        self,
        prompt: str,
        *,
        cwd: Path | None = None,
        resume_session_id: str | None = None,
        job_id: str | None = None,
        on_event: EventCallback | None = None,
    ) -> RunResult:
        work_cwd = Path(cwd or self.settings.grok_cwd)
        try:
            work_cwd = work_cwd.expanduser().resolve(strict=False)
        except OSError:
            work_cwd = work_cwd.expanduser()

        if not work_cwd.exists():
            return RunResult(
                text="",
                session_id=resume_session_id,
                error=f"Working directory does not exist: {work_cwd}",
            )

        full_prompt = self._with_workspace_context(prompt, work_cwd)
        cmd = self.build_command(
            full_prompt,
            cwd=work_cwd,
            resume_session_id=resume_session_id,
            stream=True,
        )
        env = os.environ.copy()
        env.setdefault("GROK_DISABLE_AUTOUPDATER", "1")

        async with self._sem:
            logger.info(
                "Starting grok job cwd=%s resume=%s",
                work_cwd,
                resume_session_id or "(new session)",
            )
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(work_cwd),
                    env=env,
                )
            except FileNotFoundError:
                return RunResult(
                    text="",
                    session_id=resume_session_id,
                    error=(
                        f"Could not find grok binary: {self.resolve_bin()}. "
                        "Install Grok Build or set GROK_BIN in .env"
                    ),
                )
            except OSError as e:
                return RunResult(
                    text="",
                    session_id=resume_session_id,
                    error=f"Failed to start grok: {e}",
                )

            jid = job_id or str(proc.pid)
            async with self._lock:
                self._active[jid] = proc

            text_parts: list[str] = []
            session_id: str | None = resume_session_id
            stop_reason: str | None = None
            error: str | None = None
            raw_end: dict[str, Any] | None = None
            stderr_chunks: list[bytes] = []

            async def _drain_stderr() -> None:
                assert proc.stderr is not None
                while True:
                    chunk = await proc.stderr.read(4096)
                    if not chunk:
                        break
                    stderr_chunks.append(chunk)

            async def _emit(ev: StreamEvent) -> None:
                if on_event is None:
                    return
                maybe = on_event(ev)
                if asyncio.iscoroutine(maybe) or isinstance(maybe, Awaitable):
                    await maybe  # type: ignore[misc]

            stderr_task = asyncio.create_task(_drain_stderr())
            await _emit(StreamEvent(type="status", data="running"))

            timeout = self.settings.job_timeout_seconds
            try:
                if timeout and timeout > 0:
                    session_id, stop_reason, error, raw_end = await asyncio.wait_for(
                        self._consume_stdout(
                            proc,
                            text_parts=text_parts,
                            emit=_emit,
                            resume_session_id=resume_session_id,
                        ),
                        timeout=timeout,
                    )
                else:
                    session_id, stop_reason, error, raw_end = await self._consume_stdout(
                        proc,
                        text_parts=text_parts,
                        emit=_emit,
                        resume_session_id=resume_session_id,
                    )
            except asyncio.TimeoutError:
                error = f"Job timed out after {timeout}s"
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                await _emit(StreamEvent(type="error", data=error))
            finally:
                await stderr_task
                try:
                    await proc.wait()
                except Exception:
                    pass
                async with self._lock:
                    self._active.pop(jid, None)

            if error is None and proc.returncode not in (0, None):
                err_text = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
                if not "".join(text_parts).strip():
                    error = err_text or f"grok exited with code {proc.returncode}"
                    await _emit(StreamEvent(type="error", data=error))
                elif err_text and not error:
                    logger.warning("grok stderr (exit %s): %s", proc.returncode, err_text[:500])

            final_text = "".join(text_parts).strip()
            if error and not final_text:
                final_text = f"⚠️ {error}"

            await _emit(
                StreamEvent(
                    type="end",
                    data=final_text,
                    meta={
                        "sessionId": session_id,
                        "stopReason": stop_reason,
                        "error": error,
                    },
                )
            )
            return RunResult(
                text=final_text,
                session_id=session_id,
                stop_reason=stop_reason,
                error=error,
                raw_end=raw_end,
            )

    async def _consume_stdout(
        self,
        proc: asyncio.subprocess.Process,
        *,
        text_parts: list[str],
        emit: Callable[[StreamEvent], Awaitable[None]],
        resume_session_id: str | None,
    ) -> tuple[str | None, str | None, str | None, dict[str, Any] | None]:
        session_id: str | None = resume_session_id
        stop_reason: str | None = None
        error: str | None = None
        raw_end: dict[str, Any] | None = None
        assert proc.stdout is not None

        while True:
            line_b = await proc.stdout.readline()
            if not line_b:
                break
            line = line_b.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                text_parts.append(line + "\n")
                await emit(StreamEvent(type="text", data=line + "\n"))
                continue

            etype = event.get("type")
            if etype == "text":
                chunk = event.get("data") or event.get("text") or ""
                text_parts.append(chunk)
                await emit(StreamEvent(type="text", data=chunk))
            elif etype == "thought":
                chunk = event.get("data") or ""
                await emit(StreamEvent(type="thought", data=chunk))
            elif etype in ("tool", "tool_call", "tool_call_update"):
                title = event.get("title") or event.get("data") or etype
                await emit(StreamEvent(type="tool", data=str(title), meta=event))
            elif etype == "error":
                error = event.get("message") or event.get("data") or "Unknown grok error"
                if event.get("sessionId"):
                    session_id = event["sessionId"]
                await emit(StreamEvent(type="error", data=error, meta=event))
            elif etype == "end":
                raw_end = event
                session_id = event.get("sessionId") or session_id
                stop_reason = event.get("stopReason")
                if not text_parts and event.get("text"):
                    text_parts.append(event["text"])
                    await emit(StreamEvent(type="text", data=event["text"]))
            elif etype == "max_turns_reached":
                await emit(StreamEvent(type="status", data="max_turns_reached", meta=event))
            else:
                await emit(StreamEvent(type="status", data=etype or "unknown", meta=event))

        return session_id, stop_reason, error, raw_end

    async def cancel(self, job_id: str) -> bool:
        async with self._lock:
            proc = self._active.get(job_id)
            if not proc:
                return False
            try:
                proc.terminate()
            except ProcessLookupError:
                return False
            return True

    async def cancel_all(self) -> int:
        async with self._lock:
            procs = list(self._active.values())
            self._active.clear()
        n = 0
        for proc in procs:
            try:
                proc.terminate()
                n += 1
            except ProcessLookupError:
                pass
        return n

    def stream_run(
        self,
        prompt: str,
        *,
        cwd: Path | None = None,
        resume_session_id: str | None = None,
        job_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        queue: asyncio.Queue[StreamEvent | None] = asyncio.Queue()

        async def _on_event(ev: StreamEvent) -> None:
            await queue.put(ev)

        async def _worker() -> None:
            try:
                await self.run(
                    prompt,
                    cwd=cwd,
                    resume_session_id=resume_session_id,
                    job_id=job_id,
                    on_event=_on_event,
                )
            finally:
                await queue.put(None)

        async def _gen() -> AsyncIterator[StreamEvent]:
            task = asyncio.create_task(_worker())
            try:
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    yield item
            finally:
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass

        return _gen()
