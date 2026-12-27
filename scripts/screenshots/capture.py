"""Take every README screenshot, start to finish.

Meant for the container capture.ps1 starts: it builds the demo library (see
demo_library.py), runs the app on it and drives the built UI with Playwright.

    python scripts/screenshots/capture.py [name ...]     # e.g. run home-mobile

With names, only those shots are taken. Set SHOT_DEMO to a folder that already
holds a demo library to skip building one.
"""
import io
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
DEMO = Path(os.environ.get("SHOT_DEMO", "/demo"))
OUT = Path(os.environ.get("SHOT_OUT", REPO / "docs" / "screenshots"))
BASE = "http://localhost:5088"
PASSWORD = "screenshot123"  # throwaway: this instance lives as long as the script
PLAYER = ("sam", "runmode123")  # the named player demo_library.py creates

DESKTOP = {"viewport": {"width": 1400, "height": 860}, "device_scale_factor": 1.5}
MOBILE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True}


def start_app() -> subprocess.Popen:
    env = {**os.environ, "MODE": "watch", "MUSIC_DIR": str(DEMO / "music"), "DB_PATH": str(DEMO / "data/bpm.db"),
           "SETTINGS_PATH": str(DEMO / "data/settings.json"), "REPORT_PATH": str(DEMO / "data/report.csv"),
           "ENABLE_UI": "true", "UI_PORT": "5088", "UI_PASSWORD": PASSWORD, "INSTALL_PING": "false",
           "WRITE_TAGS": "false", "SUBSONIC_ENABLED": "true", "SERVER_MODE": "standalone", "PLAYER_LISTEN_MODE": "on",
           "LYRICS_FILL_SCHEDULE": "weekly", "FINGERPRINT_ENABLED": "false", "LOG_LEVEL": "WARNING"}
    proc = subprocess.Popen([sys.executable, "-m", "bpm_tagger"], cwd=REPO, env=env)
    for _ in range(90):
        try:
            urllib.request.urlopen(BASE + "/healthz", timeout=2)
            return proc
        except OSError:
            time.sleep(1)
    proc.kill()
    sys.exit("the app did not start")


class Shots:
    def __init__(self, browser, only):
        self.browser, self.only, self.contexts = browser, only, {}

    def page(self, kind: str, who: str):
        """One signed-in page per device and account."""
        if (kind, who) not in self.contexts:
            ctx = self.browser.new_context(**(MOBILE if kind == "mobile" else DESKTOP), color_scheme="dark", locale="en-GB",
                                           bypass_csp=True)
            page = ctx.new_page()
            page.goto(BASE + "/")
            page.wait_for_selector("input[type=password]")
            if who == "player":
                page.locator("input:not([type=password])").first.fill(PLAYER[0])
            page.fill("input[type=password]", PLAYER[1] if who == "player" else PASSWORD)
            page.click("button[type=submit]")
            page.wait_for_selector("input[type=password]", state="detached")
            self.contexts[kind, who] = page
        return self.contexts[kind, who]

    def take(self, name: str, path: str, kind="desktop", who="admin", act=None, wait=1.5):
        label = name.split("-", 1)[1]
        if self.only and label not in self.only:
            return
        page = self.page(kind, who)
        page.goto(BASE + path)
        page.wait_for_load_state("networkidle")
        if act:
            act(page)
        page.mouse.move(5, 5)
        time.sleep(wait)
        OUT.mkdir(parents=True, exist_ok=True)
        target = OUT / f"{name}.webp"  # a fraction of the PNG, and GitHub and Docker Hub both show it
        Image.open(io.BytesIO(page.screenshot())).convert("RGB").save(target, quality=90, method=6)
        print(f"{target.name}: {target.stat().st_size // 1024} KB", flush=True)


def start_run(preset: str, seconds: float = 45):
    """Pick a preset, start the run and jump into the first song."""
    def act(page):
        page.get_by_role("button", name=preset).first.click()
        page.get_by_role("button", name="Start run").or_(page.get_by_role("button", name="Rebuild")).first.click()
        seek(page, seconds)
    return act


def seek(page, seconds):
    page.wait_for_function("[...document.querySelectorAll('audio')].some(a => a.duration > 0 && !a.paused)", timeout=20000)
    page.evaluate("s => document.querySelectorAll('audio').forEach(a => { if (!a.paused) a.currentTime = s })", seconds)
    time.sleep(6)
    # The jump can leave it buffering: wait until it plays again.
    page.wait_for_function("[...document.querySelectorAll('audio')].some(a => !a.paused && !a.seeking && a.readyState >= 3)", timeout=60000)
    page.get_by_text("Buffering").wait_for(state="hidden", timeout=60000)


def listen(page):
    # A queue left over from the shots before puts the source picker under the
    # Queue tab. has_text picks its Shuffle, not the transport's icon-only one.
    queue = page.get_by_role("button", name="Queue (")
    if queue.count():
        queue.first.click()
    page.locator("button", has_text="Shuffle").first.click()
    seek(page, 70)
    if queue.count():
        page.get_by_role("button", name="Playing", exact=True).click()


def scroll_to(text: str):
    def act(page):
        page.get_by_text(text, exact=True).first.evaluate("e => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 60)")
    return act


def main():
    if not (DEMO / "data/bpm.db").exists():
        sys.path.insert(0, str(Path(__file__).parent))
        from demo_library import build
        build(DEMO)
    track = "/track?path=" + urllib.request.quote(str(DEMO / "music/Kite Season/The Long Way Home/01 - The Long Way Home.flac"))
    app = start_app()
    try:
        with sync_playwright() as p:
            s = Shots(p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]), set(sys.argv[1:]))
            s.take("01-run", "/run", act=start_run("Steady"))
            s.take("02-home", "/home")
            s.take("03-library", "/tracks")
            s.take("04-albums", "/albums?bpm=165&bpm_tol=9")
            s.take("05-track", track)
            s.take("06-review", "/review")
            s.take("07-playlists", "/playlists")
            s.take("08-stats", "/stats", act=scroll_to("Run mode"))
            s.take("09-settings", "/settings#sec-run")
            s.take("10-home-mobile", "/home", kind="mobile")
            s.take("11-run-mobile", "/run", kind="mobile", who="player", act=start_run("Steady"))
            s.take("12-listen-mobile", "/listen", kind="mobile", act=listen)
    finally:
        app.terminate()


if __name__ == "__main__":
    main()
