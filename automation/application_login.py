import re

from playwright.async_api import expect

# ==================================================
# CONFIGURATION
# ==================================================

TIMEOUT = 15000


# ==================================================
# HELPERS
# ==================================================


async def unique_visible(locator):
    matches = []

    for index in range(await locator.count()):
        item = locator.nth(index)

        if await item.is_visible():
            matches.append(item)

    return matches[0] if len(matches) == 1 else None


async def application_form_detected(page):
    """
    Detect the application form currently supported
    by the existing application.py implementation.
    """

    button = page.get_by_role(
        "button",
        name="Profile Information",
        exact=True,
    )

    return await button.count() == 1


# ==================================================
# LOGIN DETECTION
# ==================================================


async def login_required(page):
    """
    Determine whether a visible password field exists.
    """

    password_field = await unique_visible(page.locator('input[type="password"]'))

    return password_field is not None


# ==================================================
# APPLICATION LOGIN
# ==================================================


async def process_application_login(page, profile):
    """
    Handle authentication before form completion.

    Uses existing SAP credentials for now.

    Returns True when:
        - The application form is already available.
        - Login succeeds and the form is detected.

    Returns False when:
        - Credentials are unavailable.
        - Login fields cannot be identified.
        - Authentication fails.
        - The application form cannot be confirmed.

    Never submits an application.
    """

    print("\nAPPLICATION LOGIN")

    # ----------------------------------------------
    # Check for existing application form
    # ----------------------------------------------

    if await application_form_detected(page):
        print("Application form already available.")
        return True

    # ----------------------------------------------
    # Detect login
    # ----------------------------------------------

    password_field = await unique_visible(page.locator('input[type="password"]'))

    if password_field is None:
        print("No supported login form detected.")
        return False

    print("Login form detected.")

    # ----------------------------------------------
    # Retrieve credentials
    # ----------------------------------------------

    credentials = profile.get(
        "sapsf_account_log_in",
        {},
    )

    if not isinstance(credentials, dict):
        print("Login credentials are invalid.")
        return False

    username = credentials.get("username_or_email")

    password = credentials.get("password")

    if not username or not password:
        print("Login credentials unavailable.")
        return False

    # ----------------------------------------------
    # Identify username field
    # ----------------------------------------------

    username_field = await unique_visible(
        page.get_by_role(
            "textbox",
            name=re.compile(
                r"Email Address|Username",
                re.IGNORECASE,
            ),
        )
    )

    if username_field is None:
        print("Username field not uniquely identified.")
        return False

    # ----------------------------------------------
    # Identify sign-in button
    # ----------------------------------------------

    sign_in_button = await unique_visible(
        page.get_by_role(
            "button",
            name="Sign In",
            exact=True,
        )
    )

    if sign_in_button is None:
        print("Sign In button not uniquely identified.")
        return False

    # ----------------------------------------------
    # Complete login
    # ----------------------------------------------

    try:
        await username_field.fill(
            str(username),
            timeout=TIMEOUT,
        )

        await expect(username_field).to_have_value(
            str(username),
            timeout=TIMEOUT,
        )

        await password_field.fill(
            str(password),
            timeout=TIMEOUT,
        )

        await sign_in_button.click(
            timeout=TIMEOUT,
        )

        # ------------------------------------------
        # Verify application form
        # ------------------------------------------

        await page.get_by_role(
            "button",
            name="Profile Information",
            exact=True,
        ).wait_for(
            state="visible",
            timeout=TIMEOUT,
        )

        print("Login successful.")
        print("Application form detected.")

        return True

    except Exception as error:
        print(
            "Login failed:",
            type(error).__name__,
        )

        return False
