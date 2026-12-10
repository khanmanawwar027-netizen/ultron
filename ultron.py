#!/usr/bin/env python3
"""
ULTRON - Termux phone assistant (Jarvis style)

Kaam kaise karta hai:
  * Phone control  -> ADB (wireless debugging) se: app kholna, scroll, tap, call, keys
  * Phone features -> Termux:API se: battery, torch, voice (speech-to-text / text-to-speech)
  * Dimag          -> Claude API (tool use). Simple commands bina API ke chalte hain.

Commands:
  python ultron.py                 text mode
  python ultron.py voice           voice mode
  python ultron.py run "<command>" ek command chalao aur band
  python ultron.py setkey          API key save karo
  python ultron.py pair IP:PORT CODE
  python ultron.py connect IP:PORT
"""
import getpass
import json
import os
import random
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HOME = Path.home()
BASE = Path(__file__).resolve().parent
KEY_FILE = HOME / ".ultron_key"
MODEL = os.environ.get("ULTRON_MODEL", "claude-sonnet-5-5")
VOICE = False

APPS = {
    "instagram": "com.instagram.android",
    "insta": "com.instagram.android",
    "youtube": "com.google.android.youtube",
    "whatsapp": "com.whatsapp",
    "chrome": "com.android.chrome",
    "facebook": "com.facebook.katana",
    "telegram": "org.telegram.messenger",
    "snapchat": "com.snapchat.android",
    "spotify": "com.spotify.music",
    "maps": "com.google.android.apps.maps",
    "gmail": "com.google.android.gm",
    "settings": "com.android.settings",
    "playstore": "com.android.vending",
    "phonepe": "com.phonepe.app",
    "gpay": "com.google.android.apps.nbu.paisa.user",
    "twitter": "com.twitter.android",
    "x": "com.twitter.android",
    "termux": "com.termux",
}

KEYS = {
    "home": 3,
    "back": 4,
    "recents": 187,
    "volume_up": 24,
    "volume_down": 25,
    "mute": 164,
    "lock": 26,
    "play_pause": 85,
    "next_track": 87,
    "previous_track": 88,
}


# ----------------------------------------------------------------- helpers
def sh(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "timeout"


def adb(remote_cmd, timeout=20):
    """Phone ke andar shell command chalao."""
    return sh(f"adb shell {shlex.quote(remote_cmd)}", timeout)


def adb_ok():
    out = sh("adb devices")
    return any(l.split()[-1:] == ["device"] for l in out.splitlines() if "\t" in l)


def say(text):
    print(f"Ultron: {text}")
    if VOICE and text:
        sh(f"termux-tts-speak {shlex.quote(text)}", timeout=90)


def need_adb():
    if adb_ok():
        return None
    return "ADB connected nahi hai. Pehle: python ultron.py connect IP:PORT"


# ----------------------------------------------------------------- phone actions
def screen_size():
    found = re.findall(r"(\d+)x(\d+)", adb("wm size"))
    return (int(found[-1][0]), int(found[-1][1])) if found else (1080, 2400)


def find_pkg(name):
    key = re.sub(r"[^a-z0-9.]", "", name.lower())
    if not key:
        return None
    if key in APPS:
        return APPS[key]
    if len(key) < 4:
        return None
    out = adb(f"pm list packages | grep -i {shlex.quote(key)}")
    pkgs = [l.replace("package:", "").strip() for l in out.splitlines() if l.startswith("package:")]
    return pkgs[0] if pkgs else None


def open_app(name):
    if (e := need_adb()):
        return e
    pkg = find_pkg(name)
    if not pkg:
        return f"{name} app nahi mila"
    adb(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1")
    time.sleep(3)
    return f"{name} khol diya"


REELS = {
    # pkg: (link, tab ka naam, fallback tap position screen ke fraction me (x, y) ya None)
    "com.instagram.android": ("https://www.instagram.com/reels/", "Reels", (0.32, 0.946)),
    "com.google.android.youtube": ("https://www.youtube.com/shorts", "Shorts", None),
}


def ui_nodes():
    """Screen ke saare elements (label + bounds) padho."""
    xml = adb("uiautomator dump /dev/tty", timeout=30)
    nodes = []
    for node in re.findall(r"<node [^>]*>", xml):
        label = re.search(r'content-desc="([^"]*)"', node)
        text = re.search(r' text="([^"]*)"', node)
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', node)
        name = (label.group(1) if label and label.group(1) else (text.group(1) if text else ""))
        if name and b:
            nodes.append((name, tuple(int(v) for v in b.groups())))
    return nodes


def ui_tap(label):
    """Screen par jis element ka naam `label` se shuru hota hai (sabse neeche wala) us par tap."""
    cands = [b for name, b in ui_nodes() if name.lower().startswith(label.lower())]
    if not cands:
        return False
    x1, y1, x2, y2 = max(cands, key=lambda c: c[1])
    adb(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
    return True


def open_reels(name):
    """Instagram Reels / YouTube Shorts seedha kholo (home feed nahi)."""
    if (e := need_adb()):
        return e
    pkg = find_pkg(name)
    if pkg not in REELS:
        return open_app(name)
    url, label, fallback = REELS[pkg]
    adb(f"am start -a android.intent.action.VIEW -d {shlex.quote(url)} -p {pkg}")
    time.sleep(5)
    if ui_tap(label):
        time.sleep(2)
        return f"{name} ka {label} tab khol diya"
    if fallback:
        w, h = screen_size()
        adb(f"input tap {int(w * fallback[0])} {int(h * fallback[1])}")
        time.sleep(2)
        return f"{name} ka {label} tab (position se) khol diya"
    return f"{name} khola, par {label} tab nahi mila (python ultron.py uidump chalao)"


def scroll(direction="next", count=1, delay_min=3.0, delay_max=6.0):
    """next = reel/feed aage (swipe up), previous = peeche (swipe down)."""
    if (e := need_adb()):
        return e
    w, h = screen_size()
    x = w // 2
    y1, y2 = int(h * 0.78), int(h * 0.25)
    if direction == "previous":
        y1, y2 = y2, y1
    count = max(1, min(int(count), 200))
    for _ in range(count):
        adb(f"input swipe {x} {y1} {x} {y2} 300")
        time.sleep(random.uniform(delay_min, delay_max))
    return f"{count} baar scroll kiya"


def press(key):
    if (e := need_adb()):
        return e
    code = KEYS.get(key)
    if code is None:
        return f"key '{key}' pata nahi. Options: {', '.join(KEYS)}"
    adb(f"input keyevent {code}")
    return f"{key} dabaya"


def tap(x, y):
    if (e := need_adb()):
        return e
    adb(f"input tap {int(x)} {int(y)}")
    return f"({x},{y}) par tap kiya"


def type_text(text):
    if (e := need_adb()):
        return e
    adb(f"input text {shlex.quote(text.replace(' ', '%s'))}")
    return "likh diya (sirf English letters/numbers chalte hain)"


def open_url(url):
    if (e := need_adb()):
        return e
    adb(f"am start -a android.intent.action.VIEW -d {shlex.quote(url)}")
    return "link khol diya"


def screenshot():
    if (e := need_adb()):
        return e
    path = f"/sdcard/Download/ultron_{datetime.now():%Y%m%d_%H%M%S}.png"
    adb(f"screencap -p {path}")
    return f"screenshot save hua: {path}"


def battery():
    try:
        d = json.loads(sh("termux-battery-status"))
        return f"Battery {d['percentage']} percent hai, status {d['status']}"
    except Exception:
        return "Battery nahi padh paya. Termux:API app installed hai?"


def torch(on=True):
    sh(f"termux-torch {'on' if on else 'off'}")
    return "torch chalu" if on else "torch band"


def load_contacts():
    for f in (BASE / "contacts.txt", HOME / "contacts.txt"):
        if f.exists():
            data = {}
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = re.split(r"\s*[:=,]\s*|\s+", line, maxsplit=1)
                if len(parts) == 2:
                    data[parts[0].lower()] = re.sub(r"[^\d+]", "", parts[1])
            return data
    return {}


def call(name):
    contacts = load_contacts()
    n = name.lower().strip()
    number = contacts.get(n) or next((v for k, v in contacts.items() if k in n or n in k), None)
    if not number:
        return f"{name} contacts.txt me nahi mila"
    if adb_ok():
        adb(f"am start -a android.intent.action.CALL -d {shlex.quote('tel:' + number)}")
    else:
        sh(f"termux-telephony-call {shlex.quote(number)}")
    return f"{name} ko call laga raha hu"


# ----------------------------------------------------------------- tools for Claude
TOOLS = [
    {"name": "open_app", "description": "Phone me app kholo (instagram, youtube, whatsapp, chrome, ...).",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "open_reels", "description": "Instagram Reels ya YouTube Shorts seedha kholo (reels dekhne/scroll karne se pehle ye use kar).",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "enum": ["instagram", "youtube"]}}, "required": ["name"]}},
    {"name": "scroll", "description": "Screen scroll karo. next = reel/feed aage, previous = peeche.",
     "input_schema": {"type": "object", "properties": {
         "direction": {"type": "string", "enum": ["next", "previous"]},
         "count": {"type": "integer"}}, "required": ["count"]}},
    {"name": "press", "description": "Phone ki key dabao.",
     "input_schema": {"type": "object", "properties": {"key": {"type": "string", "enum": list(KEYS)}}, "required": ["key"]}},
    {"name": "tap", "description": "Screen par x,y pixel par tap.",
     "input_schema": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}},
    {"name": "type_text", "description": "Keyboard se text likho (sirf English).",
     "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "open_url", "description": "Link kholo, e.g. YouTube search https://www.youtube.com/results?search_query=...",
     "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    {"name": "call_contact", "description": "contacts.txt me jo naam hai usko call karo.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "screenshot", "description": "Screenshot lo.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "battery", "description": "Battery status batao.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "torch", "description": "Torch on/off.",
     "input_schema": {"type": "object", "properties": {"on": {"type": "boolean"}}, "required": ["on"]}},
]


def run_tool(name, a):
    try:
        if name == "open_app":
            return open_app(a["name"])
        if name == "open_reels":
            return open_reels(a["name"])
        if name == "scroll":
            return scroll(a.get("direction", "next"), a.get("count", 1))
        if name == "press":
            return press(a["key"])
        if name == "tap":
            return tap(a["x"], a["y"])
        if name == "type_text":
            return type_text(a["text"])
        if name == "open_url":
            return open_url(a["url"])
        if name == "call_contact":
            return call(a["name"])
        if name == "screenshot":
            return screenshot()
        if name == "battery":
            return battery()
        if name == "torch":
            return torch(bool(a.get("on", True)))
    except Exception as e:  # tool ka error Claude ko bata do
        return f"error: {e}"
    return "unknown tool"


# ----------------------------------------------------------------- Claude brain
SYSTEM = (
    "Tu Ultron hai, Iron Man ke Jarvis jaisa phone assistant. User Hinglish me baat karta hai. "
    "Jawab chhote, saaf aur Hinglish me de (voice me bola jaayega, isliye markdown ya emoji mat use kar). "
    "Phone ka kaam ho to tools use kar, phir ek line me bata ki kya kiya. "
    "Aaj ki date: {date}. Available contacts: {contacts}."
)
HISTORY = []


def get_key():
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"].strip()
    if KEY_FILE.exists():
        return KEY_FILE.read_text().strip()
    return None


def api(body, key):
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:300]}
    except Exception as e:
        return {"error": str(e)}


def trim_history():
    while len(HISTORY) > 30:
        HISTORY.pop(0)
    while HISTORY and not (HISTORY[0]["role"] == "user" and isinstance(HISTORY[0]["content"], str)):
        HISTORY.pop(0)


def ask_ai(text):
    key = get_key()
    if not key:
        return "Chat ke liye API key chahiye. Chalao: python ultron.py setkey"
    HISTORY.append({"role": "user", "content": text})
    trim_history()
    system = SYSTEM.format(date=datetime.now().strftime("%d %B %Y, %H:%M"),
                           contacts=", ".join(load_contacts()) or "none")
    for _ in range(8):
        resp = api({"model": MODEL, "max_tokens": 600, "system": system,
                    "tools": TOOLS, "messages": HISTORY}, key)
        if "error" in resp or "content" not in resp:
            HISTORY.pop()
            return f"API error: {resp.get('error', resp)}"
        HISTORY.append({"role": "assistant", "content": resp["content"]})
        if resp.get("stop_reason") != "tool_use":
            return " ".join(b["text"] for b in resp["content"] if b["type"] == "text").strip() or "Ho gaya."
        results = []
        for b in resp["content"]:
            if b["type"] == "tool_use":
                out = run_tool(b["name"], b["input"])
                print(f"  [tool] {b['name']} {b['input']} -> {out}")
                results.append({"type": "tool_result", "tool_use_id": b["id"], "content": str(out)})
        HISTORY.append({"role": "user", "content": results})
    return "Kaam bahut lamba ho gaya, ruk gaya."


# ----------------------------------------------------------------- quick (offline) commands
def quick(text):
    t = text.lower().strip()
    num = re.search(r"\b(\d+)\b", t)
    n = int(num.group(1)) if num else None
    short = len(t.split()) <= 6

    contacts = load_contacts()
    if re.search(r"\b(call|phone|dial)\b", t):
        for name in contacts:
            if name in t:
                return call(name)

    m = re.search(r"(?:open|launch)\s+([a-z0-9]+)", t) or \
        re.search(r"([a-z0-9]+)\s+(?:kholo|khol do|khol de|khol|chalu karo|start karo)\b", t)
    if m and find_pkg(m.group(1)):
        wants_reels = "reel" in t or "short" in t
        out = open_reels(m.group(1)) if wants_reels else open_app(m.group(1))
        if "scroll" in t or wants_reels:
            out += ". " + scroll("next", n or 5)
        return out

    if "scroll" in t and short:
        return scroll("previous" if re.search(r"(peeche|previous|back|neeche)", t) else "next", n or 5)
    if "screenshot" in t or "screen shot" in t:
        return screenshot()
    if "battery" in t and short:
        return battery()
    if ("torch" in t or "flashlight" in t) and short:
        return torch(not re.search(r"\b(off|band|bujha)", t))
    if short:
        if re.search(r"\b(back|peeche)\b", t):
            return press("back")
        if re.search(r"\bhome\b", t):
            return press("home")
        if "volume" in t and re.search(r"(up|badha|zyada|tez)", t):
            return press("volume_up")
        if "volume" in t and re.search(r"(down|kam|dheema|ghata)", t):
            return press("volume_down")
        if re.search(r"\b(lock|screen off)\b", t):
            return press("lock")
    return None


def handle(text):
    return quick(text) or ask_ai(text)


# ----------------------------------------------------------------- modes
EXIT_WORDS = ("exit", "quit", "band karo", "bye", "stop ultron", "shutdown")


def text_mode():
    say("Ultron online. Bolo kya karna hai (exit likho band karne ke liye).")
    while True:
        try:
            t = input("\nTum: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not t:
            continue
        if any(w in t.lower() for w in EXIT_WORDS):
            break
        say(handle(t))
    say("Bye.")


def voice_mode():
    global VOICE
    VOICE = True
    say("Ultron online. Boliye.")
    while True:
        print("\n[sun raha hu...]")
        heard = sh("termux-speech-to-text", timeout=40).strip()
        if not heard or heard.lower().startswith(("error", "timeout")):
            continue
        print(f"Tum: {heard}")
        if any(w in heard.lower() for w in EXIT_WORDS):
            break
        say(handle(heard))
    say("Bye.")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "text"

    if cmd == "setkey":
        key = getpass.getpass("Anthropic API key paste karo (dikhegi nahi): ").strip()
        KEY_FILE.write_text(key)
        KEY_FILE.chmod(0o600)
        print("Key save ho gayi (~/.ultron_key). Ise GitHub par kabhi push mat karna.")
        return
    if cmd == "pair" and len(args) == 3:
        print(sh(f"adb pair {shlex.quote(args[1])} {shlex.quote(args[2])}"))
        return
    if cmd == "connect" and len(args) == 2:
        print(sh(f"adb connect {shlex.quote(args[1])}"))
        return
    if cmd == "uidump":
        for name, b in ui_nodes():
            print(name, b)
        return
    if cmd == "run" and len(args) >= 2:
        say(handle(" ".join(args[1:])))
        return

    if not adb_ok():
        print("Note: ADB connected nahi hai. Wireless debugging on karke: "
              "python ultron.py connect IP:PORT\n")
    if cmd == "voice":
        voice_mode()
    else:
        text_mode()


if __name__ == "__main__":
    main()
