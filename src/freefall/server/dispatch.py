"""Per-run bridge from the streaming planner to an acknowledging client."""

import asyncio
import base64
import math
import os
import re
import sys
import time
import uuid
from contextlib import suppress
from io import BytesIO

from PIL import Image, ImageChops
from .. import draw
from ..act.quartz import DryRunBackend
from ..act.executor import Executor, ExecResult
from ..brain.loop import STOPPED_BEFORE_SEND, Brain
from ..clock import ActionTiming
from ..commands import COORD_VERBS, ELEMENT_REF_VERBS, GUIDE_VERBS, MUTATING, Command, describe_command, parse_line
from ..elements import _clean_text
from ..platforms import resolve_platform
from ..act.keys import normalize_key
from ..safety.gate import (
    CHAT_LIKE,
    CLOSE_REASON,
    MODIFIER_KEYS,
    MULTILINE_REASON,
    TERMINAL_LIKE,
    SafetyGate,
    Verdict,
    _unside,
    lines_are_text,
    system_asks,
    user_said_quit,
)
from ..tasks.routines import Recording


def harmless_return(cmd, verdict) -> bool:
    """Return in a named box that is no chat or terminal: a casual "okay" may answer."""
    if cmd.verb != "press" or "return" not in cmd.args["keys"] or not verdict.reason.startswith("the focused element is"):
        return False
    box = verdict.reason.removesuffix(", where Return may send")
    return '"' in box and not (CHAT_LIKE.search(box) or TERMINAL_LIKE.search(box))


def plain_question(cmd, what: str, reason: str) -> str:
    """What the card asks, in words for people: `Press Enter in “Search”?`"""
    name = re.search(r'"((?:[^"\\]|\\.)+)"', what[len(cmd.raw) :])
    name = name[1].replace("\\", "") if name else ""
    name = name if len(name) <= 42 else name[:40].rstrip() + "…"
    if cmd.verb == "press":
        keys = "+".join({"return": "Enter"}.get(k, k.capitalize()) for k in cmd.args["keys"])
        if reason == "the focused element is unknown":
            return f"Press {keys}? I can't see what it will do"
        if reason.startswith("the focused element"):
            return f"Press {keys} in “{name}”?" if name else f"Press {keys} in this box?"
        if reason.startswith(CLOSE_REASON):
            return f"Press {keys}? It {CLOSE_REASON} this window"
        return f"Press {keys} on “{name}”?" if name else f"Press {keys}?"
    if cmd.verb == "open":
        if why := system_asks(cmd.args.get("text", "")):
            return f"Okay? This {why}"
    elif name and cmd.verb in ("click", "el_press"):
        return f"Click “{name}”?"
    return f"{what[:1].upper()}{what[1:]}?"


def target(cmd, frame):
    if cmd.verb in ELEMENT_REF_VERBS:
        el = cmd.args["element"]
        return dict(x=el["x"] + el["w"] // 2, y=el["y"] + el["h"] // 2, display=frame.meta.get("display", 0))
    if cmd.verb not in COORD_VERBS:
        return None
    a = cmd.args
    return dict(
        x=a.get("x", a.get("x1")),
        y=a.get("y", a.get("y1")),
        display=frame.meta.get("display", 0),
    )


CLIPBOARD_NOTICE = "I copied a picture to your clipboard. It replaced what you had copied before."

# Windows Drive types one character per SendInput call with a 15 ms pause
# (keys.rs TYPE_GAP_MS, public #939, #1129): 1,000 characters take about 15 s,
# inside the 30 s the brain waits for a command. A longer line is refused here
# before it gets a command id, and the model is told to split it.
WINDOWS_DRIVE_TYPE_CHARS = 1_000


def type_too_long(cmd: Command, mode: str, platform: str | None) -> str | None:
    """The refusal for a Windows Drive `type` line over
    WINDOWS_DRIVE_TYPE_CHARS characters, else None."""
    if cmd.verb != "type" or mode != "drive" or resolve_platform(platform) != "windows":
        return None
    n = len(cmd.args.get("text", ""))
    if n <= WINDOWS_DRIVE_TYPE_CHARS:
        return None
    return (
        f"type of {n} characters refused: Windows Drive types at most {WINDOWS_DRIVE_TYPE_CHARS} "
        f"characters in one type line. Nothing was typed. Split the text into type lines of at most "
        f"{WINDOWS_DRIVE_TYPE_CHARS} characters each."
    )


def crop_png(frame, a):
    """`copy X Y W H`: that region of `frame` as a base64 PNG with its size,
    clipped to the frame, or None when nothing of it is inside."""
    try:
        img = Image.open(BytesIO(frame.jpeg))
        box = (max(0, a["x"]), max(0, a["y"]), min(img.width, a["x"] + a["w"]), min(img.height, a["y"] + a["h"]))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return None
        crop = img.crop(box).convert("RGB")
        buf = BytesIO()
        crop.save(buf, "PNG")
    except Exception:
        return None
    return dict(png=base64.b64encode(buf.getvalue()).decode("ascii"), width=crop.width, height=crop.height)


# Coordinate lines that post no input and read the turn's own frame (the
# brain crops inspect's zoom from it before the client runs the line): a
# screen that changed since cannot make them act on the wrong thing.
READS_ITS_FRAME = frozenset({"inspect"})


def stale(cmd, frame, latest, now):
    if cmd.verb in ELEMENT_REF_VERBS:
        return False  # the client re-reads the element itself before acting
    if cmd.verb in READS_ITS_FRAME:
        return False  # posts no input; its zoom comes from the turn's own frame (public #938)
    point = target(cmd, frame)
    if not point or latest is frame or now - frame.t <= 1.5:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    return changed_at(cmd, frame, latest, point)


def changed_at(cmd, frame, latest, point) -> bool:
    """Something else is at the target now. A see-through window over a moving
    background and picture compression change every pixel a little, which is
    no reason to refuse a click: only clearly different pixels count."""
    if frame.jpeg == latest.jpeg:
        return False
    x, y = point["x"], point["y"]
    u, v = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (min(x, u) - 16, min(y, v) - 16, max(x, u) + 17, max(y, v) + 17)

    def pixels(f):
        with Image.open(BytesIO(f.jpeg)) as im:
            return im.convert("L").crop(box)

    diff = ImageChops.difference(pixels(frame), pixels(latest)).histogram()
    return sum(diff[STALE_LEVEL:]) > STALE_SHARE * sum(diff)


STALE_LEVEL = 40  # of 255: how much a pixel's brightness must change to count
STALE_SHARE = 0.04  # of the pixels around the target


def checked_seq(cmd, frame, latest) -> int:
    """The newest frame that shows the same thing at the target: the client
    then only looks at what changed after it. Its own check knows one box
    around all changes, so a clock and a spinner made every click late."""
    point = target(cmd, frame)
    same = point and latest is not None and latest is not frame and latest.seq > frame.seq and (
        (frame.width, frame.height, frame.meta.get("display"), frame.meta.get("region"))
        == (latest.width, latest.height, latest.meta.get("display"), latest.meta.get("region"))
    )
    return latest.seq if same and not changed_at(cmd, frame, latest, point) else frame.seq


def _reported_name(name: str) -> str:
    """A client's held-key name as the gate names it: mouse_left -> mouse,
    ctrl -> control, alt -> option, win -> cmd, rightctrl -> control. A name
    normalize_key does not know stays as sent, lowercased."""
    k = name.strip().lower()
    if k.startswith("mouse"):
        return "mouse"
    return _unside(normalize_key(k) or k)


class WireGate(SafetyGate):
    def __init__(self, session, decider):
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            # risk_check = "off" only applies to dry runs. In background and
            # drive mode, sends, deletes, purchases, payments and credentials
            # are always risk-checked, whatever the config file says; they ask
            # first unless the user turned confirmations off in the app.
            mode=cfg.risk_check if not live else "mutating",
            confirmations=getattr(session, "confirmations", True),
            platform=getattr(session, "platform", None),
            fast_path=cfg.risk_fast_path,
        )

        self.held = session.held
        self.line = session.typed_line

    def reported_held(self) -> set[str]:
        """Keys the client says are down (client.state `held`), named as the
        gate names them (mouse_left is the mouse). The Windows and Linux
        clients send ctrl, alt and win, the gate's rules say control, option
        and cmd, so each name goes through normalize_key and loses its side
        (rightctrl is control). A report the gate cannot read counts as every
        modifier held."""
        names = self.s.state.get("held") or []
        if not isinstance(names, list) or not all(isinstance(k, str) for k in names):
            return set(MODIFIER_KEYS)
        return {_reported_name(k) for k in names}

    # The gate's own held set holds only keys it approved; the client
    # reports what is really down. After a desync (a reconnect with cmd
    # still down, the set cleared on Paused or Listening) either can miss a
    # key, so a key either one holds counts: `press delete` under a reported
    # cmd asks like `press cmd+delete`.
    def held_keys(self, held=()):
        return super().held_keys(set(held) | self.reported_held())

    def mouse_held(self, held=()):
        return super().mouse_held(set(held) | self.reported_held())

    async def ask(self, cmd, verdict):
        s = self.s
        key = uuid.uuid4().hex
        await s.label("Waiting for you")
        # A floor on the target names what the line lands on: `press space
        # (button "Delete selected")`, `press #2 (button "OK" in dialog ...)`.
        target = (
            verdict.reason.removeprefix("target is ")
            if verdict.reason.startswith("target is ")
            else (verdict.reason if verdict.reason.startswith("the focused element") else "")
        )
        what = f"{cmd.raw} ({target})" if target else describe_command(cmd)
        # Why it asks, for brain.log: roles and rule, never names or typed text.
        why = verdict.reason.split('"')[0].strip()
        focus = s.state.get("ax_focus")
        print(
            f"asking about {cmd.verb}: {why[:80]} (focus role {focus.get('role') if isinstance(focus, dict) else None}, "
            f"read after {focus.get('after_cmd') if isinstance(focus, dict) else None}, last command {s.serial}, "
            f"last focus move {getattr(s, 'focus_moved_serial', 0)})",
            file=sys.stderr,
            flush=True,
        )
        s.asking_about = (f"{what} {verdict.reason}", harmless_return(cmd, verdict))
        s.asking = (key, time.monotonic())
        await s.on_ask(what)
        approved = await s.request(
            key,
            "confirm.request",
            60,
            confirm_id=key,
            cmd_id=s.cmd_id,
            summary=what + (" (held: " + ", ".join(sorted(self.held)) + ")" if self.held else ""),
            countdown_s=60,
            question=plain_question(cmd, what, verdict.reason),
            hint=s.ask_hint(),
        )
        s.asking = None
        await s.label("Working")
        return approved is True

    async def finalize(self, cmd, v):
        v = self.ordered_verdict(cmd, v)
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if v.action == "deny" else v.action,
            risk=v.risk,
            reason=v.reason,
        )
        return await super().finalize(cmd, v)


class DryRunOnly(ValueError):
    """A scripted (fake:) planner asked to act outside dry-run."""

    MESSAGE = (
        "The Demo model is scripted and runs in dry-run only. "
        "Switch to Dry-run, or pick a real model for Background or Drive."
    )

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


# How the apps name each keyed vendor (Settings > Models).
VENDOR_NAMES = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "vercel": "Vercel AI Gateway",
    "typesafe": "Typesafe",
}


class MissingKey(ValueError):
    """The chosen model needs an API key that is not set (code `missing_key`).

    The message leads with "No key for <provider>." so it survives the Mac
    overlay's 40 characters."""

    def __init__(self, vendor: str, env: str, platform: str | None = None):
        """`platform`: the client's, from session.create (the Mac app sends none)."""
        self.vendor, self.env = vendor, env
        name = VENDOR_NAMES.get(vendor, vendor)
        if os.environ.get("FREEFALL_APP_KEYS") is not None:
            # Freefall.app started this brain (cli.APP_KEYS_ENV) and strips
            # inherited keys from it: a variable would never reach it.
            super().__init__(f"No key for {name}. Paste it in Settings > Models.")
        elif platform == "windows":
            # The Windows client has no settings screen. The brain keeps the
            # user's environment, and setx keeps the key for every later start.
            super().__init__(f"No key for {name}. Run setx {env} <your key> in a terminal, then start Buddy again.")
        elif platform == "linux":
            super().__init__(f"No key for {name}. Run export {env}=<your key>, then start Buddy from that terminal.")
        else:
            super().__init__(f"No key for {name}. Add it in Settings > Models, or export {env}=<your key>.")


SCRIPTED_VENDORS = {"fake"}


def scripted(spec: str | None) -> bool:
    """True for providers that replay a fixed script instead of looking at the screen."""
    return (spec or "").partition(":")[0].strip().lower() in SCRIPTED_VENDORS


class WireSink(Executor):
    def __init__(self, session, scripted=False):
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        # Set when a scripted planner drives this sink: its lines never leave dry-run.
        self.scripted = scripted
        self.clipboard_said = False
        # The brain's stop check (SessionBrain sets it): asked again after the
        # last await before a line is posted.
        self.stopping = lambda: False
        self.releasing = lambda: False

    async def execute(self, cmd, frame):
        s = self.s
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only")
        if s.mode == "guide" and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it.
            return ExecResult(cmd, error="guide_mode: Guide never acts")
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb == "task":
            await s.publish_tasks()
        if s.local:
            s.sent_cmd_id = s.cmd_id  # runs here, in the brain: not withdrawn
            res = await super().execute(cmd, frame)
            if cmd.verb == "scroll" and res.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            return res
        s.validate_mode(s.mode)
        if stale(cmd, frame, s.ring.newest(), s.clock.now()):
            return ExecResult(cmd, error="stale_target")
        if cmd.verb == "inspect":
            await s.emit("ink.draw", shape="rect", params=cmd.args, color="#4285ff", ttl_ms=1200)
        item = dict(
            cmd_id=s.cmd_id,
            line=cmd.raw,
            seq=frame.seq,
            frame_seq=checked_seq(cmd, frame, s.ring.newest()),
            mode=s.mode,
        )
        if point := target(cmd, frame):
            item["target"] = point
        if cmd.verb == "copy":
            # The picture is cut from the frame the model looked at, so it is
            # exactly what it asked for and nothing the client did not send.
            image = crop_png(frame, cmd.args)
            if image is None:
                return ExecResult(cmd, error="bad_command: nothing to copy in that region")
            item["image"] = image
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(cmd, error="no element table")
            # The client resolves #N in this table and re-reads the element.
            item["element"] = dict(table=cmd.args["table"], n=cmd.args["el"])
            if cmd.args.get("ax_only"):
                # The line took the gate's fast path: no click or keys at the
                # element's centre if AX focus fails (ax_focus_failed).
                item["ax_only"] = True
        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            # A stop or interrupt landed while the label went out: post nothing.
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        if cmd.verb != "release" and not self.releasing() and s.frame_hold(frame) is not None:
            # A hold can arrive during the gate, confirmation or label. Even
            # after recovery this line still belongs to its pre-hold frame.
            return ExecResult(cmd, error=s.held_message())
        s.sent_cmd_id = s.cmd_id
        # A big app takes a while to be checked and copied.
        patience = 240 if cmd.verb == "open" and str(cmd.args.get("text", "")).lower().startswith("system install") else 30
        reply = await s.request(s.cmd_id, "computer.commands", patience, cmds=[item])
        if not reply or reply.get("ok") is not True:
            return ExecResult(cmd, error=(reply or {}).get("error") or "no acknowledgement")
        if cmd.verb in MUTATING:
            acked = s.clock.now()
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(
                dict(
                    line=cmd.raw,
                    frame_t=frame.t,
                    decided_t=decided,
                    posted_t=client_to_session(reply.get("at"), s.ring.newest()),
                    acked_t=acked,
                )
            )
        if cmd.verb == "copy" and s.mode != "dry-run" and not self.clipboard_said:
            # The picture replaced whatever the user had copied: say so, once per task.
            self.clipboard_said = True
            await s.emit("say", text=CLIPBOARD_NOTICE)
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it (instant.py)
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
        at = reply.get("at")
        client_t = (
            float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        )
        result = ExecResult(cmd, posted_t=s.clock.now(), posted_client_t=client_t)
        observed = reply.get("observed")
        if cmd.verb == "open" and s.mode == "drive" and isinstance(observed, dict):
            display = observed.get("opened_app")
            if isinstance(display, str) and display.isprintable() and len(display) <= 256:
                result.opened_app = display
        return result


# Client refusals the planner can work around. Nothing was posted for any of
# them, so another turn is safe. A safety denial, a failed post or anything
# unknown still stops the task, and so does every refusal in Drive mode, where
# the real pointer and keyboard are in play.
RECOVERY_HINTS = {
    "no_target_app": 'no app is receiving input yet. Write open "App name" for the app you need, or click '
    "inside one of its windows first; system-wide shortcuts such as Spotlight do not work here.",
    "open_not_found": "no app or folder has that name on this computer. Use the exact app name, or do the job "
    "in an app that is already open.",
    "open_no_pictures": "there are no pictures in that folder. Name another folder, or tell the user with say.",
    "system_failed": "the Mac did not do it directly. Use its page instead: open \"system wifi settings\" (or bluetooth, "
    "appearance, wallpaper, ...).",
    "no_volume": "the sound output in use has no volume the Mac can set. Tell the user with say.",
    "no_brightness": "no screen here lets the Mac set its brightness. Tell the user with say.",
    "screen_locked": "the Mac is locked. Only the user can unlock it: tell them with say, then finish.",
    "clock_failed": 'the Clock app did not follow. Do it by hand: open "Clock" and look.',
    "clock_busy": "Clock is in use (a timer is running already, or an alarm form is open). Do it by hand there: a second timer is behind its + button.",
    "no_alarm": "Clock has no such alarm. Tell the user with say.",
    "which_alarm": "there are several such alarms. Look at them in Clock, or ask the user which one.",
    "unknown_app": "no app has that name. It was spoken and may be misheard: use the open app that sounds like it, else ask with say.",
    "not_running": "that app is not open, so there is nothing to close. Do not open it.",
    "still_open": "the app was told to quit and is still open: it may be asking the user about unsaved work. Do not open it "
    "again and do not discard anything: tell the user with say what is on the screen.",
    "no_window": "that app has no window open. Do not look for it: open the app if a window is needed.",
    "window_failed": "the window did not change. Look, and use its own buttons or the Window menu.",
    "no_timer": "no timer is running. Tell the user with say.",
    "some_open": "every app was told to quit, and some are still open: they may be asking the user about unsaved work. Do not "
    "discard anything: tell the user with say which.",
    "not_in_dock": "the Dock keeps no app of that name, so there is nothing to remove. An app that is open shows there until it is closed. Tell the user with say.",
    "dock_failed": "the Dock did not take the change. By hand: right-click the app's icon in the Dock, Options, Keep in Dock or Remove from Dock.",
    "no_disks": "no setup disk is open, so there is nothing to eject. Nothing is left to do.",
    "no_disk": "no open setup disk has that name. A USB or other drive: click the eject sign next to its name in a Finder window. If it is not there, tell the user with say.",
    "disk_in_use": "a setup disk is still in use, usually because the app was opened from the disk and not from Applications. Do not force it: tell the user with say.",
    "no_setup": "there is no setup file of that name in Downloads or on the desktop. Look for the app in the App Store or on its maker's "
    'own web site, nowhere else, and download it there; then write open "system install <name>". Never type a password: tell the user with say.',
    "setup_by_hand": "its setup file is open in Finder now and needs a person's look: a licence, more than one app, or an installer of its own. "
    "Look and go on by hand. Never agree to a licence and never type a password: tell the user with say to do that.",
    "setup_installer": "Apple's Installer is open with it now. Click Continue and Install there. Never agree to a licence and never type a password: "
    "tell the user with say to do that.",
    "setup_untrusted": "Apple's check does not accept this app, so it was not installed. Do not try another way: tell the user with say.",
    "setup_same": "it is installed already, in this version or a newer one. Nothing is left to do.",
    "setup_running": "it is open. The user has to close it before the newer version can be installed: tell them with say.",
    "setup_other": "another app of that name is installed, from another maker. Do not replace it: tell the user with say.",
    "setup_blocked": "macOS did not let Buddy replace the old version. The user can allow it in System Settings > Privacy & Security > App Management: tell them with say.",
    "setup_failed": "it could not be copied to Applications. Tell the user with say; the disk may be full.",
    "no_ring": "no timer or alarm of Clock rings now. The sound may come from a video, music or a call: look for it.",
    "no_stopwatch": "the stopwatch is not running. If a timer is running the user may mean that: use the timer lines. Else tell the user with say.",
    "typing_unverified": "some of the text may be in the field, perhaps in the wrong order. Look at it first; "
    "if it is wrong, press cmd+a and type the whole text again.",
    "no_slideshow": "no slideshow of Buddy is running.",
    "open_timeout": "it did not open in time. macOS may be asking the user in a box whether Buddy may use that "
    "folder: only the user may answer it, never click it. Reach the file from inside the app instead (press cmd+o), "
    "or tell the user with say to answer the box.",
    "off_target_app": "this session is limited to one app, so another app or a folder cannot be opened. Do the "
    "task inside the shared app, or tell the user with say what you need them to share.",
    "element_disabled": "that element is disabled right now. Look at the screenshot for what must happen first.",
    "off_target_element": "that element is not in the app you are working in. Use the elements listed this turn.",
    "background_focus": "focusing that element would bring its app to the front, which Background mode never "
    "does. Click it by its position, or type into it with type #N; if it really needs focus, say so with say "
    "and ask the user to switch to Drive mode.",
}
MAX_RECOVERIES = 2  # refusals in a row before the task stops
FOCUS_WAIT_S = 2.5  # the longest wait for a focus report before the user is asked
FOCUS_REPORT_LAG_S = 1.2  # a client.state this long after a focus move reflects it


def _cmd_serial(cmd_id) -> int:
    """c_000000000012 -> 12; 0 for anything else (no command run yet)."""
    if isinstance(cmd_id, str) and cmd_id.startswith("c_") and cmd_id[2:].isdigit() and len(cmd_id) <= 24:
        return int(cmd_id[2:])
    return 0


def recoverable(error, mode):
    """The planner hint for a client refusal it may recover from, else None."""
    if not isinstance(error, str) or mode not in ("background", "dry-run"):
        return None
    return RECOVERY_HINTS.get(error.split(":")[0].strip())


def client_to_session(at, frame):
    """A client-clock time on the session clock, offset by the newest frame
    (its client timestamp vs when it reached the brain; on loopback the
    upload time, a few ms, is the error). None without both."""
    client_ts = frame.meta.get("client_ts") if frame is not None else None
    if not isinstance(at, (int, float)) or not isinstance(client_ts, (int, float)):
        return None
    return at + (frame.t - client_ts)


class SessionBrain(Brain):
    recording: Recording | None = None
    asked_for = ""  # an instant request in the user's words (a planned one is `task`)
    _recoveries = 0
    stops_on_refused_line = False  # _dispatch below stops or recovers on each line

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if isinstance(self.executor, WireSink):
            self.executor.stopping = self._stopping
            self.executor.releasing = lambda: self._releasing

    def frontmost_app(self):
        """The client's last report (client.state); None in Private mode when
        another app is in front, or before the first report."""
        name = self.executor.s.state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def notes_app(self):
        """The target app when the session has one (input goes only there),
        else the app the client reports in front."""
        return self.executor.s.target_app or self.frontmost_app()

    def clicks_keep_app(self):
        """Keys go to the target's process whatever a click hits: Background
        mode with a target app, or Private capture (Drive posts keys to the
        target's pid there). In Drive with Screen capture, or without a
        target, keys follow the app in front or the app last pointed at, and a
        click on a covered part of a window moves them."""
        s = self.executor.s
        return bool(s.target_app) and (s.mode == "background" or bool(s.private_capture))

    async def front_bundle(self):
        """The bundle id the client reports for the app input goes to
        (client.state `frontmost_bundle`: in Private mode the target's, only
        while it is in front). Trusted only from a report whose focus was read
        after the last command this session sent finished (`after_cmd` is that
        command): an older one may name Notes while a scroll since sent keys
        to Slack (a move or scroll does not mark focus as moved). No report
        that fresh: None, and Return asks."""
        s = self.executor.s
        bundle = s.state.get("frontmost_bundle")
        if not isinstance(bundle, str) or len(bundle) > 255 or self.client_focus() is None:
            return None
        focus = s.state.get("ax_focus")
        if not isinstance(focus, dict) or _cmd_serial(focus.get("after_cmd")) != s.serial:
            return None
        return bundle

    def front_before_line(self):
        """The bundle id of the app in front, from a report read after the last
        line that was sent: this one has its number already but is still here,
        so `front_bundle` knows nothing yet. None: no such report."""
        s = self.executor.s
        bundle, focus = s.state.get("frontmost_bundle"), s.state.get("ax_focus")
        if not isinstance(bundle, str) or len(bundle) > 255 or not isinstance(focus, dict) or self.client_focus() is None:
            return None
        return bundle if _cmd_serial(focus.get("after_cmd")) >= _cmd_serial(s.sent_cmd_id) else None

    def _note_focus_moved(self):
        # Kept on the session, not this brain: each task (and each Insert)
        # gets a new brain, and the client's report may predate any of them.
        super()._note_focus_moved()
        s = self.executor.s
        s.focus_moved_t = self._focus_moved_t
        s.focus_moved_serial = s.serial

    def client_focus(self):
        """The focused element of the target app (the frontmost app without
        one) from the client's last client.state `ax_focus`: {role, title,
        context?}, where context is the title and text of the dialog around
        it. Untrusted app text, read only by the safety gate.

        None when the report may predate the last line that moved focus.
        `after_cmd` names the last command the client had run when it started
        reading focus; a focus-moving line with a later id makes the report
        stale however recently it arrived (a slow read reports old focus).
        A report without `after_cmd` counts only before any line moved focus.
        Also, a report counts only once it arrived FOCUS_REPORT_LAG_S after
        that line ran."""
        s = self.executor.s
        if getattr(s, "state_t", 0.0) < getattr(s, "focus_moved_t", 0.0) + FOCUS_REPORT_LAG_S:
            return None
        f = s.state.get("ax_focus")
        if not isinstance(f, dict):
            return None
        after = _cmd_serial(f.get("after_cmd"))
        if after < getattr(s, "focus_moved_serial", 0) or after > s.serial:
            # Older than the last focus move, or naming a command this
            # session never sent (c_999999999999): not a report to trust.
            return None
        role, title, context = (_clean_text(f.get(k)) for k in ("role", "title", "context"))
        if not role:
            return None
        el = {"role": role[:64]}
        if title:
            el["title"] = title
        if context:
            el["dialog"] = context
        return el

    def request(self) -> str:
        """The user's own words. `raw` names every direct line "Direct commands"."""
        return self.asked_for or getattr(self, "task", "")

    async def _finalize(self, cmd, assessed):
        """Before asking the user only because the focused element is unknown,
        wait for the client's next focus report (it comes about a second after
        a line that moved focus) and check the line again with what it names.
        A field that is safe runs; a button, a chat box or no report asks."""
        if assessed.action == "confirm" and assessed.reason == "the focused element is unknown" and not self.executor.s.local:
            focus, until = self.client_focus(), time.monotonic() + FOCUS_WAIT_S
            while focus is None and time.monotonic() < until and not self._stopping():
                await asyncio.sleep(0.05)
                focus = self.client_focus()
            if focus is not None and not self._stopping():
                context = f"Task: {self.task}\nRecent: {'; '.join(self.confirmed[-4:])}"
                assessed = await self.gate.assess(
                    cmd,
                    self.executor.s.ring.newest(),
                    context,
                    targets=[focus],
                    allow_fast=False,
                    app=await self.front_bundle() or self._opened_app,
                )
        if assessed.action == "confirm" and cmd.verb == "open" and user_said_quit(cmd.args.get("text", ""), self.request()):
            self.gate.quit_ok = cmd
            assessed = Verdict("allow", "the user asked for it", assessed.risk, assessed.decision_ms, assessed.backend)
        if assessed.action == "confirm" and assessed.reason == MULTILINE_REASON and not self.executor.s.local:
            # Lines of text in a document, and pasted code, press no button and send nothing.
            until = time.monotonic() + FOCUS_WAIT_S
            while self.front_before_line() is None and time.monotonic() < until and not self._stopping():
                await asyncio.sleep(0.05)
            if lines_are_text(cmd, self.front_before_line()) and not self.gate.held_keys():
                self.gate.lines_ok = cmd
                assessed = Verdict("allow", "lines of text in an editor", assessed.risk, assessed.decision_ms, assessed.backend)
        return await super()._finalize(cmd, assessed)

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        if cmd.verb == "point" or self.refuses(cmd):
            # Not sent to the client: the pointer lane returns lines, and each
            # one comes back through this method (cmd id, gate, client ack).
            # Guide mode refuses acting lines before they get a command id.
            return await Brain._dispatch(self, cmd, timing, frame, assessment, plan)
        s = self.executor.s
        if (self.interrupted.is_set() or self.killswitch.stopped) and not self._releasing:
            self._not_run(cmd)
            if assessment:
                assessment.cancel()
            return
        if self.refuses_draw(cmd, timing, assessment):
            return  # over a limit or not drawable on this client: no command id, the run goes on
        if self.skips_past_stroke_limit(cmd, timing, assessment):
            return  # past this turn's mouse-drawing limit: no command id, the run goes on next turn
        if self.refuses_long_type(cmd, timing, assessment):
            return  # too long for Windows Drive: no command id, the model splits it next turn
        if not s.local:
            self.executor.held.keys = list(s.state.get("held", []))
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        # Where the line will act, so the overlay can fly there while the gate
        # decides (feedback only: nothing is posted before the gate allows it,
        # and a denied or stopped line never reaches the client).
        preview = target(cmd, frame) if cmd.verb in MUTATING and cmd.verb != "copy" and s.mode != "guide" else None
        cmd_id = s.cmd_id
        if preview:
            await s.emit("computer.safety.started", cmd_id=cmd_id, target=preview, frame_seq=frame.seq)
        else:
            await s.emit("computer.safety.started", cmd_id=cmd_id)
        try:
            await super()._dispatch(cmd, timing, frame, assessment, plan)
        finally:
            if preview and s.sent_cmd_id != cmd_id:
                # It showed where it would act but never went out (blocked,
                # declined, stale target, repeat guard, stopped): the client
                # takes the overlay back instead of leaving it on that target.
                with suppress(Exception):
                    await s.emit("computer.safety.finished", cmd_id=cmd_id, withdrawn=True)
        timing.extra["cmd_id"] = s.cmd_id
        await self.report(timing)
        if timing.extra.get("repeat_skipped") or timing.extra.get("skipped"):
            # The repeat guard skipped it, or a stop landed while it was gated
            # and it was never sent: the stop or interrupt already in force
            # decides what happens next.
            return
        error = timing.extra.get("error")
        if cmd.verb in MUTATING or cmd.verb == "wait":
            on = self._under(cmd)
            went = f"failed: {error}" if error else "refused" if timing.extra.get("verdict") == "deny" else "ok"
            self.did.append(f"{cmd.raw[:90]}{f' [on {on[:60]}]' if on else ''} -> {went[:60]}")
        if error and (cmd.verb in draw.ALL_DRAW_VERBS or cmd.verb in READS_ITS_FRAME):
            # A drawing the client could not show (over a password field, too
            # many on screen, drawing paused), or an inspect the client failed:
            # the model gets the feedback line, nothing was acted on, the run
            # goes on. Interrupting here dropped the turn's `done` (public #938).
            return
        if error or timing.extra.get("verdict") == "deny":
            self._done_summary = None
            # A previous click may have succeeded. Its screen cannot verify the refused step.
            self._refused_turn = True
            self.interrupt("command rejected")
            # Why, for brain.log: the verb only, never what was typed.
            why = error or f"{timing.extra.get('verdict')}, {timing.extra.get('reason') or 'no reason given'}"
            print(f"refused {cmd.verb}: {why}"[:300], file=sys.stderr, flush=True)
            if error == "stale_target":
                if not await s.ring.wait_for(lambda f: f.seq > frame.seq, 5):
                    self.killswitch.trigger("no fresh frame")
            elif (hint := recoverable(error, s.mode)) and self._recoveries < MAX_RECOVERIES:
                # The client refused the line and posted nothing: tell the
                # planner why and let it try another way on the next turn.
                self._recoveries += 1
                self.feedback.append(f"{cmd.raw} did not run ({error.split(':')[0]}): {hint}")
            else:
                self.killswitch.trigger("command failed or denied")
        elif cmd.verb == "note":
            await s.publish_tasks()
        elif cmd.verb in MUTATING:
            self._recoveries = 0
            if self.recording is not None and timing.extra.get("verdict") in ("allow", "confirm"):
                hit = None
                if cmd.verb in COORD_VERBS:
                    x, y = ("x1", "y1") if cmd.verb == "drag" else ("x", "y")
                    hit = self._hit(cmd.args[x], cmd.args[y])
                self.recording.acknowledge(cmd, hit)

    def refuses_long_type(self, cmd, timing, assessment) -> bool:
        """A Windows Drive `type` line over WINDOWS_DRIVE_TYPE_CHARS is refused
        before it gets a command id or reaches the gate. The rest of the turn
        is skipped (a Return after it must not submit half a text) and the
        model is told to split the line; refused too often in a row, the task
        stops, as for a client refusal."""
        s = self.executor.s
        why = type_too_long(cmd, s.mode, s.platform)
        if why is None:
            return False
        self._not_run(cmd)
        if assessment is not None:
            assessment.cancel()
        timing.dispatched_t = self.clock.now()
        timing.extra["verdict"] = "deny"
        timing.extra["type_too_long"] = True
        self.confirmed.append(f"type ({len(cmd.args['text'])} characters) (refused: too long for Windows Drive)")
        self.print(f"  REFUSED type of {len(cmd.args['text'])} characters: over {WINDOWS_DRIVE_TYPE_CHARS}")
        self._log("type_too_long", chars=len(cmd.args["text"]))
        self._finish_timing(timing)
        self._done_summary = None
        self._refused_turn = True
        self.interrupt("command rejected")
        if self._recoveries < MAX_RECOVERIES:
            self._recoveries += 1
            self.feedback.append(why)
        else:
            self.killswitch.trigger("command failed or denied")
        return True

    async def report(self, timing):
        cmd_id = timing.extra.get("cmd_id")
        if cmd_id is None:
            # Refused in the brain before it got a command id (a system
            # shortcut in Background mode, guide mode, a drawing past its
            # limit): the client never ran it, so there is nothing to time.
            # Outside dry-run such a line still gets an app-response watcher,
            # and report_updates used to crash the task here (public #1226).
            return
        c = timing.clocks()
        await self.executor.s.emit(
            "clock.report",
            cmd_id=cmd_id,
            obs=c["observation"],
            net=c["transport"],
            inf=c["inference"],
            line=c["line"],
            disp=c["dispatch"],
            app=c["app_response"],
            fb=c["feedback"],
        )

    async def report_updates(self):
        """Re-send clocks that gained app response or feedback since."""
        for t in self.timings:
            if t.app_response_t is not None and t.extra.get("reported") != (
                t.app_response_t,
                t.feedback_t,
            ):
                await self.report(t)
                t.extra["reported"] = (t.app_response_t, t.feedback_t)

    async def _turn(self, turn):
        result = await super()._turn(turn)
        await self.report_updates()
        return result

    async def run(self, task):
        result = await super().run(task)
        await self.report_updates()
        return result

    async def raw(self, lines):
        frame = self.ring.newest()
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        # The table read for this frame, as a planner turn waits for it
        # (BrainLoop._turn): the client sends it just after the frame.
        table = await self.elements.wait_for(frame.seq, frame.width, frame.height) if self.elements else None
        commands = [parse_line(line, width=frame.width, height=frame.height, elements=table) for line in lines]
        if any(not isinstance(c, Command) or "\n" in line or "\r" in line for c, line in zip(commands, lines)):
            raise ValueError("invalid command batch")
        self.task = "Direct commands"
        # Keys an earlier act holds down turn these lines into chords, as in a turn.
        self._planned_held = set(self.gate.held)
        with self.acting():
            try:
                for i, cmd in enumerate(commands, 1):
                    if self.elements:
                        # The gate names what a pixel click lands on from this
                        # table (`_plan`, then the name and dialog floors). A
                        # direct command has no task words for the offline
                        # decider to score, so without it a click on Send ran
                        # as an ordinary click (public #1573). Each line reads
                        # the table for the newest frame: an earlier line of
                        # the batch may have opened a dialog.
                        newest = self.ring.newest() or frame
                        self.table = await self.elements.wait_for(newest.seq, frame.width, frame.height)
                    t = self.clock.now()
                    await self._dispatch(cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame)
                    last = self.timings[-1].extra
                    if self.interrupted.is_set() or last["verdict"] == "deny" and not last.get("soft"):
                        break
            finally:
                # MCP act, Live act and Insert end here, and the caller then goes
                # back to Listening: never leave the mouse button down.
                await self._let_go_bounded("direct commands ended")
        return self.confirmed

    async def _release_after_stalled_move(self):
        """The move back stalled: send `release mouse` without waiting for
        its acknowledgement. The client runs lines in order, so the button
        goes up after the move, where it went down."""
        s = self.executor.s
        frame = self.ring.newest()
        if s.local or frame is None:
            return
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        item = dict(cmd_id=s.cmd_id, line="release mouse", seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        await s.emit("computer.commands", cmds=[item])
