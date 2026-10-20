# kiln-notify: print notifications through Apprise (Telegram, Discord,
# Matrix, ntfy, Pushover, e-mail and 100+ more), set up from the console
#
# Kiln OS plugin (plugin API 1.3): Moonraker loads this component from the
# plugin's moonraker/components and Apprise from its python/ directory.
# The settings live in Moonraker's database (namespace "kiln_notify"), so
# changing them needs no file edit and no restart:
#
#   urls      Apprise URLs, e.g. "tgram://BOTTOKEN/CHATID"
#   name      printer name in front of every message ("" = none)
#   events    on/off per event: started, complete, error, cancelled,
#             paused, resumed, shutdown, refill, interrupted
#   progress  a message every N % of a print (0 = off)
#   photo     attach a camera snapshot (snapshot_url) when there is one
#
# Klipper macros (plugin.cfg) call the remote methods "kiln_notify" (send
# a message) and "kiln_notify_setup" (change settings); replies go to the
# console. [kiln_notify] options: snapshot_url.
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import asyncio
import logging
import os
import tempfile
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import apprise

from ..common import JobEvent

if TYPE_CHECKING:
    from ..confighelper import ConfigHelper

NAMESPACE = "kiln_notify"
EVENTS = ("started", "complete", "error", "cancelled", "paused", "resumed",
          "shutdown", "refill", "interrupted")
DEFAULTS: Dict[str, Any] = {
    "urls": [],
    "name": "",
    "events": {e: True for e in EVENTS},
    "progress": 0,
    "photo": True,
}
TEXT = {
    "started": "Started {file}",
    "complete": "Finished {file} ({duration})",
    "error": "Print failed: {file}. {message}",
    "cancelled": "Cancelled {file}",
    "paused": "Paused {file}. {message}",
    "resumed": "Resumed {file}",
}


def merge_settings(saved: Any) -> Dict[str, Any]:
    """The saved settings over the defaults (unknown keys dropped)."""
    s = {k: (dict(v) if isinstance(v, dict) else
             list(v) if isinstance(v, list) else v)
         for k, v in DEFAULTS.items()}
    if not isinstance(saved, dict):
        return s
    if isinstance(saved.get("urls"), list):
        s["urls"] = [u for u in saved["urls"] if isinstance(u, str) and u]
    if isinstance(saved.get("name"), str):
        s["name"] = saved["name"]
    if isinstance(saved.get("events"), dict):
        for e in EVENTS:
            if isinstance(saved["events"].get(e), bool):
                s["events"][e] = saved["events"][e]
    if isinstance(saved.get("progress"), int) and \
            not isinstance(saved.get("progress"), bool):
        s["progress"] = max(0, min(100, saved["progress"]))
    if isinstance(saved.get("photo"), bool):
        s["photo"] = saved["photo"]
    return s


def mask_url(url: str) -> str:
    """Scheme and the first characters only: URLs hold tokens."""
    scheme, sep, rest = url.partition("://")
    if not sep:
        return url[:4] + "..."
    return "%s://%s..." % (scheme, rest[:4])


def duration(seconds: float) -> str:
    m = int(seconds // 60)
    return "%dh %02dm" % (m // 60, m % 60) if m >= 60 else "%dm" % m


def job_message(event: str, stats: Dict[str, Any]) -> str:
    fmt = TEXT.get(event, event)
    return fmt.format(
        file=os.path.basename(stats.get("filename") or "") or "(no file)",
        duration=duration(stats.get("print_duration") or 0.),
        message=stats.get("message") or "").strip()


def progress_step(progress: float, step: int, last: int) -> Optional[int]:
    """The step (multiple of step %) a print has newly reached, or None."""
    if step <= 0:
        return None
    reached = int(progress * 100 + 1e-6) // step * step
    if reached > last and 0 < reached < 100:
        return reached
    return None


class KilnNotify:
    def __init__(self, config: ConfigHelper) -> None:
        self.server = config.get_server()
        self.snapshot_url = config.get(
            "snapshot_url", "http://127.0.0.1/webcam/?action=snapshot")
        self.db = self.server.lookup_component("database")
        self.settings: Dict[str, Any] = merge_settings(None)
        self.file = ""
        self.last_step = 0
        self.last_refill = None
        self.server.register_remote_method("kiln_notify", self._remote_notify)
        self.server.register_remote_method(
            "kiln_notify_setup", self._remote_setup)
        self.server.register_event_handler(
            "job_state:state_changed", self._on_job_state)
        self.server.register_event_handler(
            "server:klippy_ready", self._on_ready)
        self.server.register_event_handler(
            "server:klippy_shutdown", self._on_shutdown)
        logging.info("kiln_notify: Apprise %s", apprise.__version__)

    async def component_init(self) -> None:
        saved = await self.db.get_item(NAMESPACE, "settings", None)
        self.settings = merge_settings(saved)

    async def _save(self) -> None:
        await self.db.insert_item(NAMESPACE, "settings", self.settings)

    def _console(self, msg: str) -> None:
        for line in msg.splitlines():
            self.server.send_event("server:gcode_response",
                                   "// notify: " + line)

    # Sending
    async def _snapshot(self) -> Optional[str]:
        client = self.server.lookup_component("http_client")
        try:
            resp = await client.get(self.snapshot_url, enable_cache=False,
                                    connect_timeout=3., request_timeout=8.)
        except Exception:
            return None
        if resp.has_error() or not resp.content:
            return None
        fd, path = tempfile.mkstemp(prefix="kiln-notify-", suffix=".jpg")
        with os.fdopen(fd, "wb") as f:
            f.write(resp.content)
        return path

    async def send(self, message: str, photo: Optional[bool] = None,
                   urls: Optional[List[str]] = None) -> bool:
        urls = self.settings["urls"] if urls is None else urls
        if not urls:
            return False
        ap = apprise.Apprise()
        for u in urls:
            ap.add(u)
        if self.settings["name"]:
            message = "%s: %s" % (self.settings["name"], message)
        if photo is None:
            photo = self.settings["photo"]
        path = await self._snapshot() if photo else None
        try:
            ok = await ap.async_notify(body=message, title="",
                                       attach=[path] if path else None)
        except Exception:
            logging.exception("kiln_notify: sending failed")
            ok = False
        finally:
            if path is not None:
                os.unlink(path)
        if not ok:
            logging.info("kiln_notify: not delivered: %s", message)
        return bool(ok)

    def _send_bg(self, message: str, photo: Optional[bool] = None) -> None:
        asyncio.create_task(self.send(message, photo))

    def _wants(self, event: str) -> bool:
        return bool(self.settings["urls"]) and \
            self.settings["events"].get(event, False)

    # Events
    async def _on_job_state(self, job_event: JobEvent,
                            prev_stats: Dict[str, Any],
                            new_stats: Dict[str, Any]) -> None:
        evt = str(job_event)
        if job_event == JobEvent.STARTED:
            self.file = new_stats.get("filename") or ""
            self.last_step = 0
        if evt in TEXT and self._wants(evt):
            self._send_bg(job_message(evt, new_stats))

    async def _on_ready(self) -> None:
        kapis = self.server.lookup_component("klippy_apis")
        objs: Dict[str, Any] = {"virtual_sdcard": ["progress"],
                                "print_stats": ["state"],
                                "ifs": ["refill"],
                                "ad5x_resume": ["available", "file"]}
        try:
            status = await kapis.subscribe_objects(objs, self._on_status)
        except self.server.error:
            return
        self.last_refill = (status.get("ifs") or {}).get("refill")
        res = status.get("ad5x_resume") or {}
        if res.get("available") and self._wants("interrupted"):
            self._send_bg("A print was interrupted (power cut?): %s. "
                          "RESUME_INTERRUPTED CONFIRM=1 continues it."
                          % os.path.basename(res.get("file") or ""))

    async def _on_status(self, status: Dict[str, Any],
                         eventtime: float) -> None:
        refill = (status.get("ifs") or {}).get("refill")
        if refill and refill != self.last_refill:
            self.last_refill = refill
            if self._wants("refill"):
                self._send_bg("Auto-refill: %s" % refill)
        prog = (status.get("virtual_sdcard") or {}).get("progress")
        if prog is not None and self.settings["urls"]:
            step = progress_step(prog, self.settings["progress"],
                                 self.last_step)
            if step is not None:
                self.last_step = step
                self._send_bg("%d%% %s" % (step, os.path.basename(
                    self.file)), photo=self.settings["photo"])

    async def _on_shutdown(self) -> None:
        if self._wants("shutdown"):
            self._send_bg("Klipper shut down (error); check the printer.",
                          photo=False)

    # Remote methods (Klipper macros)
    async def _remote_notify(self, message: str = "",
                             photo: Any = None) -> None:
        if not self.settings["urls"]:
            self._console("no URL set (NOTIFY_SETUP URL=...)")
            return
        p = None if photo in (None, "", -1, "-1") else str(photo) in (
            "1", "True", "true")
        if not await self.send(message or "Test from Kiln OS", p):
            self._console("not delivered; see moonraker.log")

    async def _remote_setup(self, url: str = "", remove: str = "",
                            clear: Any = 0, name: Any = None,
                            progress: Any = None, photo: Any = None,
                            events: str = "", test: Any = 0) -> None:
        s = self.settings
        msgs = []
        if str(clear) == "1":
            s["urls"] = []
            msgs.append("all URLs removed")
        if url:
            if not apprise.Apprise().add(url):
                self._console("Apprise does not understand that URL")
                return
            if url not in s["urls"]:
                s["urls"].append(url)
            msgs.append("added %s" % mask_url(url))
        if remove:
            try:
                i = int(remove) - 1
                gone = s["urls"].pop(i)
                msgs.append("removed %s" % mask_url(gone))
            except (ValueError, IndexError):
                self._console("REMOVE= takes the number NOTIFY_SETUP lists")
                return
        if name is not None:
            s["name"] = str(name)
        if progress is not None:
            try:
                s["progress"] = max(0, min(100, int(progress)))
            except ValueError:
                self._console("PROGRESS= takes a percentage (0 = off)")
                return
        if photo is not None and str(photo) != "":
            s["photo"] = str(photo) == "1"
        for item in events.replace(",", " ").split():
            key, _, val = item.partition("=")
            if key not in EVENTS or val not in ("0", "1"):
                self._console("EVENTS= takes e.g. paused=0,refill=1; events: "
                              + ", ".join(EVENTS))
                return
            s["events"][key] = val == "1"
        await self._save()
        lines = msgs + ["URLs: %s" % (", ".join(
            "%d) %s" % (i + 1, mask_url(u)) for i, u in enumerate(s["urls"]))
            or "none (NOTIFY_SETUP URL=...)"),
            "name: %s, photo: %s, progress: %s" % (
                s["name"] or "-", "on" if s["photo"] else "off",
                "every %d%%" % s["progress"] if s["progress"] else "off"),
            "events: " + " ".join("%s=%d" % (e, s["events"][e])
                                  for e in EVENTS)]
        self._console("\n".join(lines))
        if str(test) == "1" and s["urls"]:
            ok = await self.send("Test from Kiln OS")
            self._console("test sent" if ok else
                          "test not delivered; see moonraker.log")


def load_component(config: ConfigHelper) -> KilnNotify:
    return KilnNotify(config)
