#!/usr/bin/env python3
"""
YouTube Channel Blocker — Ulaa Browser
=======================================
Opens YouTube in Ulaa browser and automatically clicks "Don't recommend channel"
on every video thumbnail's More Options menu, then scrolls to reveal more videos.

Setup (one time):
    pip install -r requirements.txt

Run:
    python block_channels.py

On first run you will be prompted to log in to YouTube inside the browser window.
The session is saved in .ulaa_yt_session/ so you only need to do this once.
"""

import asyncio
import sys
import os
import glob

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
import channels_db

# ── Configuration ─────────────────────────────────────────────────────────────

YOUTUBE_URL = "https://www.youtube.com/"

# Login cookies and browser state are persisted here between runs.
SESSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ulaa_yt_session")

# Only block videos whose title contains one of these keywords (case-insensitive).
# Leave empty ([]) to block every channel on the page.
from keywords import BLOCKED_KEYWORDS

# Set True to print every card's title and what is/isn't found — useful for debugging.
DEBUG = True

# ─────────────────────────────────────────────────────────────────────────────


def find_ulaa() -> str:
    """Return the path to the Ulaa browser executable on macOS."""
    candidates = [
        "/Applications/Ulaa.app/Contents/MacOS/Ulaa",
        "/Applications/Ulaa.app/Contents/MacOS/Ulaa Browser",
        "/Applications/Ulaa Browser.app/Contents/MacOS/Ulaa Browser",
        "/Applications/Ulaa Browser.app/Contents/MacOS/Ulaa",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path

    # Broader wildcard search as a fallback
    for match in glob.glob("/Applications/Ulaa*.app/Contents/MacOS/*"):
        if os.path.isfile(match) and not match.endswith((".dylib", ".so")):
            return match

    return ""


async def safe_close_menu(page) -> None:
    """Press Escape to dismiss any open context menu."""
    try:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(250)
    except Exception:
        pass


async def get_text(element, *selectors) -> str:
    """Return the inner text or title attribute of the first matching selector."""
    for sel in selectors:
        el = await element.query_selector(sel)
        if el:
            # Prefer the title attribute (never truncated) then inner text
            for attr in ("title", "aria-label"):
                val = await el.get_attribute(attr)
                if val and val.strip():
                    return val.strip()
            text = (await el.inner_text()).strip()
            if text:
                return text
    return ""


def title_matches_keywords(title: str) -> bool:
    """Return True if the title contains any blocked keyword (case-insensitive)."""
    if not BLOCKED_KEYWORDS:
        return True  # no filter → block everything
    t = title.lower()
    return any(kw.lower() in t for kw in BLOCKED_KEYWORDS)


def channel_is_known(channel_name: str, known: set[str]) -> bool:
    """Return True if the channel name is in the saved block list."""
    return bool(channel_name) and channel_name.lower() in known


async def open_menu_and_click(page, item, label_text: str) -> bool:
    """
    Hover the card, open its ⋮ menu, find the item matching label_text,
    click it, and return True. Returns False if button or menu item not found.
    """
    await item.scroll_into_view_if_needed()
    await item.hover()
    await page.wait_for_timeout(500)

    btn = None
    for btn_label in ["More options", "More actions", "Action menu"]:
        btn = await item.query_selector(f"button[aria-label='{btn_label}']")
        if btn:
            break
    if btn is None:
        btn = await item.query_selector("yt-icon-button#button")
    if btn is None:
        if DEBUG:
            print("  [debug]   no ⋮ button found")
        return False

    await btn.click()
    await page.wait_for_timeout(900)

    option = None
    for sel in [
        f"ytd-menu-service-item-renderer:has-text(\"{label_text}\")",
        f"tp-yt-paper-item:has-text(\"{label_text}\")",
        f"yt-formatted-string:has-text(\"{label_text}\")",
        f"text=\"{label_text}\"",
    ]:
        option = await page.query_selector(sel)
        if option:
            if DEBUG:
                print(f"  [debug]   '{label_text}' found via: {sel}")
            break

    if DEBUG and not option:
        menu_els = await page.query_selector_all("ytd-menu-service-item-renderer, tp-yt-paper-item")
        texts = [(await el.inner_text()).strip() for el in menu_els]
        print(f"  [debug]   menu items: {texts}")

    if option:
        await option.click()
        await page.wait_for_timeout(600)
        return True

    await safe_close_menu(page)
    return False


async def block_visible_channels(page) -> int:
    """
    Iterate over every ytd-rich-item-renderer on the page.
    Block if:
      - video title contains a BLOCKED_KEYWORDS keyword, OR
      - channel name is already saved in channels.json

    For each matching card, clicks BOTH:
      1. "Not interested"         (hides this video)
      2. "Don't recommend channel" (permanently removes channel from feed)

    Newly blocked channels are saved to channels.json automatically.
    Returns the number of cards processed.
    """
    blocked = 0

    known_channels: set[str] = channels_db.known_names_lower()

    items = await page.query_selector_all("ytd-rich-item-renderer")
    if DEBUG:
        print(f"  [debug] found {len(items)} ytd-rich-item-renderer cards")

    for idx, item in enumerate(items):
        try:
            # ── 1. Read title + channel name silently ─────────────────────
            title = await get_text(
                item,
                "#video-title-link",
                "#video-title",
                "yt-formatted-string#video-title",
                "a#video-title-link",
                "h3 a",
            )
            channel_name = await get_text(
                item,
                "#channel-name a",
                "#channel-name",
                "ytd-channel-name a",
                "ytd-channel-name",
            )

            if DEBUG:
                print(f"  [debug] card {idx+1}: title={repr(title[:60]) if title else '(none)'}  channel={repr(channel_name)}")

            if not title:
                continue

            title_hit   = title_matches_keywords(title)
            channel_hit = channel_is_known(channel_name, known_channels)

            if not title_hit and not channel_hit:
                continue

            reason = ""
            if title_hit:
                matched_kw = next((kw for kw in BLOCKED_KEYWORDS if kw.lower() in title.lower()), "")
                reason = matched_kw
                print(f"  [~] Title match ({matched_kw}): \"{title}\"  —  {channel_name or 'unknown'}")
            else:
                print(f"  [~] Known channel: {channel_name}  —  \"{title}\"")

            # ── 2. Click "Not interested" ──────────────────────────────────
            not_interested = await open_menu_and_click(page, item, "Not interested")
            if DEBUG:
                print(f"  [debug]   'Not interested' clicked: {not_interested}")

            # After "Not interested" the card may be replaced by a dismissal
            # banner. Wait briefly for the DOM to settle before the second action.
            await page.wait_for_timeout(800)

            # ── 3. Click "Don't recommend channel" ────────────────────────
            # The card element might still be in the DOM (just visually changed).
            # Try the same item handle first; if the ⋮ button is gone the call
            # returns False gracefully.
            dont_recommend = await open_menu_and_click(page, item, "Don't recommend channel")
            if DEBUG:
                print(f"  [debug]   'Don't recommend channel' clicked: {dont_recommend}")

            if not_interested or dont_recommend:
                blocked += 1
                if channel_name:
                    was_new = channels_db.add_channel(channel_name, reason)
                    known_channels.add(channel_name.lower())
                    if was_new and DEBUG:
                        print(f"  [db] Saved: {channel_name}")
                print(f"  [+] #{blocked:>3}  {channel_name or 'unknown channel'}")

        except PlaywrightTimeoutError:
            await safe_close_menu(page)
        except Exception as exc:
            print(f"  [!] Skipped card {idx+1}: {exc}")
            await safe_close_menu(page)

    return blocked


async def dismiss_banners(page) -> None:
    """Dismiss common YouTube overlays (cookie consent, notification prompts)."""
    selectors = [
        "button[aria-label='Dismiss']",
        "button[aria-label='No thanks']",
        "tp-yt-paper-button#dismiss-button",
        "button.yt-spec-button-shape-next--filled",  # 'Reject all' cookie banner
    ]
    for sel in selectors:
        try:
            btn = await page.query_selector(sel)
            if btn:
                await btn.click()
                await page.wait_for_timeout(500)
        except Exception:
            pass


async def main() -> None:
    print("=" * 58)
    print("  YouTube Channel Blocker  —  Ulaa Browser")
    print("=" * 58)

    ulaa = find_ulaa()
    if not ulaa:
        print("\nERROR: Ulaa browser executable not found.")
        print("Checked common locations, e.g.:")
        print("  /Applications/Ulaa.app/Contents/MacOS/Ulaa")
        print("\nInstall Ulaa from https://ulaa.com and try again.")
        sys.exit(1)

    print(f"Browser : {ulaa}")
    print(f"Session : {SESSION_DIR}")
    os.makedirs(SESSION_DIR, exist_ok=True)

    total = 0

    async with async_playwright() as p:
        # launch_persistent_context saves cookies/login state between runs.
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            executable_path=ulaa,
            headless=False,
            viewport={"width": 1400, "height": 900},
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
            ],
            ignore_default_args=["--enable-automation"],
        )

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        print(f"\nNavigating to {YOUTUBE_URL} …")
        await page.goto(YOUTUBE_URL, wait_until="domcontentloaded", timeout=30_000)
        await page.wait_for_timeout(3_000)

        # ── Prompt for login if not signed in ────────────────────────────────
        signed_in = await page.query_selector("#avatar-btn")
        if not signed_in:
            print("\n⚠  You are not signed in to YouTube.")
            print("   Log in inside the browser window that just opened.")
            input("   Press Enter here once you are signed in… ")
            await page.wait_for_timeout(2_000)

        await dismiss_banners(page)

        print("\nBlocking channels.  Press Ctrl-C at any time to stop.\n")

        idle_rounds = 0   # consecutive scroll passes with 0 blocks
        scroll_n    = 0

        try:
            while idle_rounds < 5:
                count = await block_visible_channels(page)
                total += count

                idle_rounds = 0 if count > 0 else idle_rounds + 1

                # Scroll down to load more content
                old_h = await page.evaluate("document.documentElement.scrollHeight")
                await page.evaluate("window.scrollBy(0, 900)")
                await page.wait_for_timeout(3_000)
                new_h = await page.evaluate("document.documentElement.scrollHeight")

                scroll_n += 1
                suffix = "  (no new content)" if new_h == old_h else ""
                print(f"[scroll {scroll_n:>3}]  total blocked so far: {total}{suffix}")

                if new_h == old_h:
                    idle_rounds += 1

        except KeyboardInterrupt:
            print("\n\nStopped by user.")

        print(f"\n{'='*58}")
        print(f"  Done!  Total channels blocked: {total}")
        print(f"{'='*58}\n")

        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
