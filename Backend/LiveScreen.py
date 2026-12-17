"""Local, opt-in screen commands. Only explicit user commands may activate controls."""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

from Backend.ActionResult import ActionResult
from Backend.Commands import Command
from Backend.Tasks import checkpoint


NUMBERS = dict(enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()))
NUMBERS.update({i: "twenty " + NUMBERS[i - 20] for i in range(21, 30)})
NUMBERS[30] = "thirty"
SPOKEN = {name: str(i) for i, name in NUMBERS.items()}


def screen_command(text):
    lower = text.casefold().rstrip(".?!")
    for verb, phrases in {
        "describe": {"describe screen", "describe my screen", "what's on my screen", "what is on my screen",
                     "what do you see", "what's on screen", "what is on screen"},
        "read": {"read screen", "read the screen", "read my screen", "read this window"},
        "labels": {"show labels", "show numbers", "show controls", "number controls", "label buttons"},
        "clear": {"clear labels", "hide numbers", "hide labels", "clear annotations", "clear highlights"},
        "next": {"next step", "guide me further"},
        "end": {"end session", "end live session", "stop live session"},
    }.items():
        if lower in phrases:
            return Command("screen", options={"operation": verb})
    match = re.fullmatch(r"click (?:label|number|control) (\d{1,2}|[a-z]+(?:[ -][a-z]+)?)", lower)
    if match:
        n = match[1]
        return Command("screen", SPOKEN.get(n.replace("-", " "), n), {"operation": "activate"})
    for verb, pattern in (
        ("color", r"(?:set |change )?(?:highlight|annotation|overlay) colou?r (?:to )?(mint|blue|gold|pink)"),
        ("highlight", r"(?:highlight|circle|point (?:to|at)|show me where(?: to click)?) (?:the )?(.+?)(?: button)?"),
        ("ask", r"(?:ask screen|screen question|on my screen)[,: ]+(.+)"),
        ("guide", r"(?:guide me (?:to|through)|show me how to|help me on screen with) (.+)"),
    ):
        match = re.fullmatch(pattern, text, re.I)
        if match:
            return Command("screen", match[1], {"operation": verb})
    return None


@dataclass(frozen=True)
class Control:
    name: str
    role: str
    bounds: tuple[int, int, int, int]
    identity: tuple = ()


def matches(controls, query):
    key = query.strip().casefold()
    exact = [c for c in controls if key == c.name.casefold()]
    return exact or [c for c in controls if key and key in c.name.casefold()]


class LiveScreen:
    """Session state never goes into history, preferences, or the audit log."""
    def __init__(self, reader=None):
        if reader is None:
            from Backend.WindowsScreen import WindowsScreen
            reader = WindowsScreen()
        self.reader = reader
        self.active = False
        self.clear()

    def clear(self):
        self.labels = ()
        self.hwnd = None
        self.expires = 0
        self.goal = ""

    def start(self):
        self.clear()
        self.active = True

    def end(self):
        self.active = False
        self.clear()

    def _mark(self, hwnd, controls, message):
        checkpoint()
        self.hwnd = hwnd
        self.labels = tuple(controls[:30])
        self.expires = time.monotonic() + 25
        marks = [{"bounds": list(c.bounds), "index": n} for n, c in enumerate(self.labels, 1)]
        return ActionResult.ok("screen", message, marks=marks, hwnd=hwnd, expires=self.expires)

    def run(self, operation, target, desktop, brain):
        if not self.active:
            return ActionResult.fail("screen", "Start a live session in the Jarvis desktop app first.")
        if operation == "end":
            self.end()
            return ActionResult.ok("screen", "Live session ended.", end_session=True)
        if operation == "clear":
            self.labels = ()
            return ActionResult.ok("screen", "Annotations cleared.", marks=[])
        if operation == "color":
            return ActionResult.ok("screen", "Highlight color changed.", color=target.casefold())
        if operation == "next":
            if not self.goal:
                return ActionResult.fail("screen", "First say “guide me to” followed by your goal.")
            target = self.goal
        desktop.remember_foreground()
        hwnd = desktop.last_external_window
        if not hwnd or not self.reader.available(hwnd):
            return ActionResult.fail("screen", "Select the app you want to work with, then try again.")
        if operation == "activate":
            number = int(target) if target.isdecimal() else 0
            if hwnd != self.hwnd or time.monotonic() >= self.expires or not 1 <= number <= len(self.labels):
                self.labels = ()
                return ActionResult.fail("screen", "That label is unavailable. Say “show labels” again.")
            selected = self.labels[number - 1]
            self.labels = ()
            if selected.role == "OCR":
                return ActionResult.fail("screen", "Text highlights are guides only. Use the mouse grid here.")
            checkpoint()
            desktop._focus(hwnd)
            self.reader.activate(hwnd, selected)
            return ActionResult.ok("screen", f"Activated {selected.name}.", marks=[])
        self.labels = ()
        if operation in {"read", "ask"}:
            lines = self.reader.read(hwnd)
            checkpoint()
            if not lines:
                return ActionResult.fail("screen", "Windows did not find readable text in that window.")
            if operation == "read":
                return ActionResult.ok("screen", "\n".join(c.name for c in lines)[:4000])
            context = "\n".join(c.name for c in lines)[:1200]
            prompt = "Visible text:\n" + context + "\n\nQuestion: " + target[:300]
            return ActionResult.ok("screen", brain.reply(prompt, [], screen=True))
        controls = self.reader.controls(hwnd)
        checkpoint()
        if operation == "highlight":
            found = matches(controls, target)
            if not found:
                found = matches(self.reader.read(hwnd), target)
            if not found:
                return ActionResult.fail("screen", "I couldn't locate that label. Try “show labels” or “show grid”.")
            hint = ("Text highlighted. Click it yourself or use the grid." if found[0].role == "OCR"
                    else "Highlighted. Say “click label one”." if len(found) == 1
                    else "Several matches. Say “click label” and a number.")
            return self._mark(hwnd, found, hint)
        if operation == "describe":
            names = list(dict.fromkeys(c.name for c in controls))
            if not names:
                return ActionResult.ok("screen", "No named controls found. Try “read screen” for text.")
            return ActionResult.ok("screen", f"I found {len(controls)} controls, including " +
                                   ", ".join(names[:10]) + ". Say “show labels” to see their positions.")
        if not controls:
            return ActionResult.fail("screen", "No named controls found. Try “show grid” or “read screen”.")
        if operation in {"guide", "next"}:
            checkpoint()
            self.goal = target
            choices = controls[:30]
            menu = "\n".join(c.name[:40] for c in choices)
            prompt = ("Control names:\n" + menu + "\n\nWhich control should I click next to " +
                      target[:280] + "? Return only the exact control name, or UNKNOWN.")
            # Never let an invented model index point the user at a different button.
            suggestion = brain.reply(prompt, [], screen=True).strip(" .\n'\"")
            picks = [c for c in choices if c.name.casefold() == suggestion.casefold()]
            if len(picks) == 1:
                n = choices.index(picks[0]) + 1
                message = f"Try label {n} ({picks[0].name}). Check it before clicking. Say “next step” to refresh."
            else:
                message = "I couldn't identify a unique next step. Check the labels or ask me to highlight a name."
            return self._mark(hwnd, choices, message)
        return self._mark(hwnd, controls, f"Showing {min(len(controls), 30)} controls. Say “click label” and a number.")
