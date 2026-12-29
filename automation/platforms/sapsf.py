import asyncio
import re
from pathlib import Path

from playwright.async_api import Page, expect

from automation.platforms.sapsf_answers import (
    find_standard_answer,
    find_question_answer,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def normalize(value):
    return (
        re.sub(
            r"\s+",
            " ",
            str(value or ""),
        )
        .strip()
        .lower()
    )


def as_text(value):
    if value is None:
        return None

    if isinstance(value, bool):
        return "Yes" if value else "No"

    return str(value)


def record_success(report, name):
    report["filled_fields"].append(name)
    print(f"  PASS: {name}")


def record_failure(report, name, reason):
    report["attention_fields"].append(f"{name}: {reason}")
    print(f"  FAIL: {name}: {reason}")


def record_skip(report, name, reason):
    report["skipped_questions"].append(f"{name}: {reason}")
    print(f"  SKIP: {name}: {reason}")


async def unique_visible(locator):
    matches = []

    for index in range(await locator.count()):
        item = locator.nth(index)

        if await item.is_visible():
            matches.append(item)

    if len(matches) == 1:
        return matches[0]

    return None


async def application_form_detected(page):
    try:
        return (
            await page.get_by_role(
                "button",
                name="Profile Information",
                exact=True,
            ).count()
        ) == 1

    except Exception:
        return False


async def attempt_login(page, profile):
    credentials = profile.get(
        "sapsf_account_log_in",
        {},
    )

    if not isinstance(credentials, dict):
        return False

    username = credentials.get("username_or_email")
    password = credentials.get("password")

    password_field = await unique_visible(page.locator('input[type="password"]'))

    if password_field is None:
        return True

    if not username or not password:
        print("Login credentials unavailable.")
        return False

    try:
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
            print("Username field unavailable.")
            return False

        await username_field.fill(
            str(username),
            timeout=5000,
        )

        await password_field.fill(
            str(password),
            timeout=5000,
        )

        await page.get_by_role(
            "button",
            name="Sign In",
            exact=True,
        ).click(timeout=5000)

        await page.get_by_role(
            "button",
            name="Profile Information",
            exact=True,
        ).wait_for(
            state="visible",
            timeout=15000,
        )

        return True

    except Exception as error:
        print(
            "Login failed:",
            type(error).__name__,
        )
        return False


async def open_section(page, name):
    """
    Uses the section button identified by Codegen.
    """

    button = page.get_by_role(
        "button",
        name=name,
        exact=True,
    )

    if await button.count() != 1:
        return False

    try:
        expanded = await button.get_attribute("aria-expanded")

        if expanded == "true":
            return True

        await button.click(timeout=5000)

        await expect(button).to_have_attribute(
            "aria-expanded",
            "true",
            timeout=5000,
        )

        return True

    except Exception as error:
        print(
            f"Section {name}:",
            type(error).__name__,
        )
        return False


async def fill_text(page, label, value, report, prefix=""):
    name = f"{prefix}{label}"

    if value is None:
        record_skip(report, name, "No stored value")
        return

    expected = as_text(value)

    try:
        field = await unique_visible(
            page.get_by_role(
                "textbox",
                name=label,
                exact=True,
            )
        )

        if field is None:
            record_failure(
                report,
                name,
                "Visible textbox not uniquely identified",
            )
            return

        await field.fill(
            expected,
            timeout=5000,
        )

        await expect(field).to_have_value(
            expected,
            timeout=5000,
        )

        record_success(report, name)

    except Exception as error:
        record_failure(
            report,
            name,
            type(error).__name__,
        )


async def select_dropdown(
    page,
    label,
    value,
    report,
    prefix="",
):
    """
    Uses the exact Codegen pattern:

    Click the accessible control.
    Select an accessible option.
    Verify the displayed selection.
    """

    name = f"{prefix}{label}"

    if value is None:
        record_skip(report, name, "No stored value")
        return

    expected = as_text(value)

    try:
        controls = [
            page.get_by_role(
                "combobox",
                name=label,
                exact=True,
            ),
            page.get_by_role(
                "button",
                name=label,
                exact=True,
            ),
        ]

        field = None

        for locator in controls:
            field = await unique_visible(locator)

            if field is not None:
                break

        if field is None:
            record_failure(
                report,
                name,
                "Accessible dropdown not identified",
            )
            return

        await field.click(timeout=5000)

        option = await unique_visible(
            page.get_by_role(
                "option",
                name=expected,
                exact=True,
            )
        )

        if option is None:
            record_failure(
                report,
                name,
                f"Option '{expected}' not available",
            )
            return

        await option.click(timeout=5000)

        # Verify the resulting accessible control state.
        actual = await field.evaluate("""element => {
                if ("value" in element) {
                    return String(element.value || "");
                }

                return (
                    element.innerText ||
                    element.getAttribute("aria-label") ||
                    ""
                ).trim();
            }""")

        if normalize(actual) == normalize(expected):
            record_success(report, name)
        else:
            record_failure(
                report,
                name,
                "Selected option not verified",
            )

    except Exception as error:
        record_failure(
            report,
            name,
            type(error).__name__,
        )


async def fill_standard_fields(page, profile, report):
    print("\nPROFILE INFORMATION")

    if not await open_section(
        page,
        "Profile Information",
    ):
        record_failure(
            report,
            "Profile Information",
            "Section did not expand",
        )
        return

    text_fields = [
        "Legal First Name",
        "Legal Middle Name",
        "Legal Last Name",
        "Preferred First Name",
        "Email Address",
        "Primary Phone",
        "Alternative Phone",
        "Address line 1",
        "Address line 2",
        "City",
        "Postal Zip Code",
    ]

    for label in text_fields:
        value = find_standard_answer(
            label,
            profile,
        )

        await fill_text(
            page,
            label,
            value,
            report,
        )

    for label in [
        "Country of Residence",
        "Province/State",
    ]:
        value = find_standard_answer(
            label,
            profile,
        )

        await select_dropdown(
            page,
            label,
            value,
            report,
        )


async def fill_education(page, profile, report):
    print("\nFORMAL EDUCATION")

    if not await open_section(
        page,
        "Formal Education",
    ):
        record_failure(
            report,
            "Formal Education",
            "Section did not expand",
        )
        return

    school = find_standard_answer(
        "School",
        profile,
    )

    await fill_text(
        page,
        "School",
        school,
        report,
    )

    for label in ["Major", "Degree"]:
        value = find_standard_answer(
            label,
            profile,
        )

        await select_dropdown(
            page,
            label,
            value,
            report,
        )


async def add_employment_record(page):
    """
    Uses the actual accessible name recorded by Codegen.

    The leading icon is matched flexibly.
    """

    button = await unique_visible(
        page.get_by_role(
            "button",
            name=re.compile(
                r"Add External Work Experience$",
                re.IGNORECASE,
            ),
        )
    )

    if button is None:
        return False

    before = await page.get_by_role(
        "textbox",
        name=re.compile(
            r"^Company Name$",
            re.IGNORECASE,
        ),
    ).count()

    await button.click(timeout=5000)

    try:
        await expect(
            page.get_by_role(
                "textbox",
                name=re.compile(
                    r"^Company Name$",
                    re.IGNORECASE,
                ),
            )
        ).to_have_count(
            before + 1,
            timeout=5000,
        )

        return True

    except Exception:
        return False


async def fill_employment_history(page, profile, report):
    print("\nEMPLOYMENT HISTORY")

    jobs = profile.get(
        "employment_history",
        [],
    )

    if not isinstance(jobs, list) or not jobs:
        return

    if not await open_section(
        page,
        "External Work Experience",
    ):
        record_failure(
            report,
            "Employment History",
            "Section did not expand",
        )
        return

    company_fields = page.get_by_role(
        "textbox",
        name=re.compile(
            r"^Company Name$",
            re.IGNORECASE,
        ),
    )

    existing = await company_fields.count()

    while existing < len(jobs):
        try:
            added = await add_employment_record(page)

            if not added:
                record_failure(
                    report,
                    "Employment Add",
                    "New record not verified",
                )
                break

            existing = await company_fields.count()

            record_success(
                report,
                f"Employment record {existing} created",
            )

        except Exception as error:
            record_failure(
                report,
                "Employment Add",
                type(error).__name__,
            )
            break

    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            record_failure(
                report,
                f"Employment {index + 1}",
                "Invalid profile record",
            )
            continue

        mapping = [
            ("Company Name", "company"),
            ("Title", "job_title"),
        ]

        for label, key in mapping:
            name = f"Employment {index + 1}: {label}"
            value = job.get(key)

            if value is None:
                record_skip(
                    report,
                    name,
                    "No stored value",
                )
                continue

            try:
                fields = page.get_by_role(
                    "textbox",
                    name=label,
                    exact=True,
                )

                if await fields.count() <= index:
                    record_failure(
                        report,
                        name,
                        "Record field unavailable",
                    )
                    continue

                field = fields.nth(index)

                await field.fill(
                    as_text(value),
                    timeout=5000,
                )

                await expect(field).to_have_value(
                    as_text(value),
                    timeout=5000,
                )

                record_success(report, name)

            except Exception as error:
                record_failure(
                    report,
                    name,
                    type(error).__name__,
                )

        # Codegen demonstrated calendar selection,
        # but not arbitrary date navigation.
        # Do not invent dates or claim success.
        for label, key in [
            ("From Date", "start_date"),
            ("End Date", "end_date"),
        ]:
            if job.get(key) is not None:
                record_skip(
                    report,
                    f"Employment {index + 1}: {label}",
                    "Calendar interaction not yet generalized",
                )


async def fill_geographic_mobility(page, profile, report):
    print("\nGEOGRAPHIC MOBILITY")

    if not await open_section(
        page,
        "Geographic Mobility",
    ):
        record_failure(
            report,
            "Geographic Mobility",
            "Section did not expand",
        )
        return

    conditions = profile.get(
        "work_conditions",
        {},
    )

    if isinstance(conditions, list):
        conditions = conditions[0] if conditions else {}

    if not isinstance(conditions, dict):
        return

    value = conditions.get("willing_to_relocate")

    if value is None:
        record_skip(
            report,
            "Willing to Relocate",
            "No stored value",
        )
        return

    field = await unique_visible(
        page.get_by_role(
            "combobox",
            name="Willing to Relocate",
            exact=True,
        )
    )

    if field is None:
        try:
            add_button = await unique_visible(
                page.get_by_role(
                    "button",
                    name=re.compile(
                        r"Add Geographic Mobility$",
                        re.IGNORECASE,
                    ),
                )
            )

            if add_button is None:
                record_failure(
                    report,
                    "Geographic Mobility",
                    "Add button unavailable",
                )
                return

            await add_button.click(timeout=5000)

        except Exception as error:
            record_failure(
                report,
                "Geographic Mobility",
                type(error).__name__,
            )
            return

    await select_dropdown(
        page,
        "Willing to Relocate",
        value,
        report,
    )


def resolve_document(value):
    if not value:
        return None

    path = Path(value)

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    path = path.resolve()

    return path if path.is_file() else None


async def upload_document(page, path, report, name):
    """
    Uses the Codegen-recorded file-input interaction.
    """

    if path is None:
        record_failure(
            report,
            name,
            "Document not found",
        )
        return

    try:
        if name == "Cover Letter":
            cover_button = await unique_visible(
                page.get_by_role(
                    "button",
                    name=re.compile(
                        r"Cover Letter.*Attach a Cover",
                        re.IGNORECASE,
                    ),
                )
            )

            if cover_button is None:
                record_failure(
                    report,
                    name,
                    "Cover letter attachment button unavailable",
                )
                return

            await cover_button.click(timeout=5000)

        upload = await unique_visible(
            page.get_by_role(
                "button",
                name="Upload from Device",
                exact=True,
            )
        )

        if upload is None:
            record_failure(
                report,
                name,
                "Upload from Device unavailable",
            )
            return

        await upload.set_input_files(
            str(path),
            timeout=5000,
        )

        filename = page.get_by_text(
            path.name,
            exact=False,
        )

        try:
            await filename.first.wait_for(
                state="visible",
                timeout=5000,
            )

            record_success(report, name)

        except Exception:
            record_failure(
                report,
                name,
                "Attachment not confirmed",
            )

    except Exception as error:
        record_failure(
            report,
            name,
            type(error).__name__,
        )


async def process_documents(page, profile, report):
    print("\nDOCUMENTS")

    documents = profile.get(
        "documents",
        {},
    )

    if not isinstance(documents, dict):
        record_failure(
            report,
            "Documents",
            "Invalid document configuration",
        )
        return

    resume = resolve_document(documents.get("resume"))

    if resume is not None:
        await upload_document(
            page,
            resume,
            report,
            "Resume/CV",
        )

    else:
        record_failure(
            report,
            "Resume/CV",
            "Resume file unavailable",
        )

    # Company and position extraction is not yet
    # verified. Do not generate a letter with
    # guessed placeholders.
    if documents.get("cover_letter"):
        record_skip(
            report,
            "Cover Letter",
            "Company and position extraction not verified",
        )


async def fill_job_questions(page, profile, report):
    print("\nJOB-SPECIFIC QUESTIONS")

    if not await open_section(
        page,
        "Job-Specific Information",
    ):
        record_failure(
            report,
            "Job-Specific Information",
            "Section did not expand",
        )
        return

    containers = page.locator(".RCMFormField.rcmFormQuestionElement")

    for index in range(await containers.count()):
        container = containers.nth(index)

        label = container.locator(".rcmFormQuestionLabel")

        if await label.count() != 1:
            continue

        question = (await label.inner_text()).strip()

        answer = find_question_answer(
            question,
            profile,
        )

        if answer is None:
            record_skip(
                report,
                question,
                "No verified answer",
            )
            continue

        try:
            textbox = await unique_visible(container.get_by_role("textbox"))

            if textbox is not None:
                await textbox.fill(
                    as_text(answer),
                    timeout=5000,
                )

                await expect(textbox).to_have_value(
                    as_text(answer),
                    timeout=5000,
                )

                record_success(report, question)
                continue

            option = await unique_visible(
                container.get_by_role(
                    "radio",
                    name=as_text(answer),
                    exact=True,
                )
            )

            if option is not None:
                await option.check(timeout=5000)

                await expect(option).to_be_checked(
                    timeout=5000,
                )

                record_success(report, question)
                continue

            record_failure(
                report,
                question,
                "Answer control not identified",
            )

        except Exception as error:
            record_failure(
                report,
                question,
                type(error).__name__,
            )


async def process_sapsf(page: Page, profile: dict):
    """
    SAP SuccessFactors automation using
    recorded accessibility interactions.

    NEVER submits an application.
    """

    print("\nSAP SUCCESSFACTORS AUTOMATION")

    report = {
        "submission_status": "NOT SUBMITTED",
        "form_detected": False,
        "filled_fields": [],
        "attention_fields": [],
        "skipped_questions": [],
    }

    detected = await application_form_detected(page)

    if not detected:
        logged_in = await attempt_login(
            page,
            profile,
        )

        if not logged_in:
            record_failure(
                report,
                "Login",
                "Login unsuccessful",
            )
            return report

        detected = await application_form_detected(page)

    report["form_detected"] = detected

    if not detected:
        record_failure(
            report,
            "Application",
            "Form not detected",
        )
        return report

    await fill_standard_fields(
        page,
        profile,
        report,
    )

    await fill_education(
        page,
        profile,
        report,
    )

    await fill_employment_history(
        page,
        profile,
        report,
    )

    await fill_geographic_mobility(
        page,
        profile,
        report,
    )

    await fill_job_questions(
        page,
        profile,
        report,
    )

    await process_documents(
        page,
        profile,
        report,
    )

    print("\n" + "=" * 50)
    print("SAP COMPLETION SUMMARY")
    print("=" * 50)

    print(f"Verified: {len(report['filled_fields'])}")

    print(f"Needs attention: {len(report['attention_fields'])}")

    print(f"Skipped: {len(report['skipped_questions'])}")

    print("SUBMISSION: NOT ATTEMPTED")

    return report
