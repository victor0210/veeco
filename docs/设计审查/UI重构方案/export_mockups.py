"""Export 2x Retina UI mockups from prototype.html via headless Chrome."""
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
IMAGES_DIR = BASE_DIR / "images"

BOARDS = [
    ("style-a-porcelain.png", "hero-style", "porcelain", 1840, 1040),
    ("style-b-editorial.png", "hero-style", "editorial", 1840, 1040),
    ("style-c-obsidian.png", "hero-style", "obsidian", 1840, 1040),
    ("style-d-enterprise.png", "hero-style", "enterprise", 1840, 1040),
    ("01-desktop-today.png", "desktop-today", "enterprise", 1440, 900),
    ("02-desktop-assign.png", "desktop-assign", "enterprise", 1440, 900),
    ("03-desktop-deliverable.png", "desktop-deliverable", "enterprise", 1440, 900),
    ("04-desktop-running-exception.png", "desktop-running-exception", "enterprise", 1440, 900),
    ("05-desktop-knowledge-rsi.png", "desktop-knowledge-rsi", "enterprise", 1440, 900),
    ("06-desktop-connections-settings.png", "desktop-connections-settings", "enterprise", 1440, 900),
    ("07-mobile-core-confirm.png", "mobile-core-confirm", "enterprise", 1440, 980),
    ("08-mobile-deliverable-exception.png", "mobile-deliverable-exception", "enterprise", 1440, 980),
]


def main():
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    proto_url = (BASE_DIR / "prototype.html").resolve().as_uri()

    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            for filename, board, theme, width, height in BOARDS:
                ctx = browser.new_context(
                    viewport={"width": width, "height": height},
                    device_scale_factor=2,
                )
                page = ctx.new_page()
                page.on("pageerror", lambda err: errors.append(f"{filename}: pageerror {err}"))
                page.on(
                    "console",
                    lambda msg: errors.append(f"{filename}: console.{msg.type} {msg.text}")
                    if msg.type == "error"
                    else None,
                )
                url = f"{proto_url}?export={board}&theme={theme}"
                page.goto(url, wait_until="load")
                page.wait_for_timeout(120)
                overflow = page.evaluate(
                    "document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert not overflow, f"Horizontal overflow detected on {filename}"
                out_path = IMAGES_DIR / filename
                page.screenshot(path=str(out_path), type="png")
                assert out_path.exists() and out_path.stat().st_size > 10000, f"Invalid screenshot {filename}"
                print(f"Exported {filename} ({width}x{height}@2x, {out_path.stat().st_size} bytes)")
                ctx.close()
        finally:
            browser.close()

    assert not errors, f"Console/page errors detected: {errors}"
    print(f"Successfully exported and verified {len(BOARDS)} mockups.")


if __name__ == "__main__":
    main()
