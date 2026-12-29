import re

from playwright.async_api import Page

from automation.platforms.sapsf_answers import (
    find_question_answer,
    normalize,
)

from automation.platforms.sapsf_fields import (
    fill_field,
    fill_radio_group,
)

from automation.platforms.sapsf_sections import (
    fill_standard_fields,
    fill_employment_history,
    fill_geographic_mobility,
)

from automation.platforms.sapsf_documents import (
    process_documents,
)

# --------------------------------------------------
# Helpers
# --------------------------------------------------


async def find_visible(locators):
    for locator in locators:
        try:
            visible = []

            for index in range(await locator.count()):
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

        return sum(normalize(section) in body for section in sections) >= 2

    except Exception:
        return False


# --------------------------------------------------
# Login
# --------------------------------------------------


async def attempt_login(page, profile):
    credentials = profile.get(
        "sapsf_account_log_in",
        {},
    )

    if not isinstance(credentials, dict):
        return "INVALID LOGIN CONFIGURATION"

    username = credentials.get("username_or_email")

    password = credentials.get("password")

    password_field = await find_visible(
        [
            page.locator('input[type="password"]'),
        ]
    )

    if password_field is None:
        return "LOGIN NOT REQUIRED OR ALREADY LOGGED IN"

    if not username or not password:
        return "LOGIN REQUIRED - CREDENTIALS MISSING"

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

    try:
        await username_field.fill(
            str(username),
            timeout=5000,
        )

        await password_field.fill(
            str(password),
            timeout=5000,
        )

        sign_in = await find_visible(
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

        if sign_in is None:
            return "LOGIN FIELDS FILLED - BUTTON NOT FOUND"

        await sign_in.click(
            timeout=5000,
        )

        await page.wait_for_timeout(3000)

        remaining = await find_visible(
            [
                page.locator('input[type="password"]'),
            ]
        )

        if remaining is not None:
            return "LOGIN NOT CONFIRMED"

        return "LOGIN COMPLETED - SESSION NEEDS VERIFICATION"

    except Exception as error:
        return "LOGIN FAILED - " f"{type(error).__name__}"


# --------------------------------------------------
# Job-Specific Questions
# --------------------------------------------------


async def fill_job_questions(
    page,
    profile,
    report,
):
    """
    Fill recognized questions.

    Unknown questions are left unanswered.
    """

    containers = page.locator(".RCMFormField.rcmFormQuestionElement")

    count = await containers.count()

    for index in range(count):
        container = containers.nth(index)

        try:
            label = container.locator(".rcmFormQuestionLabel")

            if await label.count() != 1:
                continue

            question = (await label.inner_text()).strip()

            answer = find_question_answer(
                question,
                profile,
            )

            if answer is None:
                report["skipped_questions"].append(question)
                continue

            radio_group = container.locator(".radioGroup")

            if await radio_group.count() == 1:
                success = await fill_radio_group(
                    radio_group,
                    answer,
                )

            else:
                fields = container.locator(
                    "textarea, input, select, " '[role="combobox"]'
                )

                if await fields.count() != 1:
                    success = False

                else:
                    success = await fill_field(
                        page,
                        fields.first,
                        answer,
                    )

            if success:
                report["filled_fields"].append(question)

            else:
                report["attention_fields"].append(question)

        except Exception:
            report["attention_fields"].append(
                f"Question {index + 1}: Processing failed"
            )


# --------------------------------------------------
# Main SAP SuccessFactors Automation
# --------------------------------------------------


async def process_sapsf(page: Page, profile: dict):
    """
    Phase 3:
        Log in.
        Fill supported fields.
        Upload documents.
        Answer recognized questions.
        Report results.

    NEVER SUBMITS THE APPLICATION.
    """

    print("\nSAP SuccessFactors module activated.")

    report = {
        "submission_status": "NOT SUBMITTED",
        "skipped_questions": [],
        "attention_fields": [],
        "filled_fields": [],
        "form_detected": False,
    }

    # ----------------------------------------------
    # Login
    # ----------------------------------------------

    form_detected = await application_form_detected(page)

    if not form_detected:
        login_status = await attempt_login(
            page,
            profile,
        )

        print(f"Login: {login_status}")

        await page.wait_for_timeout(2000)

        form_detected = await application_form_detected(page)

    report["form_detected"] = form_detected

    if not form_detected:
        report["attention_fields"].append("Application form not detected")

        return report

    # ----------------------------------------------
    # Standard Fields
    # ----------------------------------------------

    print("\nCompleting standard fields...")

    await fill_standard_fields(
        page,
        profile,
        report,
    )

    # ----------------------------------------------
    # Employment History
    # ----------------------------------------------

    print("Completing employment history...")

    await fill_employment_history(
        page,
        profile,
        report,
    )

    # ----------------------------------------------
    # Geographic Mobility
    # ----------------------------------------------

    print("Completing geographic mobility...")

    await fill_geographic_mobility(
        page,
        profile,
        report,
    )

    # ----------------------------------------------
    # Job-Specific Questions
    # ----------------------------------------------

    print("Completing recognized questions...")

    await fill_job_questions(
        page,
        profile,
        report,
    )

    # ----------------------------------------------
    # Documents
    # ----------------------------------------------

    print("Processing documents...")

    # Company and position detection will be
    # improved separately when reliable metadata
    # is available.
    await process_documents(
        page,
        profile,
        report,
    )

    # ----------------------------------------------
    # Final Report
    # ----------------------------------------------

    print("\nSAP SUCCESSFACTORS COMPLETION REPORT")
    print("-----------------------------------")

    print(f"Fields verified: " f"{len(report['filled_fields'])}")

    print(f"Questions skipped: " f"{len(report['skipped_questions'])}")

    print(f"Fields needing attention: " f"{len(report['attention_fields'])}")

    if report["skipped_questions"]:
        print("\nSkipped questions:")

        for question in report["skipped_questions"]:
            print(f"- {question}")

    if report["attention_fields"]:
        print("\nNeeds attention:")

        for field in report["attention_fields"]:
            print(f"- {field}")

    print("\nSUBMISSION: NOT ATTEMPTED")

    return report
