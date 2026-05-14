# yt_channel_blocker

Automates hiding/removing unwanted YouTube feed cards (Home + Subscriptions) by clicking the card menu and choosing the appropriate "Don't recommend/Hide" actions. Built with Playwright (Python async) and a central keyword list in `keywords.py`.

WARNING: This tool drives a real browser and interacts with YouTube UI. Use responsibly — sign in with an account you control. Automation may be detected by YouTube and could violate their Terms of Service; use at your own risk.

## Features

- Scan YouTube Home and Subscriptions feeds for cards matching keywords in `keywords.py`.
- Click card menu → select hide / don't recommend options with robust fallbacks.
- Visual debug highlight of processed cards and toast confirmation polling.
- Randomized delays, cooldowns, and iteration limits to reduce detectability.

## Requirements

- Python 3.11+ (or compatible)
- Chromium (Playwright will download browsers when you run `playwright install`)
- The project's virtual environment (recommended)

## Quick setup

1. Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
python -m playwright install
```

3. Verify `keywords.py` contains the keywords you want to block. The list is intentionally editable.

## Running

Run the main automation script (opens a browser window and requires sign-in):

```bash
.venv/bin/python run.py
```

If you need the Chromium fallback (useful on some systems):

```bash
.venv/bin/python run.py --use-chromium
```

Notes:
- Sign-in: the script will open a browser where you should sign in to your YouTube/Google account.
- Testing: first run with a disposable or test account.
- Logs: the script prints debug messages to the console; watch for toast confirmations.

## Configuration

- `keywords.py`: central list of `BLOCKED_KEYWORDS` / `KEYWORDS` used to match cards. Edit to add/remove keywords.
- Timing and anti-detection parameters live in `run.py` (randomized delays, reload interval, iteration limits).

## Troubleshooting

- If Playwright raises `ModuleNotFoundError`, ensure the virtualenv is activated and `pip install -r requirements.txt` completed.
- If clicks fail due to DOM changes, `run.py` contains multiple click fallbacks; you may need to update selectors if YouTube changes layout.

## Contributing

PRs welcome. Keep changes minimal and document selector updates or new keywords.

## License

MIT — see LICENSE file (none included by default).

## Disclaimer

This project is provided as-is. The author is not responsible for misuse or account actions resulting from automated interactions with third-party services.
