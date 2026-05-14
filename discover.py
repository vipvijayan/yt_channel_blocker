#!/usr/bin/env python3
"""
discover.py — YouTube Channel Discovery
========================================
Searches YouTube for each keyword (minecraft, roblox, …) using:
  1. Regular video search results  — harvest channel names from video cards
  2. Channels tab search           — harvest dedicated channel cards

All found channel names are saved to channels.json via channels_db.
Run this first to build a comprehensive block list before running block_channels.py.

Usage:
    python discover.py
"""

import asyncio
import os
import sys
import glob

from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
import channels_db

# ── Configuration ─────────────────────────────────────────────────────────────

SESSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ulaa_yt_session")

# Keywords to search for. Both "video results" and the Channels tab are scraped.
SEARCH_KEYWORDS: list[str] = [
    "minecraft",
    "roblox",
    "minecraft gameplay",
    "roblox gameplay",
    "minecraft lets play",
    "roblox lets play",
]

# How many times to scroll on each search page to load more results.
SCROLL_PASSES = 6

# ─────────────────────────────────────────────────────────────────────────────


def find_ulaa() -> str:
    candidates = [
        "/Applications/Ulaa.app/Contents/MacOS/Ulaa",
        "/Applications/Ulaa.app/Contents/MacOS/Ulaa Browser",
        "/Applications/Ulaa Browser.app/Contents/MacOS/Ulaa Browser",
        "/Applications/Ulaa Browser.app/Contents/MacOS/Ulaa",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    for match in glob.glob("/Applications/Ulaa*.app/Contents/MacOS/*"):
        if os.path.isfile(match) and not match.endswith((".dylib", ".so")):
            return match
    return ""


async def get_attr_or_text(el) -> str:
    for attr in ("title", "aria-label"):
        val = await el.get_attribute(attr)
        if val and val.strip():
            return val.strip()
    return (await el.inner_text()).strip()


async def scrape_video_results(page, keyword: str) -> set[str]:
    """Search for keyword in video mode and collect channel names from result cards."""
    found: set[str] = set()
    url = f"https://www.youtube.com/results?search_query={keyword.replace(' ', '+')}"
    print(f"  [search:videos] {url}")
    await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    await page.wait_for_timeout(2_500)

    for _ in range(SCROLL_PASSES):
        # ytd-video-renderer — standard video result rows
        for renderer in await page.query_selector_all("ytd-video-renderer, ytd-rich-item-renderer"):
            for sel in [
                "ytd-channel-name a",
                "ytd-channel-name",
                "#channel-name a",
                "#channel-name",
                ".ytd-channel-name",
            ]:
                el = await renderer.query_selector(sel)
                if el:
                    name = await get_attr_or_text(el)
                    if name:
                        found.add(name)
                        break
        await page.evaluate("window.scrollBy(0, 1200)")
        await page.wait_for_timeout(1_500)

    return found


async def scrape_channel_results(page, keyword: str) -> set[str]:
    """Switch to the Channels tab and collect channel names directly."""
    found: set[str] = set()
    # sp=EgIQAg%3D%3D is YouTube's filter param for the Channels tab
    url = f"https://www.youtube.com/results?search_query={keyword.replace(' ', '+')}&&sp=EgIQAg%3D%3D"
    print(f"  [search:channels] {url}")
    await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    await page.wait_for_timeout(2_500)

    for _ in range(SCROLL_PASSES):
        for renderer in await page.query_selector_all("ytd-channel-renderer"):
            for sel in ["#channel-title a", "#channel-title", "yt-formatted-string#text a", "yt-formatted-string#text"]:
                el = await renderer.query_selector(sel)
                if el:
                    name = await get_attr_or_text(el)
                    if name:
                        found.add(name)
                        break
        await page.evaluate("window.scrollBy(0, 1200)")
        await page.wait_for_timeout(1_500)

    return found


async def main() -> None:
    print("=" * 60)
    print("  YouTube Channel Discovery")
    print("=" * 60)

    ulaa = find_ulaa()
    if not ulaa:
        print("\nERROR: Ulaa browser not found.")
        sys.exit(1)

    print(f"Browser : {ulaa}")
    print(f"Session : {SESSION_DIR}\n")
    os.makedirs(SESSION_DIR, exist_ok=True)

    total_new = 0

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            executable_path=ulaa,
            headless=False,
            viewport={"width": 1400, "height": 900},
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            ignore_default_args=["--enable-automation"],
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        # Login check
        await page.goto("https://www.youtube.com/", wait_until="domcontentloaded", timeout=30_000)
        await page.wait_for_timeout(2_000)
        signed_in = await page.query_selector("#avatar-btn")
        if not signed_in:
            print("You are not signed in. Log in inside the browser.")
            input("Press Enter once signed in… ")

        for keyword in SEARCH_KEYWORDS:
            print(f"\n── Keyword: \"{keyword}\" ──────────────────────────────────────")
            keyword_new = 0

            video_names    = await scrape_video_results(page, keyword)
            channel_names  = await scrape_channel_results(page, keyword)
            all_names = video_names | channel_names

            print(f"  Found {len(all_names)} unique channel names")
            for name in sorted(all_names):
                added = channels_db.add_channel(name, reason=keyword)
                if added:
                    keyword_new += 1
                    total_new += 1
                    print(f"    [+] {name}")

            print(f"  → {keyword_new} new channels added for \"{keyword}\"")

        await ctx.close()

    all_channels = channels_db.list_channels()
    print(f"\n{'='*60}")
    print(f"  Discovery complete.")
    print(f"  New channels added : {total_new}")
    print(f"  Total in database  : {len(all_channels)}")
    print(f"  Saved to           : {channels_db.DB_PATH}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(main())
