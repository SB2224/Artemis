import asyncio
import re

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

# --------------------------------------------------
# Helpers
# --------------------------------------------------


def normalize(text):
    return (
        re.sub(
            r"\s+",
            " ",
            str(text or ""),
        )
        .strip()
        .lower()
    )


# --------------------------------------------------
# Find Apply Controls
# --------------------------------------------------


async def find_apply_controls(page):
    """
    Find visible clickable elements containing
    Apply or Application.

    Returns matching elements in priority order.
    """

    selectors = [
        "a",
        "button",
        'input[type="button"]',
        'input[type="submit"]',
        '[role="button"]',
        "[onclick]",
    ]

    locator = page.locator(", ".join(selectors))

    matches = []

    count = await locator.count()

    for index in range(count):
        element = locator.nth(index)

        try:
            if not await element.is_visible():
                continue

            details = await element.evaluate("""
                element => ({
                    text: (
                        element.innerText ||
                        element.value ||
                        element.getAttribute("aria-label") ||
                        element.getAttribute("title") ||
                        ""
                    ).replace(/\\s+/g, " ").trim(),

                    tag: element.tagName.toLowerCase(),

                    href: element.getAttribute("href")
                })
                """)

            text = normalize(details["text"])

            if not ("apply" in text or "application" in text):
                continue

            # Prioritize explicit Apply controls.
            if text == "apply now":
                priority = 0

            elif text in (
                "apply",
                "apply for this job",
                "apply for job",
            ):
                priority = 1

            elif text.startswith("apply"):
                priority = 2

            else:
                priority = 3

            matches.append(
                {
                    "element": element,
                    "text": details["text"],
                    "tag": details["tag"],
                    "href": details["href"],
                    "priority": priority,
                    "index": index,
                }
            )

        except Exception:
            continue

    matches.sort(
        key=lambda item: (
            item["priority"],
            item["index"],
        )
    )

    return matches


# --------------------------------------------------
# Open Application
# --------------------------------------------------


async def open_application(page):
    """
    Navigate from a job posting to the application.

    This function only handles preliminary
    navigation, never application submission.
    """

    print("Searching for Apply controls...")

    try:
        await page.wait_for_load_state(
            "networkidle",
            timeout=8000,
        )

    except PlaywrightTimeoutError:
        pass

    await page.wait_for_timeout(1000)

    matches = await find_apply_controls(page)

    print(f"Found {len(matches)} Apply controls.")

    if not matches:
        print("No Apply control found.")

        return page, False

    # ----------------------------------------------
    # Report Matches
    # ----------------------------------------------

    for index, match in enumerate(
        matches,
        start=1,
    ):
        print(f"  {index}. " f"{match['text']} " f"({match['tag']})")

    # ----------------------------------------------
    # Select Best Match
    # ----------------------------------------------

    selected = matches[0]

    print(f"Selected: {selected['text']}")

    # ----------------------------------------------
    # Click Apply
    # ----------------------------------------------

    existing_pages = set(page.context.pages)

    try:
        await selected["element"].click(
            timeout=10000,
        )

    except Exception as error:
        print("Apply click failed: " f"{type(error).__name__}: {error}")

        return page, False

    # ----------------------------------------------
    # Detect Navigation
    # ----------------------------------------------

    await page.wait_for_timeout(2500)

    new_pages = [item for item in page.context.pages if item not in existing_pages]

    if len(new_pages) == 1:
        page = new_pages[0]

        try:
            await page.wait_for_load_state(
                "domcontentloaded",
                timeout=15000,
            )

        except PlaywrightTimeoutError:
            pass

        print("Application opened in a new tab.")

    elif len(new_pages) > 1:
        print("Multiple new tabs opened. " "Using the first new tab.")

        page = new_pages[0]

    print(f"Current URL: {page.url}")

    return page, True
