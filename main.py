import asyncio
import json
import re

from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from automation.application_navigation import (
    open_application,
    reject_cookies,
)

from automation.application_login import (
    process_application_login,
    application_form_detected,
    login_required,
    open_account_registration,
)

from automation.navigation_agent import (
    decide_navigation,
)

from automation.application import process_sapsf

from config.profile_manager import load_profile

# ==================================================
# CONFIGURATION
# ==================================================

MAX_DECISION_STEPS = 15
PAGE_TIMEOUT = 30000

STATUS_READY = "READY FOR REVIEW"
STATUS_ATTENTION = "NEEDS ATTENTION"
STATUS_SKIPPED = "SKIPPED"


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
# PAGE HELPERS
# ==================================================


async def visible_control_exists(locator):
    for index in range(await locator.count()):
        if await locator.nth(index).is_visible():
            return True

    return False


async def apply_control_exists(page):
    pattern = re.compile(
        r"^(apply|apply now|apply for (this |the )?job|"
        r"start application|begin application)$",
        re.IGNORECASE,
    )

    controls = [
        page.get_by_role("button", name=pattern),
        page.get_by_role("link", name=pattern),
        page.get_by_role("menuitem", name=pattern),
    ]

    for locator in controls:
        if await visible_control_exists(locator):
            return True

    return False


async def registration_control_exists(page):
    pattern = re.compile(
        r"create an account|create account|register|sign up",
        re.IGNORECASE,
    )

    controls = [
        page.get_by_role("link", name=pattern),
        page.get_by_role("button", name=pattern),
    ]

    for locator in controls:
        if await visible_control_exists(locator):
            return True

    return False


async def linkedin_control_exists(page):
    pattern = re.compile(
        r"linkedin",
        re.IGNORECASE,
    )

    controls = [
        page.get_by_role("button", name=pattern),
        page.get_by_role("link", name=pattern),
    ]

    for locator in controls:
        if await visible_control_exists(locator):
            return True

    return False


# ==================================================
# ACCOUNT REGISTRATION FORM DETECTION
# ==================================================


async def account_registration_form_detected(page):
    """
    Identify an account-creation form using
    visible page content.

    Does not fill or submit the form.
    """

    heading = page.get_by_role(
        "heading",
        name=re.compile(
            r"create an account|create account|register",
            re.IGNORECASE,
        ),
    )

    if not await visible_control_exists(heading):
        return False

    password_fields = page.locator('input[type="password"]')

    visible_passwords = 0

    for index in range(await password_fields.count()):
        if await password_fields.nth(index).is_visible():
            visible_passwords += 1

    return visible_passwords >= 2


# ==================================================
# PAGE STATE DETECTION
# ==================================================


async def detect_page_state(page):
    """
    Evaluate available actions in priority order.
    """

    # Registration forms must be recognized before
    # generic login forms because both contain
    # password inputs.

    if await account_registration_form_detected(page):
        return "ACCOUNT_CREATION"

    if await application_form_detected(page):
        return "APPLICATION_FORM"

    if await apply_control_exists(page):
        return "APPLY"

    if await login_required(page):
        return "LOGIN"

    if await registration_control_exists(page):
        return "REGISTRATION"

    if await linkedin_control_exists(page):
        return "LINKEDIN"

    return "NAVIGATION"


# ==================================================
# NAVIGATION AGENT PAGE DESCRIPTION
# ==================================================


async def describe_current_page(page):
    """
    Extract visible page information for
    the Navigation Agent.

    Password values and other entered
    form values are not included.
    """

    return await page.evaluate("""() => {
            const visible = element => {
                const style = window.getComputedStyle(element);
                const rect = element.getBoundingClientRect();

                return (
                    style.display !== "none" &&
                    style.visibility !== "hidden" &&
                    rect.width > 0 &&
                    rect.height > 0
                );
            };

            const headings = Array.from(
                document.querySelectorAll(
                    "h1, h2, h3, [role='heading']"
                )
            )
            .filter(visible)
            .map(element => element.innerText.trim())
            .filter(Boolean)
            .slice(0, 20);

            const fields = Array.from(
                document.querySelectorAll(
                    "input, select, textarea"
                )
            )
            .filter(visible)
            .map(element => {
                const labels = element.labels
                    ? Array.from(element.labels)
                        .map(label => label.innerText.trim())
                    : [];

                return {
                    tag: element.tagName.toLowerCase(),
                    type: element.type || null,
                    name: element.name || null,
                    label: labels.join(" "),
                    required: element.required || false
                };
            })
            .slice(0, 60);

            return {
                title: document.title,
                headings,
                fields
            };
        }""")


# ==================================================
# NAVIGATION AGENT CONTROLS
# ==================================================


async def collect_page_controls(page):
    """
    Collect visible navigation controls.

    IDs correspond to their positions
    in the returned list.
    """

    return await page.evaluate("""() => {
            const visible = element => {
                const style = window.getComputedStyle(element);
                const rect = element.getBoundingClientRect();

                return (
                    style.display !== "none" &&
                    style.visibility !== "hidden" &&
                    rect.width > 0 &&
                    rect.height > 0
                );
            };

            return Array.from(
                document.querySelectorAll(
                    "a, button, [role='button'], [role='menuitem']"
                )
            )
            .filter(visible)
            .map((element, index) => ({
                id: index,
                text: (
                    element.innerText ||
                    element.getAttribute("aria-label") ||
                    ""
                ).trim().slice(0, 150),
                tag: element.tagName.toLowerCase(),
                role: element.getAttribute("role")
            }))
            .slice(0, 60);
        }""")


# ==================================================
# STRUCTURED NAVIGATION DECISION
# ==================================================


async def evaluate_navigation_agent(
    page,
    application_id,
):
    description = await describe_current_page(page)
    controls = await collect_page_controls(page)

    decision = await decide_navigation(
        application_id=application_id,
        page_description=json.dumps(
            description,
            ensure_ascii=False,
        ),
        controls=controls,
    )

    if decision is None:
        print("Navigation Agent could not determine the next action.")
        return None

    print(f"Detected stage: {decision['stage']}")
    print(f"Next action: {decision['action']}")
    print(
        "Delegate to Application Agent:",
        decision["delegate_to_application_agent"],
    )

    return decision


# ==================================================
# APPLICATION METADATA
# ==================================================


async def extract_application_metadata(page, result):
    title = await page.title()

    match = re.search(
        r"Job Application for (.+?) at (.+)",
        title,
        re.IGNORECASE,
    )

    if match:
        result["position"] = match.group(1).strip()
        result["company"] = match.group(2).split(" - ")[0].strip()


# ==================================================
# APPLICATION FORM PROCESSING
# ==================================================


async def process_application_form(page, profile, result):
    print("\nAPPLICATION FORM PROCESSING")

    await extract_application_metadata(
        page,
        result,
    )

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
        result["status"] = STATUS_READY

        result["reason"] = (
            "Application form processed. "
            "Manual review required. "
            "No submission attempted."
        )

    else:
        result["status"] = STATUS_ATTENTION

        result["reason"] = "Application form processing " "could not be confirmed."

    return result


# ==================================================
# CENTRAL DECISION TREE
# ==================================================


async def run_decision_tree(page, profile, result):
    """
    Coordinate application navigation,
    authentication, registration detection,
    and application processing.

    Never automatically submits job applications.
    """

    print("\nSTARTING ARTEMIS DECISION TREE")

    login_attempted = False
    navigation_attempts = 0

    MAX_NAVIGATION_ATTEMPTS = 3

    application_id = result["url"]

    for step in range(MAX_DECISION_STEPS):

        print(f"\nDecision step " f"{step + 1}/{MAX_DECISION_STEPS}")

        # ------------------------------------------
        # Page readiness
        # ------------------------------------------

        try:
            await page.wait_for_load_state(
                "domcontentloaded",
                timeout=15000,
            )
        except Exception:
            pass

        # ------------------------------------------
        # Cookie rejection
        # ------------------------------------------

        if not await reject_cookies(page):
            result["reason"] = "Cookie rejection requires attention."

            return result

        # ------------------------------------------
        # Detect state
        # ------------------------------------------

        state = await detect_page_state(page)

        print(f"Detected state: {state}")

        result["url"] = page.url

        # ==========================================
        # ACCOUNT CREATION
        # ==========================================

        if state == "ACCOUNT_CREATION":

            print("\nACCOUNT REGISTRATION FORM DETECTED")

            decision = await evaluate_navigation_agent(
                page,
                application_id,
            )

            if decision is None:
                result["reason"] = (
                    "Navigation Agent could not classify " "the registration form."
                )

                return result

            if (
                decision["stage"] == "ACCOUNT_CREATION"
                and decision["action"] == "FILL_FORM"
                and decision["delegate_to_application_agent"]
            ):
                print("\nApplication Agent not implemented yet.")

                result["reason"] = (
                    "Account registration form detected. " "Application Agent required."
                )

                return result

            result["reason"] = (
                "Registration form detected, but "
                "Navigation Agent did not request "
                "the expected form-filling action."
            )

            return result

        # ==========================================
        # APPLICATION FORM
        # ==========================================

        if state == "APPLICATION_FORM":

            return await process_application_form(
                page,
                profile,
                result,
            )

        # ==========================================
        # APPLY / NAVIGATION
        # ==========================================

        if state in ("APPLY", "NAVIGATION"):

            if navigation_attempts >= MAX_NAVIGATION_ATTEMPTS:
                result["reason"] = (
                    "Navigation attempt limit reached "
                    "without reaching the application."
                )

                return result

            navigation_attempts += 1

            print(
                f"Attempting application navigation "
                f"({navigation_attempts}/"
                f"{MAX_NAVIGATION_ATTEMPTS})."
            )

            previous_page = page
            previous_url = page.url

            page, opened = await open_application(page)

            result["url"] = page.url

            if not opened:
                result["reason"] = (
                    "Could not reach an application " "form or login page."
                )

                return result

            if page is not previous_page or page.url != previous_url:
                navigation_attempts = 0

            continue

        # ==========================================
        # LOGIN
        # ==========================================

        if state == "LOGIN":

            if login_attempted:
                result["reason"] = (
                    "Login was already attempted "
                    "but the application form "
                    "has not been reached."
                )

                return result

            login_attempted = True

            print("Attempting existing account login.")

            login_result = await process_application_login(
                page,
                profile,
            )

            login_status = login_result["status"]
            page = login_result["page"]

            result["url"] = page.url

            print(f"Login result: {login_status}")

            if login_status == "REGISTRATION_OPENED":
                print("Registration page received. " "Returning to decision tree.")

                continue

            if login_status == "LOGIN_SUCCESSFUL":
                continue

            result["reason"] = (
                "Login unsuccessful or " "application form not confirmed."
            )

            return result

        # ==========================================
        # REGISTRATION LINK
        # ==========================================

        if state == "REGISTRATION":

            print("Account registration option detected.")

            registration_page = await open_account_registration(page)

            if registration_page is None:
                result["reason"] = "Account registration navigation failed."

                return result

            page = registration_page

            result["url"] = page.url

            continue

        # ==========================================
        # LINKEDIN
        # ==========================================

        if state == "LINKEDIN":

            print(
                "LinkedIn authentication detected "
                "after checking supported alternatives."
            )

            result["reason"] = (
                "LinkedIn authentication is available, "
                "but is not currently supported."
            )

            return result

    # ==============================================
    # DECISION LIMIT
    # ==============================================

    result["reason"] = "Maximum decision steps reached."

    return result


# ==================================================
# PROCESS ONE APPLICATION
# ==================================================


async def process_application(browser, url, profile):

    result = {
        "url": url,
        "company": None,
        "position": None,
        "status": STATUS_ATTENTION,
        "reason": None,
        "skipped_questions": [],
        "attention_fields": [],
    }

    page = await browser.new_page()

    try:
        await page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=PAGE_TIMEOUT,
        )

        print(f"Opened: {page.url}")

        result["url"] = page.url

        return await run_decision_tree(
            page,
            profile,
            result,
        )

    except Exception as error:
        result["status"] = STATUS_ATTENTION

        result["reason"] = f"{type(error).__name__}: {error}"

        result["url"] = page.url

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
            print("   Fields needing attention:")

            for field in result["attention_fields"]:
                print(f"   - {field}")

    if skipped_urls:
        print("\nSkipped URLs")
        print("------------")

        for item in skipped_urls:
            print(f"- {item['url']}")
            print(f"  Reason: {item['reason']}")

    ready = sum(result["status"] == STATUS_READY for result in results)

    attention = sum(result["status"] == STATUS_ATTENTION for result in results)

    skipped = len(skipped_urls) + sum(
        result["status"] == STATUS_SKIPPED for result in results
    )

    print("\n" + "=" * 40)
    print("FINAL SUMMARY")
    print("=" * 40)

    print(f"Ready for Review: {ready}")
    print(f"Needs Attention: {attention}")
    print(f"Skipped: {skipped}")
    print("Automatic submissions: Disabled")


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
