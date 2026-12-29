import asyncio
import contextlib
import io
import re

from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from automation.platform_detector import detect_platform
from automation.platforms.greenhouse import process_greenhouse
from config.profile_manager import load_profile

# --------------------------------------------------
# URL Input
# --------------------------------------------------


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


# --------------------------------------------------
# Application Processing
# --------------------------------------------------


async def process_application(browser, url, profile):
    result = {
        "url": url,
        "company": None,
        "position": None,
        "platform": None,
        "status": "NEEDS ATTENTION",
        "reason": None,
        "skipped_questions": [],
        "attention_fields": [],
    }

    # Each application gets its own tab.
    page = await browser.new_page()

    try:
        await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=30000,
        )

        result["url"] = page.url

        title = await page.title()

        match = re.search(
            r"Job Application for (.+?) at (.+)",
            title,
            re.IGNORECASE,
        )

        if match:
            result["position"] = match.group(1).strip()
            result["company"] = match.group(2).split(" - ")[0].strip()

        platform = detect_platform(page.url)
        result["platform"] = platform

        if platform != "greenhouse":
            result["status"] = "SKIPPED"
            result["reason"] = "Unsupported platform"
            return result

        # ------------------------------------------
        # Run Greenhouse Automation
        # ------------------------------------------

        captured_output = io.StringIO()

        with contextlib.redirect_stdout(captured_output):
            greenhouse_results = await process_greenhouse(
                page,
                profile,
            )

        result["skipped_questions"] = greenhouse_results.get(
            "skipped_questions",
            [],
        )

        result["attention_fields"] = greenhouse_results.get(
            "attention_fields",
            [],
        )

        # ------------------------------------------
        # Submission Status
        # ------------------------------------------

        submission_status = greenhouse_results.get("submission_status")

        if submission_status == "SUBMITTED":
            result["status"] = "SUBMITTED"

        elif submission_status == "NEEDS VERIFICATION":
            result["status"] = "NEEDS VERIFICATION"
            result["reason"] = "Manual verification required"

        elif submission_status == "UNCERTAIN":
            result["status"] = "UNCERTAIN"
            result["reason"] = "Submission attempted but not confirmed"

        elif submission_status == "NEEDS ATTENTION":
            result["status"] = "NEEDS ATTENTION"
            result["reason"] = "Application could not be submitted"

        else:
            result["status"] = "NEEDS ATTENTION"
            result["reason"] = "Submission status was not returned"

        return result

    except Exception as error:
        result["status"] = "NEEDS ATTENTION"
        result["reason"] = f"{type(error).__name__}: {error}"

        return result

    # Do not close the tab.
    # The user may need to return to it.


# --------------------------------------------------
# Final Report
# --------------------------------------------------


def print_final_report(results, skipped_urls):
    print("\n" + "=" * 40)
    print("ARTEMIS APPLICATION RESULTS")
    print("=" * 40)

    for index, result in enumerate(results, start=1):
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

    needs_verification = sum(
        result["status"] == "NEEDS VERIFICATION" for result in results
    )

    needs_attention = sum(result["status"] == "NEEDS ATTENTION" for result in results)

    uncertain = sum(result["status"] == "UNCERTAIN" for result in results)

    skipped = len(skipped_urls) + sum(
        result["status"] == "SKIPPED" for result in results
    )

    print("\n" + "=" * 40)
    print("FINAL SUMMARY")
    print("=" * 40)

    print(f"Submitted: {submitted}")
    print(f"Needs Verification: {needs_verification}")
    print(f"Needs Attention: {needs_attention}")
    print(f"Uncertain: {uncertain}")
    print(f"Skipped URLs: {skipped}")


# --------------------------------------------------
# Main
# --------------------------------------------------


async def main():
    urls, skipped_urls = collect_urls()

    if not urls:
        print("\nNo applications to process.")

        if skipped_urls:
            print_final_report([], skipped_urls)

        return

    profile = load_profile()

    print(f"\n{len(urls)} application(s) queued.\n")

    results = []

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=False,
        )

        try:
            for index, url in enumerate(urls, start=1):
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

            await asyncio.to_thread(input, "\nPress Enter to close the browser...")

        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
