#!/usr/bin/env python3
"""
YouTube Channel Blocker
-----------------------
Flow:
  1. Open youtube.com
  2. Find all visible cards
  3. Match cards against keywords (title or channel name)
  4. Click more options on each matched card
  5. Click "Don't recommend channel" (or "Hide")
  6. Wait 2 seconds for the UI to respond
  7. Loop back to step 2
  8. Scroll down every 60 seconds
"""

import argparse
import asyncio
import glob
import os
import random
import sys
import time

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

from keywords import KEYWORDS

SESSION_DIR           = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ulaa_session")
MAX_STUCK_RETRIES     = 3     # scroll anyway after this many passes with zero progress
RELOAD_INTERVAL_SECS  = 120   # reload youtube.com every 2 minutes to refresh the feed
MAX_ITERATIONS        = 1000  # stop after this many scan passes

# Anti-detection delay ranges (seconds)
DELAY_BETWEEN_CARDS   = (1.5, 3.5)   # random wait between processing each card
DELAY_AFTER_BLOCK     = (2.0, 4.0)   # extra wait after a successful block
DELAY_AFTER_SCROLL    = (3.0, 6.0)   # wait for new cards after scrolling
DELAY_AFTER_RELOAD    = (5.0, 10.0)  # wait after a full page reload
COOL_DOWN_EVERY       = 20           # take a longer cool-down pause every N blocks
COOL_DOWN_DURATION    = (30, 60)     # seconds to pause during a cool-down

# Menu popup item selectors (covers old + new YouTube Polymer)
MENU_SEL = (
    "ytd-menu-service-item-renderer, "
    "ytd-menu-navigation-item-renderer, "
    "tp-yt-paper-item, "
    "yt-list-item-view-model, "
    "ytd-menu-popup-renderer [role='menuitem'], "
    "tp-yt-paper-listbox [role='option'], "
    "[role='menuitem']"
)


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
    for path in glob.glob("/Applications/Ulaa*.app/Contents/MacOS/*"):
        if os.path.isfile(path) and not path.endswith((".dylib", ".so")):
            return path
    return ""


def keyword_match(text: str) -> str:
    t = text.lower()
    for kw in KEYWORDS:
        if kw.lower() in t:
            return kw
    return ""


async def get_card_text(card) -> tuple[str, str]:
    try:
        r = await card.evaluate("""
            (card) => {
                let title = '';
                for (const sel of ['#video-title','a#video-title-link','yt-formatted-string#video-title',
                                   'h3 a','#video-title-link','span#video-title','a[id*="video-title"]']) {
                    const el = card.querySelector(sel);
                    if (el) {
                        title = (el.getAttribute('title') || el.getAttribute('aria-label') || el.innerText || '').trim();
                        if (title) break;
                    }
                }
                let channel = '';
                for (const sel of ['#channel-name a','#channel-name','ytd-channel-name a',
                                   'ytd-channel-name','.ytd-channel-name']) {
                    const el = card.querySelector(sel);
                    if (el) {
                        channel = (el.getAttribute('title') || el.getAttribute('aria-label') || el.innerText || '').trim();
                        if (channel) break;
                    }
                }
                return { title, channel };
            }
        """)
        return (r.get("title") or "", r.get("channel") or "")
    except Exception:
        return ("", "")


async def open_card_menu(page, card) -> bool:
    """Hover card, click the three-dot button, wait for menu. Returns True on success."""
    await card.scroll_into_view_if_needed()
    await page.wait_for_timeout(500)
    await card.hover()
    await page.wait_for_timeout(800)

    btn = None
    for sel in [
        "button[aria-label='More options']",
        "button[aria-label='More actions']",
        "button[aria-label='Action menu']",
        "ytd-menu-renderer button",
        "yt-icon-button#button",
    ]:
        btn = await card.query_selector(sel)
        if btn:
            break

    if not btn:
        return False

    await btn.click()
    try:
        await page.wait_for_selector(MENU_SEL, timeout=4_000)
        await page.wait_for_timeout(600)
        return True
    except PWTimeout:
        await page.keyboard.press("Escape")
        return False


async def click_block_option(page) -> str | None:
    """
    From the open menu, click:
      1st choice: "Don't recommend channel"  (exact label from screenshot)
      2nd choice: "Not interested"            (fallback)
    Returns the text of the item clicked, or None.
    """
    await page.wait_for_timeout(500)

    items = await page.query_selector_all(MENU_SEL)
    texts: list[str] = []
    for el in items:
        try:
            t = (await el.inner_text()).strip()
        except Exception:
            t = ""
        texts.append(t)

    visible = [t for t in texts if t]
    # Quiet: menu items can be very noisy — enable manually when debugging
    # print(f"  [debug] menu items: {visible}")

    async def try_click(el) -> bool:
        """Try Playwright click first, fall back to JS dispatchEvent."""
        try:
            await el.click(timeout=2_000)
            return True
        except Exception:
            pass
        try:
            await el.evaluate(
                "el => el.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}))"
            )
            return True
        except Exception:
            return False

    async def js_click_by_text(target_texts: list[str]) -> str | None:
        """
        JS-based fallback: walk every visible element in the page and click
        the first one whose trimmed text matches any target.
        """
        for target in target_texts:
            result = await page.evaluate(
                """(target) => {
                    const walker = document.createTreeWalker(
                        document.body,
                        NodeFilter.SHOW_ELEMENT
                    );
                    while (walker.nextNode()) {
                        const el = walker.currentNode;
                        const txt = (el.innerText || el.textContent || '').trim().toLowerCase();
                        if (txt === target.toLowerCase() || txt.includes(target.toLowerCase())) {
                            const rect = el.getBoundingClientRect();
                            if (rect.width > 0 && rect.height > 0) {
                                el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true}));
                                return txt;
                            }
                        }
                    }
                    return null;
                }""",
                target
            )
            if result:
                return result
        return None

    # Priority 1 — "Don't recommend channel" (and close variants)
    RECOMMEND_MATCHES = [
        "don't recommend channel",
        "don\u2019t recommend channel",
        "dont recommend channel",
        "don't recommend",
        "hide channel",
        "not interested in this channel",
    ]
    for el, text in zip(items, texts):
        if any(m in text.lower() for m in RECOMMEND_MATCHES):
            print(f"→ action: clicking '{text}'")
            if await try_click(el):
                await page.wait_for_timeout(600)
                return text

    # Priority 2 — "Not interested"
    for el, text in zip(items, texts):
        if "not interested" in text.lower():
            print(f"→ action: clicking '{text}'")
            if await try_click(el):
                await page.wait_for_timeout(600)
                return text

    # Priority 3 — "Hide" (hides the individual video from the feed)
    HIDE_MATCHES = ["hide", "don't show this video", "remove from recommendations"]
    for el, text in zip(items, texts):
        if any(m in text.lower() for m in HIDE_MATCHES):
            print(f"→ action: clicking '{text}'")
            if await try_click(el):
                await page.wait_for_timeout(600)
                return text

    # Priority 4 — JS fallback: search entire DOM for matching text
    print("• debug: DOM selector found nothing — trying JS text-walk fallback")
    all_targets = RECOMMEND_MATCHES + ["not interested"] + HIDE_MATCHES
    result = await js_click_by_text(all_targets)
    if result:
        print(f"→ action: JS fallback clicked '{result}'")
        await page.wait_for_timeout(600)
        return result

    return None


async def wait_for_toast(page, timeout_ms: int = 3_000) -> str:
    """
    Poll actual toast/snackbar DOM elements only — no body-text scan
    (avoids false positives from menu items already in the page DOM).
    """
    SELECTORS = [
        "ytd-toast-message",
        "yt-toast",
        "tp-yt-paper-toast",
        "yt-formatted-string.ytd-toast-message",
        "div#toast",
        ".snackbar",
    ]
    deadline = time.time() + timeout_ms / 1000.0
    while time.time() < deadline:
        for sel in SELECTORS:
            try:
                el = await page.query_selector(sel)
                if el:
                    msg = (await el.inner_text()).strip()
                    if msg:
                        return msg
            except Exception:
                pass
        await page.wait_for_timeout(300)
    return ""


async def click_show_more(page) -> bool:
    """
    After scrolling, look for a 'Show more' / 'Continue' / 'Load more' button
    and click it so new cards are revealed. Returns True if found and clicked.
    """
    SHOW_MORE_TEXTS = [
        "show more",
        "load more",
        "continue",
        "see more",
        "more videos",
        "show results",
    ]
    # CSS selectors that YouTube uses for its continuation buttons
    SHOW_MORE_SELS = [
        "ytd-continuation-item-renderer paper-button",
        "ytd-continuation-item-renderer button",
        "yt-next-continuation paper-button",
        "tp-yt-paper-button#button",
        "#button.ytd-continuation-item-renderer",
        "ytd-button-renderer#button",
    ]
    for sel in SHOW_MORE_SELS:
        try:
            btn = await page.query_selector(sel)
            if btn:
                txt = (await btn.inner_text()).strip().lower()
                if not txt or any(m in txt for m in SHOW_MORE_TEXTS):
                    await btn.scroll_into_view_if_needed()
                    await page.wait_for_timeout(300)
                    await btn.click()
                    print("→ clicked 'Show more' button")
                    await page.wait_for_timeout(1_500)
                    return True
        except Exception:
            pass
    # JS text-walk fallback
    for target in SHOW_MORE_TEXTS:
        found = await page.evaluate(
            """(target) => {
                const els = Array.from(document.querySelectorAll('button, tp-yt-paper-button, yt-button-shape'));
                for (const el of els) {
                    const txt = (el.innerText || el.textContent || '').trim().toLowerCase();
                    if (txt.includes(target)) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width > 0 && rect.height > 0) {
                            el.click();
                            return true;
                        }
                    }
                }
                return false;
            }""",
            target
        )
        if found:
            print(f"→ JS-clicked 'Show more' (matched '{target}')")
            await page.wait_for_timeout(1_500)
            return True
    return False


async def scan_and_block(page, iteration: int) -> tuple[int, int]:
    """
    Scan all unprocessed cards on the current view.
    Only marks a card as done after a SUCCESSFUL action (or empty/no-keyword card).
    Returns (blocked, pending) where pending = cards that still need processing.
    """
    CARD_SEL = (
        "ytd-rich-item-renderer, "
        "ytd-video-renderer, "
        "ytd-grid-video-renderer, "
        "ytd-compact-video-renderer"
    )
    cards = await page.query_selector_all(CARD_SEL)
    if not cards:
        cards = await page.query_selector_all("ytd-rich-grid-media")

    unprocessed = []
    for card in cards:
        try:
            if not await card.get_attribute("data-bot-done"):
                unprocessed.append(card)
        except Exception:
            pass

    print(f"\n[Iter {iteration}] {len(unprocessed)} unprocessed card(s)  (total on page: {len(cards)})")

    blocked = 0
    pending = 0

    for card in unprocessed:
        try:
            title, channel = await get_card_text(card)

            # No readable text — mark done and skip
            if not title and not channel:
                await card.evaluate("el => el.setAttribute('data-bot-done','1')")
                continue

            kw = keyword_match(title) or keyword_match(channel)

            # No keyword — mark done and skip
            if not kw:
                await card.evaluate("el => el.setAttribute('data-bot-done','1')")
                continue

            matched_on  = "title"   if keyword_match(title)   else "channel"
            matched_val = title     if matched_on == "title"   else channel
            print(f"• match: {kw!r} on {matched_on}={matched_val!r}")

            # Highlight the card being processed with a thick coloured border
            await card.evaluate(
                "el => el.style.cssText += ';outline:4px solid #FF3B30;outline-offset:-4px;border-radius:8px;transition:outline 0.2s;'"
            )

            # Human-like pre-action pause before touching the card
            await page.wait_for_timeout(int(random.uniform(*DELAY_BETWEEN_CARDS) * 1000))

            # Step 4: open the three-dot menu
            if not await open_card_menu(page, card):
                print("⚠ warn: could not open menu — will retry next pass")
                pending += 1
                continue  # do NOT mark done

            # Step 5: click block option
            clicked = await click_block_option(page)

            if clicked:
                # Step 6: wait 2s
                await page.wait_for_timeout(2_000)

                # Verify specific YouTube confirm messages: "Video removed" or "Video is hidden from feed"
                toast = await wait_for_toast(page, timeout_ms=3_000)
                if toast:
                    print(f"✓ done: '{clicked}' | toast: {toast!r}")
                else:
                    # Check if the card itself changed to an "Undo" state which contains the text
                    # "Video removed" or "Video is hidden from feed"
                    try:
                        card_text = (await card.inner_text()).lower()
                        if "video removed" in card_text or "hidden from feed" in card_text:
                            print(f"✓ done: '{clicked}' | UI: Video removed/hidden")
                        else:
                            print(f"✓ done: '{clicked}'")
                    except Exception:
                        print(f"✓ done: '{clicked}'")

                # Mark done only on success — flash green then remove border
                await card.evaluate(
                    "el => { el.style.outline='4px solid #34C759'; "
                    "setTimeout(() => el.style.outline='none', 800); "
                    "el.setAttribute('data-bot-done','1'); }"
                )
                blocked += 1
            else:
                print("⚠ warn: no block option in menu — pressing Escape, will retry")
                # Turn border orange to signal retry
                await card.evaluate(
                    "el => el.style.cssText += ';outline:4px solid #FF9500;outline-offset:-4px;border-radius:8px;'"
                )
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(400)
                pending += 1  # do NOT mark done

        except Exception as exc:
            print(f"✖ error: {exc}")
            try:
                await page.keyboard.press("Escape")
            except Exception:
                pass
            await page.wait_for_timeout(400)
            pending += 1

    return blocked, pending


async def feed_loop(page, label: str, url: str, shared_total: list) -> None:
    """
    Run the scan-and-block loop on a single tab (page).
    `label`        — short name shown in console ("Home" / "Subscriptions")
    `url`          — feed URL to load and periodically reload
    `shared_total` — one-element list [int] shared between both tabs for the
                     combined grand-total counter and cool-down trigger
    """
    iteration     = 0
    stuck_retries = 0
    last_reload   = time.time()

    print(f"\n[{label}] Opening {url} …")
    await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    await page.wait_for_timeout(3_000)

    # Dismiss any consent / promo overlays
    for sel in [
        "button[aria-label='Dismiss']",
        "button[aria-label='No thanks']",
        "tp-yt-paper-button#dismiss-button",
    ]:
        try:
            b = await page.query_selector(sel)
            if b:
                await b.click()
                await page.wait_for_timeout(300)
        except Exception:
            pass

    print(f"[{label}] Scanning… (up to {MAX_ITERATIONS} passes, reloads every 2 min)\n")

    while iteration < MAX_ITERATIONS:
        iteration += 1

        # Reload every 2 minutes to get a fresh feed
        if time.time() - last_reload >= RELOAD_INTERVAL_SECS:
            print(f"\n[{label}/Reload] reloading {url} …")
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            delay = random.uniform(*DELAY_AFTER_RELOAD)
            print(f"[{label}/Reload] done — waiting {delay:.1f}s…")
            await page.wait_for_timeout(int(delay * 1000))
            last_reload   = time.time()
            stuck_retries = 0
            continue

        blocked, pending = await scan_and_block(page, iteration)
        shared_total[0] += blocked

        if blocked:
            print(f"  [{label}] → combined total blocked: {shared_total[0]}")

            delay = random.uniform(*DELAY_AFTER_BLOCK)
            print(f"  [{label}] waiting {delay:.1f}s after block…")
            await page.wait_for_timeout(int(delay * 1000))

            # Periodic cool-down (shared across both tabs)
            if shared_total[0] % COOL_DOWN_EVERY == 0:
                cool = random.uniform(*COOL_DOWN_DURATION)
                print(f"\n[{label}/cool-down] {shared_total[0]} total blocks — pausing {cool:.0f}s…")
                await page.wait_for_timeout(int(cool * 1000))

        if pending == 0:
            print(f"\n[{label}/Scroll] all cards processed — scrolling…")
            await page.evaluate("window.scrollBy(0, 900)")
            delay = random.uniform(*DELAY_AFTER_SCROLL)
            await page.wait_for_timeout(int(delay * 1000))
            await click_show_more(page)
            stuck_retries = 0
        elif blocked == 0:
            stuck_retries += 1
            if stuck_retries >= MAX_STUCK_RETRIES:
                print(f"\n[{label}/Scroll] {stuck_retries} passes with no progress — scrolling anyway…")
                await page.evaluate("window.scrollBy(0, 900)")
                delay = random.uniform(*DELAY_AFTER_SCROLL)
                await page.wait_for_timeout(int(delay * 1000))
                await click_show_more(page)
                stuck_retries = 0
            else:
                print(f"  [{label}/retry] {pending} pending — attempt {stuck_retries}/{MAX_STUCK_RETRIES}")
                await page.wait_for_timeout(int(random.uniform(*DELAY_BETWEEN_CARDS) * 1000))
        else:
            stuck_retries = 0
            await page.wait_for_timeout(int(random.uniform(*DELAY_BETWEEN_CARDS) * 1000))

    print(f"\n[{label}/Done] Reached {MAX_ITERATIONS} iterations.")


async def main(use_chromium: bool = False) -> None:
    print("=" * 60)
    print("  YouTube Channel Blocker")
    print(f"  Keywords loaded : {len(KEYWORDS)}")
    print("  Tabs: Home feed + Subscriptions feed")
    print("  Ctrl+C to stop.")
    print("=" * 60)

    if use_chromium:
        print("\nMode: Playwright Chromium (debug)")
    else:
        ulaa = find_ulaa()
        if not ulaa:
            print("\nERROR: Ulaa browser not found.")
            print("  Install from https://ulaa.com or run with --use-chromium")
            sys.exit(1)
        print(f"\nBrowser : {ulaa}")
    print(f"Session : {SESSION_DIR}\n")

    os.makedirs(SESSION_DIR, exist_ok=True)

    async with async_playwright() as p:
        if use_chromium:
            browser   = await p.chromium.launch(
                headless=False,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
            )
            ctx       = await browser.new_context(viewport=None)
            page_home = await ctx.new_page()
        else:
            ctx       = await p.chromium.launch_persistent_context(
                user_data_dir=SESSION_DIR,
                executable_path=ulaa,
                headless=False,
                viewport=None,
                args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
                ignore_default_args=["--enable-automation"],
            )
            page_home = ctx.pages[0] if ctx.pages else await ctx.new_page()

        # Maximize window via CDP
        try:
            cdp         = await ctx.new_cdp_session(page_home)
            window_info = await cdp.send("Browser.getWindowForTarget")
            win_id      = window_info["windowId"]
            await cdp.send("Browser.setWindowBounds", {
                "windowId": win_id,
                "bounds": {"windowState": "maximized"},
            })
            await page_home.wait_for_timeout(600)
            bounds = await cdp.send("Browser.getWindowBounds", {"windowId": win_id})
            w = bounds["bounds"].get("width", 1440)
            h = bounds["bounds"].get("height", 900)
            await cdp.detach()
            await page_home.set_viewport_size({"width": w, "height": h})
            print(f"[window] Maximized — viewport set to {w}x{h}")
        except Exception as e:
            print(f"[window] Could not maximize via CDP: {e}")

        # Sign-in check on the home page first
        print("Opening https://www.youtube.com/ …")
        await page_home.goto("https://www.youtube.com/", wait_until="domcontentloaded", timeout=30_000)
        await page_home.wait_for_timeout(3_000)

        if not await page_home.query_selector("#avatar-btn"):
            print("\nNot signed in — please log in inside the browser window.")
            input("Press Enter once signed in… ")
            await page_home.wait_for_timeout(2_000)

        # Open subscriptions in a second tab
        page_subs = await ctx.new_page()
        await page_subs.set_viewport_size({"width": w if 'w' in dir() else 1440,
                                           "height": h if 'h' in dir() else 900})

        # Shared mutable counter so cool-down fires on combined total
        shared_total = [0]

        print("\nStarting both feeds in parallel…")
        print("  Tab 1 → https://www.youtube.com/")
        print("  Tab 2 → https://www.youtube.com/feed/subscriptions\n")

        await asyncio.gather(
            feed_loop(page_home, "Home", "https://www.youtube.com/", shared_total),
            feed_loop(page_subs, "Subs", "https://www.youtube.com/feed/subscriptions", shared_total),
        )

        print(f"\n[Done] Grand total blocked: {shared_total[0]}")
        await ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--use-chromium", action="store_true",
        help="Use Playwright Chromium instead of Ulaa (testing/debugging)"
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(use_chromium=args.use_chromium))
    except KeyboardInterrupt:
        print("\n\nStopped by user (Ctrl+C).")
        sys.exit(0)
