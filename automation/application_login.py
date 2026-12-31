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
    button = page.get_by_role(
        "button",
        name="Profile Information",
        exact=True,
    )

    return await button.count() == 1


async def login_required(page):
    password_field = await unique_visible(page.locator('input[type="password"]'))

    return password_field is not None


def login_result(status, page):
    return {
        "status": status,
        "page": page,
    }


# ==================================================
# LOGIN ERROR DETECTION
# ==================================================


async def login_error_detected(page):
    error = page.get_by_text(
        re.compile(
            r"Invalid email address or password",
            re.IGNORECASE,
        )
    )

    return await error.count() > 0 and await error.first.is_visible()


# ==================================================
# ACCOUNT REGISTRATION NAVIGATION
# ==================================================


async def open_account_registration(page):
    """
    Open account registration.

    Normal click first.
    Ctrl + Click only if normal navigation fails.

    Returns the registration Page or None.
    """

    print("\nSEARCHING FOR ACCOUNT REGISTRATION")

    pattern = re.compile(
        r"create an account|create account|register|sign up",
        re.IGNORECASE,
    )

    candidates = [
        page.get_by_role("link", name=pattern),
        page.get_by_role("button", name=pattern),
    ]

    for locator in candidates:
        control = await unique_visible(locator)

        if control is None:
            continue

        try:
            previous_url = page.url
            existing_pages = set(page.context.pages)

            # --------------------------------------
            # Normal click
            # --------------------------------------

            await control.click(timeout=TIMEOUT)
            await page.wait_for_timeout(1500)

            new_pages = [
                candidate
                for candidate in page.context.pages
                if candidate not in existing_pages
            ]

            if len(new_pages) == 1:
                registration_page = new_pages[0]

                await registration_page.wait_for_load_state("domcontentloaded")

                await registration_page.bring_to_front()

                print("Registration tab opened and activated.")

                return registration_page

            if page.url != previous_url:
                print("Registration opened in existing tab.")
                return page

            # --------------------------------------
            # Ctrl + Click fallback
            # --------------------------------------

            print("Normal click did not open registration. " "Trying Ctrl + Click.")

            await control.click(
                modifiers=["Control"],
                timeout=TIMEOUT,
            )

            await page.wait_for_timeout(1500)

            new_pages = [
                candidate
                for candidate in page.context.pages
                if candidate not in existing_pages
            ]

            if len(new_pages) == 1:
                registration_page = new_pages[0]

                await registration_page.wait_for_load_state("domcontentloaded")

                await registration_page.bring_to_front()

                print("Registration tab opened and activated.")
                print(f"Registration URL: {registration_page.url}")

                return registration_page

            if page.url != previous_url:
                print("Registration opened in existing tab.")
                return page

            print("Registration navigation not confirmed.")
            return None

        except Exception as error:
            print(
                "Account registration navigation failed:",
                type(error).__name__,
            )

            return None

    print("Account creation control not identified.")
    return None


# ==================================================
# APPLICATION LOGIN
# ==================================================


async def process_application_login(page, profile):
    """
    Handle existing-account authentication.

    Returns:
        {
            "status": "LOGIN_SUCCESSFUL",
            "page": Page,
        }

        {
            "status": "REGISTRATION_OPENED",
            "page": Page,
        }

        {
            "status": "NEEDS_ATTENTION",
            "page": Page,
        }

    Never submits a job application.
    """

    print("\nAPPLICATION LOGIN")

    # ----------------------------------------------
    # Existing application form
    # ----------------------------------------------

    if await application_form_detected(page):
        print("Application form already available.")

        return login_result(
            "LOGIN_SUCCESSFUL",
            page,
        )

    # ----------------------------------------------
    # Registration helper
    # ----------------------------------------------

    async def attempt_registration():
        registration_page = await open_account_registration(page)

        if registration_page is not None:
            return login_result(
                "REGISTRATION_OPENED",
                registration_page,
            )

        return login_result(
            "NEEDS_ATTENTION",
            page,
        )

    # ----------------------------------------------
    # Detect login form
    # ----------------------------------------------

    password_field = await unique_visible(page.locator('input[type="password"]'))

    if password_field is None:
        print("No supported login form detected.")

        return await attempt_registration()

    print("Login form detected.")

    # ----------------------------------------------
    # Credentials
    # ----------------------------------------------

    credentials = profile.get(
        "sapsf_account_log_in",
        {},
    )

    if not isinstance(credentials, dict):
        print("Login credentials are invalid.")

        return await attempt_registration()

    username = credentials.get("username_or_email")
    password = credentials.get("password")

    if not username or not password:
        print("Login credentials unavailable.")

        return await attempt_registration()

    # ----------------------------------------------
    # Username field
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

        return login_result(
            "NEEDS_ATTENTION",
            page,
        )

    # ----------------------------------------------
    # Sign-in button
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

        return login_result(
            "NEEDS_ATTENTION",
            page,
        )

    # ----------------------------------------------
    # Attempt login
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
        # Rejected credentials
        # ------------------------------------------

        if await login_error_detected(page):
            print("Existing account credentials rejected.")

            return await attempt_registration()

        # ------------------------------------------
        # Successful login
        # ------------------------------------------

        try:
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

            return login_result(
                "LOGIN_SUCCESSFUL",
                page,
            )

        except Exception:
            if await login_error_detected(page):
                print("Existing account credentials rejected.")

                return await attempt_registration()

            print("Application form not confirmed after login.")

            return login_result(
                "NEEDS_ATTENTION",
                page,
            )

    except Exception as error:
        print(
            "Login failed:",
            type(error).__name__,
        )

        if await login_error_detected(page):
            return await attempt_registration()

        return login_result(
            "NEEDS_ATTENTION",
            page,
        )
