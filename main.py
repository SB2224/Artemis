import asyncio
from playwright.async_api import async_playwright
from automation.platform_detector import detect_platform
from automation.platforms.greenhouse import process_greenhouse
from config.profile_manager import load_profile


async def process_application(url, profile):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False)

        try:
            page = await browser.new_page()

            print(f"Opening application: {url}")

            await page.goto(url, wait_until="domcontentloaded")

            title = await page.title()
            platform = detect_platform(page.url)

            print(f"Page title: {title}")
            print(f"Final URL: {page.url}")
            print(f"Detected platform: {platform}")
            if platform == "greenhouse":
                await process_greenhouse(page, profile)
            else:
                print("No automation module available for this platform.")

        finally:
            await asyncio.to_thread(input, "\nPress Enter to close the browser...")
            await browser.close()


async def main():
    url = input("Enter an application URL: ").strip()

    if not url:
        print("No URL provided.")
        return

    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    profile = load_profile()
    print("Personal profile loaded successfully.")

    await process_application(url, profile)


if __name__ == "__main__":
    asyncio.run(main())
