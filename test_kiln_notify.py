#!/usr/bin/env python3
"""Test moonraker/components/kiln_notify.py with stand-ins for Moonraker,
sending through the vendored Apprise to a local web server (Apprise's
json:// service), with a snapshot from a second local server.

usage: test_kiln_notify.py
"""
import asyncio
import enum
import http.server
import json
import os
import sys
import tempfile
import threading
import types

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(REPO, "python"))

# A "moonraker" package with what the component imports
pkg = types.ModuleType("moonraker")
pkg.__path__ = []
common = types.ModuleType("moonraker.common")


class JobEvent(enum.Enum):
    STANDBY = 1
    STARTED = 2
    PAUSED = 3
    RESUMED = 4
    COMPLETE = 5
    ERROR = 6
    CANCELLED = 7

    def __str__(self):
        return self.name.lower()


common.JobEvent = JobEvent
comps = types.ModuleType("moonraker.components")
comps.__path__ = [os.path.join(REPO, "moonraker", "components")]
sys.modules.update({"moonraker": pkg, "moonraker.common": common,
                    "moonraker.components": comps})
from moonraker.components import kiln_notify as K  # noqa: E402

ok = True


def check(name, cond, detail=""):
    global ok
    print("%-60s %s" % (name, "PASS" if cond else "FAIL %s" % (detail,)))
    ok &= bool(cond)


# Local servers: one takes Apprise's json:// posts, one serves a "snapshot"
received = []
JPEG = b"\xff\xd8\xff\xe0fakejpeg\xff\xd9"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        received.append(json.loads(self.rfile.read(n)))
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.end_headers()
        self.wfile.write(JPEG)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]


class Resp:
    def __init__(self, content, err=False):
        self.content, self.err = content, err

    def has_error(self):
        return self.err


class HttpClient:
    def __init__(self):
        self.fail = False

    async def get(self, url, **kw):
        if self.fail:
            return Resp(b"", True)
        return Resp(JPEG)


class DB:
    def __init__(self):
        self.data = {}

    async def get_item(self, ns, key, default=None):
        return self.data.get((ns, key), default)

    async def insert_item(self, ns, key, value):
        self.data[(ns, key)] = json.loads(json.dumps(value))


class Server:
    error = Exception

    def __init__(self):
        self.db, self.http = DB(), HttpClient()
        self.remote, self.handlers, self.console = {}, {}, []

    def lookup_component(self, name):
        return {"database": self.db, "http_client": self.http}[name]

    def register_remote_method(self, name, cb):
        self.remote[name] = cb

    def register_event_handler(self, name, cb):
        self.handlers[name] = cb

    def send_event(self, name, msg):
        self.console.append(msg)


class Config:
    def __init__(self, server):
        self.server = server

    def get_server(self):
        return self.server

    def get(self, name, default=None):
        return default


async def settle():
    for _ in range(50):
        await asyncio.sleep(0.05)
        if not [t for t in asyncio.all_tasks()
                if t is not asyncio.current_task()]:
            return


async def main():
    # Pure helpers
    check("merge_settings: defaults, bad values dropped",
          K.merge_settings({"urls": ["a://b", 3], "progress": 250,
                            "events": {"paused": False, "x": True},
                            "photo": "yes"})
          == dict(K.DEFAULTS, urls=["a://b"], progress=100, events=dict(
              K.DEFAULTS["events"], paused=False)))
    check("mask_url hides the token",
          K.mask_url("tgram://123456:ABCDEF/999") == "tgram://1234...")
    check("progress_step: 25% steps",
          K.progress_step(.26, 25, 0) == 25
          and K.progress_step(.49, 25, 25) is None
          and K.progress_step(.50, 25, 25) == 50
          and K.progress_step(1.0, 25, 75) is None
          and K.progress_step(.5, 0, 0) is None)
    check("job_message",
          K.job_message("complete", {"filename": "a/part.gcode",
                                     "print_duration": 3725.})
          == "Finished part.gcode (1h 02m)")

    s = Server()
    n = K.load_component(Config(s))
    await n.component_init()
    url = "json://127.0.0.1:%d/" % PORT

    # Nothing set: no sending, a hint
    await s.remote["kiln_notify"](message="hi")
    check("no URL: hint on the console, nothing sent",
          not received and any("NOTIFY_SETUP" in c for c in s.console))
    s.console.clear()
    await s.remote["kiln_notify_setup"](url="nonsense")
    check("an unknown URL is refused",
          any("does not understand" in c for c in s.console)
          and not n.settings["urls"])
    await s.remote["kiln_notify_setup"](url=url, name="AD5X",
                                        progress="25", events="paused=0")
    saved = s.db.data[("kiln_notify", "settings")]
    check("setup saved: URL, name, progress, events",
          saved["urls"] == [url] and saved["name"] == "AD5X"
          and saved["progress"] == 25 and saved["events"]["paused"] is False)
    check("console lists it with the URL masked",
          any("1) json://127." in c for c in s.console)
          and not any(str(PORT) in c for c in s.console))

    # A message with a photo
    await s.remote["kiln_notify"](message="hello", photo="1")
    check("NOTIFY: delivered with name and photo",
          received and received[-1]["message"] == "AD5X: hello"
          and len(received[-1].get("attachments", [])) == 1,
          received[-1:] and {k: v for k, v in received[-1].items()
                             if k != "attachments"})
    received.clear()
    s.http.fail = True
    await s.remote["kiln_notify"](message="no cam")
    check("no camera: sent without photo",
          received and not received[-1].get("attachments"))
    s.http.fail = False
    received.clear()

    # Print events
    stats = {"filename": "box.gcode", "print_duration": 120., "message": ""}
    await s.handlers["job_state:state_changed"](JobEvent.STARTED, {}, stats)
    await s.handlers["job_state:state_changed"](JobEvent.PAUSED, {}, stats)
    await settle()
    check("started sent, paused off by EVENTS",
          [r["message"] for r in received] == ["AD5X: Started box.gcode"])
    received.clear()
    for p in (.1, .26, .3, .51):
        await n._on_status({"virtual_sdcard": {"progress": p}}, 0.)
    await settle()
    check("progress every 25%",
          sorted(r["message"] for r in received)
          == ["AD5X: 25% box.gcode", "AD5X: 50% box.gcode"])
    received.clear()
    await n._on_status({"ifs": {"refill": "slot 2 empty, slot 4 loaded"}}, 0.)
    await n._on_status({"ifs": {"refill": "slot 2 empty, slot 4 loaded"}}, 0.)
    await s.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, dict(stats, print_duration=4000.))
    await settle()
    check("refill once, then finished",
          sorted(r["message"] for r in received) == sorted([
              "AD5X: Auto-refill: slot 2 empty, slot 4 loaded",
              "AD5X: Finished box.gcode (1h 06m)"]))
    received.clear()

    # Remove / clear
    await s.remote["kiln_notify_setup"](remove="2")
    check("REMOVE= out of range refused",
          n.settings["urls"] == [url]
          and any("REMOVE=" in c for c in s.console))
    await s.remote["kiln_notify_setup"](clear="1")
    await s.handlers["job_state:state_changed"](JobEvent.ERROR, {}, stats)
    await settle()
    check("CLEAR=1: nothing more sent", not n.settings["urls"]
          and not received)
    n2 = K.load_component(Config(s))
    await n2.component_init()
    check("settings read back at the next start",
          n2.settings["name"] == "AD5X" and n2.settings["urls"] == [])
    print("ALL PASS" if ok else "FAILURES")
    return ok


tempfile.tempdir = tempfile.mkdtemp()
sys.exit(0 if asyncio.run(main()) else 1)
