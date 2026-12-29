import re

from playwright.async_api import Page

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


async def find_visible(locators):
    """
    Find exactly one visible element from a list
    of possible locators.
    """

    for locator in locators:
        try:
            count = await locator.count()

            visible = []

            for index in range(count):
                item = locator.nth(index)

                if await item.is_visible():
                    visible.append(item)

            if len(visible) == 1:
                return visible[0]

        except Exception:
            continue

    return None


# --------------------------------------------------
# Application Form Detection
# --------------------------------------------------


async def application_form_detected(page):
    """
    Check for recognizable SAP SuccessFactors
    application sections.
    """

    sections = [
        "Profile Information",
        "My Documents",
        "External Work Experience",
        "Formal Education",
        "Job-Specific Information",
        "Prescreening Questions",
    ]

    try:
        body = normalize(
            await page.locator("body").inner_text(
                timeout=5000,
            )
        )

        matches = sum(normalize(section) in body for section in sections)

        return matches >= 2

    except Exception:
        return False


# --------------------------------------------------
# Login
# --------------------------------------------------


async def attempt_login(page, profile):
    """
    Log in using credentials from the profile.

    Does not create accounts or reset passwords.
    """

    credentials = profile.get(
        "sapsf_account_log_in",
        {},
    )

    if not isinstance(credentials, dict):
        return "INVALID LOGIN CONFIGURATION"

    # ----------------------------------------------
    # Retrieve Stored Credentials
    # ----------------------------------------------

    username = credentials.get("username_or_email")
    password = credentials.get("password")

    # ----------------------------------------------
    # Detect Login Form
    # ----------------------------------------------

    password_field = await find_visible(
        [
            page.locator('input[type="password"]'),
        ]
    )

    if password_field is None:
        return "LOGIN NOT REQUIRED OR ALREADY LOGGED IN"

    if not username or not password:
        return "LOGIN REQUIRED - CREDENTIALS MISSING"

    # ----------------------------------------------
    # Username Field
    # ----------------------------------------------

    username_field = await find_visible(
        [
            page.get_by_label(
                re.compile(
                    r"email address|username|user name",
                    re.IGNORECASE,
                )
            ),
            page.locator('input[type="email"]'),
            page.locator('input[name="username"]'),
            page.locator('input[name="email"]'),
        ]
    )

    if username_field is None:
        return "LOGIN REQUIRED - USERNAME FIELD NOT FOUND"

    # ----------------------------------------------
    # Fill Credentials
    # ----------------------------------------------

    try:
        await username_field.fill(
            str(username),
            timeout=5000,
        )

        await password_field.fill(
            str(password),
            timeout=5000,
        )

        # ------------------------------------------
        # Sign In
        # ------------------------------------------

        sign_in_button = await find_visible(
            [
                page.get_by_role(
                    "button",
                    name=re.compile(
                        r"^sign in$",
                        re.IGNORECASE,
                    ),
                ),
                page.locator('input[type="submit"]'),
            ]
        )

        if sign_in_button is None:
            return "LOGIN FIELDS FILLED - SIGN IN NOT FOUND"

        await sign_in_button.click(
            timeout=5000,
        )

        await page.wait_for_timeout(3000)

        # ------------------------------------------
        # Verify Login
        # ------------------------------------------

        remaining_password = await find_visible(
            [
                page.locator('input[type="password"]'),
            ]
        )

        if remaining_password is not None:
            return "LOGIN NOT CONFIRMED"

        return "LOGIN COMPLETED - SESSION NEEDS VERIFICATION"

    except Exception as error:
        return "LOGIN FAILED - " f"{type(error).__name__}"


# --------------------------------------------------
# Main SAP SuccessFactors Automation
# --------------------------------------------------


async def process_sapsf(page: Page, profile: dict):
    """
    Phase 1:
        Handle login.
        Confirm access to application form.
        Report results.

    Does not fill or submit applications.
    """

    print("\nSAP SuccessFactors module activated.")

    results = {
        "submission_status": "NOT SUBMITTED",
        "skipped_questions": [],
        "attention_fields": [],
        "login_status": None,
        "form_detected": False,
    }

    # ----------------------------------------------
    # Initial Page
    # ----------------------------------------------

    await page.wait_for_timeout(2000)

    print(f"Current page: {page.url}")
    print(f"Page title: {await page.title()}")

    # ----------------------------------------------
    # Check Whether Form Is Already Open
    # ----------------------------------------------

    if await application_form_detected(page):
        results["login_status"] = "ALREADY AT APPLICATION FORM"
        results["form_detected"] = True

        print("Application form already accessible.")
        print("Submission: NOT ATTEMPTED")

        return results

    # ----------------------------------------------
    # Login
    # ----------------------------------------------

    login_status = await attempt_login(
        page,
        profile,
    )

    results["login_status"] = login_status

    print(f"Login status: {login_status}")

    # ----------------------------------------------
    # Check Application Form
    # ----------------------------------------------

    await page.wait_for_timeout(2000)

    form_detected = await application_form_detected(
        page,
    )

    results["form_detected"] = form_detected

    if form_detected:
        print("Application form detected.")

    else:
        print("Application form not confirmed.")

        results["attention_fields"].append("Application form could not be confirmed")

    # ----------------------------------------------
    # Final Report
    # ----------------------------------------------

    print("\nSAP SuccessFactors Phase 1 Report")
    print("---------------------------------")
    print(f"Current URL: {page.url}")
    print(f"Login: {login_status}")
    print(f"Form detected: {form_detected}")
    print("Submission: NOT ATTEMPTED")

    return results
