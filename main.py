import asyncio
import re

from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from automation.application_navigation import open_application
from automation.application_login import process_application_login
from automation.platforms.application import process_sapsf

from config.profile_manager import load_profile

# ==================================================
# URL INPUT
# ==================================================


def normalize_url(value):
    url = value.strip()

    if not url:
        return None

    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    try:
        parsed = urlsplit(url)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or " " in parsed.netloc
            or parsed.port == 0
        ):
            return None

    except ValueError:
        return None

    return url


def collect_urls():
    print("\nARTEMIS")
    print("=======")
    print("Enter application URLs one at a time.")
    print("Press Enter on an empty line to start.\n")

    urls = []
    skipped = []
    seen = set()

    while True:
        value = input(f"URL {len(urls) + 1}: ").strip()

        if not value:
            break

        url = normalize_url(value)

        if url is None:
            print("Invalid URL. Skipped.")

            skipped.append(
                {
                    "url": value,
                    "reason": "Invalid URL",
                }
            )

            continue

        if url in seen:
            print("Duplicate URL. Skipped.")

            skipped.append(
                {
                    "url": url,
                    "reason": "Duplicate URL",
                }
            )

            continue

        seen.add(url)
        urls.append(url)

    return urls, skipped


# ==================================================
# APPLICATION PROCESSING
# ==================================================


async def process_application(browser, url, profile):

    result = {
        "url": url,
        "company": None,
        "position": None,
        "status": "NEEDS ATTENTION",
        "reason": None,
        "skipped_questions": [],
        "attention_fields": [],
    }

    page = await browser.new_page()

    try:
        # ------------------------------------------
        # Open original URL
        # ------------------------------------------

        await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=30000,
        )

        result["url"] = page.url

        print(f"Opened: {page.url}")

        # ------------------------------------------
        # AI-assisted navigation
        # ------------------------------------------

        page, opened = await open_application(page)

        result["url"] = page.url

        if not opened:
            result["reason"] = "Could not reach application or login page"
            return result

        # ------------------------------------------
        # Login
        # ------------------------------------------

        login_successful = await process_application_login(
            page,
            profile,
        )

        result["url"] = page.url

        if not login_successful:
            result["reason"] = "Login unsuccessful or application form " "not confirmed"
            return result

        # ------------------------------------------
        # Company and position
        # ------------------------------------------

        title = await page.title()

        match = re.search(
            r"Job Application for (.+?) at (.+)",
            title,
            re.IGNORECASE,
        )

        if match:
            result["position"] = match.group(1).strip()

            result["company"] = match.group(2).split(" - ")[0].strip()

        # ------------------------------------------
        # Application form processing
        # ------------------------------------------

        application_results = await process_sapsf(
            page,
            profile,
        )

        result["url"] = page.url

        result["skipped_questions"] = application_results.get(
            "skipped_questions",
            [],
        )

        result["attention_fields"] = application_results.get(
            "attention_fields",
            [],
        )

        if application_results.get("form_detected"):

            result["status"] = "READY FOR PHASE 2"

            result["reason"] = "Application form processed. " "No submission attempted."

        else:

            result["status"] = "NEEDS ATTENTION"

            result["reason"] = "Application form not confirmed"

        return result

    except Exception as error:

        result["status"] = "NEEDS ATTENTION"

        result["reason"] = f"{type(error).__name__}: {error}"

        return result


# ==================================================
# FINAL REPORT
# ==================================================


def print_final_report(results, skipped_urls):

    print("\n" + "=" * 40)
    print("ARTEMIS APPLICATION RESULTS")
    print("=" * 40)

    for index, result in enumerate(
        results,
        start=1,
    ):

        company = result["company"] or "Unknown Company"

        position = result["position"] or "Unknown Position"

        print(f"\n{index}. {company} - {position}")

        print(f"   Status: {result['status']}")

        print(f"   URL: {result['url']}")

        if result["reason"]:
            print(f"   Reason: {result['reason']}")

        if result["skipped_questions"]:

            print("   Skipped questions:")

            for question in result["skipped_questions"]:
                print(f"   - {question}")

        if result["attention_fields"]:

            print("   Questions needing attention:")

            for question in result["attention_fields"]:
                print(f"   - {question}")

    if skipped_urls:

        print("\nSkipped URLs")
        print("------------")

        for item in skipped_urls:

            print(f"- {item['url']}")

            print(f"  Reason: {item['reason']}")

    submitted = sum(result["status"] == "SUBMITTED" for result in results)

    needs_attention = sum(result["status"] == "NEEDS ATTENTION" for result in results)

    ready_for_phase_2 = sum(
        result["status"] == "READY FOR PHASE 2" for result in results
    )

    skipped = len(skipped_urls) + sum(
        result["status"] == "SKIPPED" for result in results
    )

    print("\n" + "=" * 40)
    print("FINAL SUMMARY")
    print("=" * 40)

    print(f"Submitted: {submitted}")
    print(f"Needs Attention: {needs_attention}")
    print(f"Ready for Phase 2: {ready_for_phase_2}")
    print(f"Skipped URLs: {skipped}")


# ==================================================
# MAIN
# ==================================================


async def main():

    urls, skipped_urls = collect_urls()

    if not urls:

        print("\nNo applications to process.")

        if skipped_urls:
            print_final_report(
                [],
                skipped_urls,
            )

        return

    profile = load_profile()

    print(f"\n{len(urls)} application(s) queued.\n")

    results = []

    async with async_playwright() as playwright:

        browser = await playwright.chromium.launch(
            headless=False,
        )

        try:

            for index, url in enumerate(
                urls,
                start=1,
            ):

                print(f"Processing application " f"{index} of {len(urls)}...")

                result = await process_application(
                    browser,
                    url,
                    profile,
                )

                results.append(result)

                print(f"Application {index}: " f"{result['status']}")

            print_final_report(
                results,
                skipped_urls,
            )

            print("\nAll application tabs will remain open.")

            print(
                "Complete any required manual verification "
                "before closing the browser."
            )

            await asyncio.to_thread(
                input,
                "\nPress Enter to close the browser...",
            )

        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
