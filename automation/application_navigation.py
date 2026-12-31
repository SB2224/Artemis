import asyncio
import re

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from automation.navigation_agent import ask_navigation_agent

# ==================================================
# CONFIGURATION
# ==================================================

MAX_NAVIGATION_STEPS = 12
NAVIGATION_TIMEOUT = 10000


# ==================================================
# HELPERS
# ==================================================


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


async def application_form_detected(page):
    """
    Detect the application form currently supported
    by application.py.
    """

    button = page.get_by_role(
        "button",
        name="Profile Information",
        exact=True,
    )

    return await button.count() == 1


async def login_detected(page):
    """
    Detect a visible password field.
    """

    fields = page.locator('input[type="password"]')

    for index in range(await fields.count()):
        if await fields.nth(index).is_visible():
            return True

    return False


async def navigation_complete(page):
    """
    Navigation ends when either the login page
    or the application form is available.
    """

    if await application_form_detected(page):
        print("Application form detected.")
        return True

    if await login_detected(page):
        print("Login page detected.")
        return True

    return False


# ==================================================
# COOKIE HANDLING
# ==================================================


async def reject_cookies(page):
    """
    Reject supported cookie consent requests.
    Never accepts cookies.
    """

    names = [
        "Reject All Cookies",
        "Reject All",
        "Decline All",
        "Reject Optional Cookies",
    ]

    for name in names:
        button = page.get_by_role(
            "button",
            name=name,
            exact=True,
        )

        try:
            if await button.count() != 1:
                continue

            if not await button.is_visible():
                continue

            await button.click(
                timeout=NAVIGATION_TIMEOUT,
            )

            await button.wait_for(
                state="hidden",
                timeout=NAVIGATION_TIMEOUT,
            )

            print(f"Cookies rejected: {name}")
            return True

        except Exception as error:
            print(
                "Cookie rejection failed:",
                type(error).__name__,
            )
            return False

    return True


# ==================================================
# FIND NAVIGATION CONTROLS
# ==================================================


async def find_apply_controls(page):
    """
    Find visible controls that may advance
    the application process.
    """

    selectors = [
        "a",
        "button",
        'input[type="button"]',
        'input[type="submit"]',
        '[role="button"]',
        '[role="menuitem"]',
        "[onclick]",
    ]

    locator = page.locator(", ".join(selectors))

    matches = []

    for index in range(await locator.count()):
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

                    href: element.getAttribute("href"),

                    id: element.id || "",

                    role: element.getAttribute("role") || ""
                })
            """)

            text = normalize(details["text"])

            if not text:
                continue

            forbidden = [
                "submit application",
                "submit your application",
                "accept cookies",
                "accept all",
                "allow all",
                "delete",
                "withdraw",
            ]

            if any(term in text for term in forbidden):
                continue

            navigation_terms = [
                "apply",
                "application",
                "continue",
                "next",
                "sign in",
                "log in",
                "login",
            ]

            if not any(term in text for term in navigation_terms):
                continue

            matches.append(
                {
                    "element": element,
                    "text": details["text"],
                    "tag": details["tag"],
                    "href": details["href"],
                    "id": details["id"],
                    "role": details["role"],
                }
            )

        except Exception:
            continue

    return matches


# ==================================================
# CONTROL IDENTITY
# ==================================================


async def control_identity(page, match):
    """
    Identify the actual DOM element so that
    different controls with identical labels
    can be distinguished.
    """

    try:
        identity = await match["element"].evaluate("""
            element => {
                const parts = [];
                let current = element;

                while (current && current.nodeType === 1) {
                    const parent = current.parentElement;

                    if (!parent) {
                        parts.unshift(
                            current.tagName.toLowerCase()
                        );
                        break;
                    }

                    const siblings = Array.from(
                        parent.children
                    ).filter(
                        item => item.tagName === current.tagName
                    );

                    const position = siblings.indexOf(
                        current
                    );

                    parts.unshift(
                        current.tagName.toLowerCase() +
                        ":nth-of-type(" + (position + 1) + ")"
                    );

                    current = parent;
                }

                return parts.join(" > ");
            }
        """)

        return (
            page.url,
            identity,
        )

    except Exception:
        return (
            page.url,
            match["tag"],
            match["id"],
            match["href"],
            match["text"],
        )


# ==================================================
# AI CONTROL SELECTION
# ==================================================


async def choose_navigation_control(
    page,
    matches,
    attempted_actions,
):
    """
    Ask the AI to choose among controls that
    have not already been attempted.
    """

    available = []

    for index, match in enumerate(matches):
        identity = await control_identity(
            page,
            match,
        )

        if identity in attempted_actions:
            continue

        available.append(
            {
                "original_index": index,
                "match": match,
                "identity": identity,
            }
        )

    if not available:
        print("No untried navigation controls remain.")
        return None, None

    descriptions = []

    for index, item in enumerate(available):
        match = item["match"]

        descriptions.append(
            f"{index}: "
            f"Text={match['text']!r}, "
            f"Tag={match['tag']!r}, "
            f"Role={match['role']!r}, "
            f"ID={match['id']!r}, "
            f"Href={match['href']!r}"
        )

    question = (
        "Select the next control that advances toward "
        "the job application form or applicant login page.\n\n"
        "Previously attempted controls have been removed.\n"
        "Only select from the numbered controls below.\n"
        "Prefer Apply Now or equivalent application "
        "navigation controls.\n"
        "Never select submission, cookie acceptance, "
        "deletion, withdrawal, or unrelated actions.\n"
        "If no suitable control exists, select null.\n\n"
        f"Current URL: {page.url}\n\n"
        "Available controls:\n" + "\n".join(descriptions)
    )

    try:
        response = await asyncio.wait_for(
            ask_navigation_agent(question),
            timeout=50,
        )

        response = response.strip()

        print(f"AI raw response: {response!r}")

        if response.upper() == "NONE":
            return None, None

        if not re.fullmatch(r"\d+", response):
            print("AI returned an invalid selection.")
            return None, None

        selected_index = int(response)

        if not 0 <= selected_index < len(available):
            print("AI selected an invalid index.")
            return None, None

        selected = available[selected_index]

        print(f"AI selected: " f"{selected['match']['text']}")

        return (
            selected["match"],
            selected["identity"],
        )

    except Exception as error:
        print(
            "AI navigation failed:",
            type(error).__name__,
        )
        return None, None


# ==================================================
# CLICK NAVIGATION CONTROL
# ==================================================


async def click_navigation_control(page, selected):
    """
    Click the selected control and detect
    whether a new tab opens.
    """

    existing_pages = set(page.context.pages)

    try:
        await selected["element"].click(
            timeout=NAVIGATION_TIMEOUT,
        )

    except Exception as error:
        print(
            "Navigation click failed:",
            type(error).__name__,
        )
        return page, False

    await page.wait_for_timeout(1500)

    new_pages = [item for item in page.context.pages if item not in existing_pages]

    if new_pages:
        page = new_pages[0]

        try:
            await page.wait_for_load_state(
                "domcontentloaded",
                timeout=15000,
            )

        except PlaywrightTimeoutError:
            pass

        print("Application opened in a new tab.")

    return page, True


# ==================================================
# MAIN NAVIGATION
# ==================================================


async def open_application(page):
    """
    Navigate toward an application using AI.

    Stop when a login page or supported application
    form is detected.

    Never submits an application.
    """

    print("Starting AI-assisted navigation...")

    attempted_actions = set()

    for step in range(MAX_NAVIGATION_STEPS):

        print(f"\nNavigation step " f"{step + 1}/{MAX_NAVIGATION_STEPS}")

        # ------------------------------------------
        # Wait for page readiness
        # ------------------------------------------

        try:
            await page.wait_for_load_state(
                "domcontentloaded",
                timeout=15000,
            )

        except PlaywrightTimeoutError:
            pass

        # ------------------------------------------
        # Reject cookies
        # ------------------------------------------

        if not await reject_cookies(page):
            print("Cookie rejection requires attention.")
            return page, False

        # ------------------------------------------
        # Check completion
        # ------------------------------------------

        if await navigation_complete(page):
            return page, True

        await page.wait_for_timeout(1000)

        # ------------------------------------------
        # Find controls
        # ------------------------------------------

        matches = await find_apply_controls(page)

        print(f"Found {len(matches)} navigation controls.")

        for index, match in enumerate(matches):
            print(
                f"  [{index}] "
                f"Text: {match['text']!r} | "
                f"Tag: {match['tag']} | "
                f"Href: {match['href']}"
            )

        if not matches:
            print("No navigation controls identified.")
            return page, False

        # ------------------------------------------
        # Ask AI
        # ------------------------------------------

        selected, identity = await choose_navigation_control(
            page,
            matches,
            attempted_actions,
        )

        if selected is None:
            print("No safe navigation action selected.")
            return page, False

        # ------------------------------------------
        # Click
        # ------------------------------------------

        page, clicked = await click_navigation_control(
            page,
            selected,
        )

        if not clicked:
            return page, False

        attempted_actions.add(identity)

        print(f"Current URL: {page.url}")

    # ----------------------------------------------
    # Final check
    # ----------------------------------------------

    if await navigation_complete(page):
        return page, True

    print("Navigation limit reached.")

    return page, False
