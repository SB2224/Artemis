import re
from datetime import date, datetime

from playwright.async_api import Page, expect

from automation.platforms.application_answers import (
    find_standard_answer,
    find_question_answer,
)

from automation.platforms.application_documents import (
    process_documents,
)

TIMEOUT = 15000


# ==================================================
# GENERAL UTILITIES
# ==================================================


def normalize(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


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

    return matches[0] if len(matches) == 1 else None


async def fill_verified(field, value):
    expected = as_text(value)

    await field.fill(expected, timeout=TIMEOUT)

    await expect(field).to_have_value(
        expected,
        timeout=TIMEOUT,
    )


# ==================================================
# APPLICATION DETECTION AND LOGIN
# ==================================================


async def application_form_detected(page):
    try:
        return (
            await page.get_by_role(
                "button",
                name="Profile Information",
                exact=True,
            ).count()
            == 1
        )
    except Exception:
        return False


async def attempt_login(page, profile):
    credentials = profile.get("sapsf_account_log_in", {})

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
            return False

        await fill_verified(username_field, username)

        await password_field.fill(
            str(password),
            timeout=TIMEOUT,
        )

        await page.get_by_role(
            "button",
            name="Sign In",
            exact=True,
        ).click(timeout=TIMEOUT)

        await page.get_by_role(
            "button",
            name="Profile Information",
            exact=True,
        ).wait_for(
            state="visible",
            timeout=TIMEOUT,
        )

        return True

    except Exception as error:
        print("Login failed:", type(error).__name__)
        return False


# ==================================================
# SECTION HANDLING
# ==================================================


async def open_section(page, name):
    button = page.get_by_role(
        "button",
        name=name,
        exact=True,
    )

    if await button.count() != 1:
        return False

    try:
        if await button.get_attribute("aria-expanded") == "true":
            return True

        await button.click(timeout=TIMEOUT)

        await expect(button).to_have_attribute(
            "aria-expanded",
            "true",
            timeout=TIMEOUT,
        )

        return True

    except Exception as error:
        print(f"Section {name}: {type(error).__name__}")
        return False


# ==================================================
# TEXT FIELDS
# ==================================================


async def fill_text(page, label, value, report):
    if value is None:
        record_skip(report, label, "No stored value")
        return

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
                label,
                "Textbox not uniquely identified",
            )
            return

        await fill_verified(field, value)
        record_success(report, label)

    except Exception as error:
        record_failure(
            report,
            label,
            type(error).__name__,
        )


# ==================================================
# DROPDOWNS
# ==================================================

DROPDOWN_ALIASES = {
    "degree": {
        "bachelor of science": "Bachelor of Science - BSc",
        "bachelor of science - bsc": "Bachelor of Science - BSc",
    },
}


def resolve_dropdown_value(label, value):
    expected = as_text(value)

    if expected is None:
        return None

    return DROPDOWN_ALIASES.get(
        normalize(label),
        {},
    ).get(
        normalize(expected),
        expected,
    )


async def get_dropdown_control(page, label):
    for locator in [
        page.get_by_role(
            "button",
            name=label,
            exact=True,
        ),
        page.get_by_role(
            "combobox",
            name=label,
            exact=True,
        ),
    ]:
        field = await unique_visible(locator)

        if field is not None:
            return field

    return None


async def get_visible_dropdown_options(page):
    locator = page.locator('li[role="option"] a[role="menuitem"][title]')

    options = []

    for index in range(await locator.count()):
        item = locator.nth(index)

        if not await item.is_visible():
            continue

        title = await item.get_attribute("title")

        if title:
            options.append(
                {
                    "title": title.strip(),
                    "locator": item,
                }
            )

    return options


async def select_dropdown(page, label, value, report):
    if value is None:
        record_skip(report, label, "No stored value")
        return

    expected = resolve_dropdown_value(label, value)

    print(f"\nDROPDOWN: {label}")
    print(f"  Profile value: {as_text(value)}")
    print(f"  SAP target: {expected}")

    try:
        field = await get_dropdown_control(page, label)

        if field is None:
            record_failure(
                report,
                label,
                "Dropdown control not identified",
            )
            return

        await field.click(timeout=TIMEOUT)

        target = page.locator('li[role="option"] a[role="menuitem"][title]').filter(
            has_text=re.compile(
                rf"^\s*{re.escape(expected)}\s*$",
                re.IGNORECASE,
            )
        )

        try:
            await target.first.wait_for(
                state="visible",
                timeout=TIMEOUT,
            )

        except Exception:
            options = await get_visible_dropdown_options(page)

            print(
                "  Available options:",
                [item["title"] for item in options],
            )

            record_failure(
                report,
                label,
                f"Option '{expected}' not found",
            )
            return

        options = await get_visible_dropdown_options(page)

        matches = [
            item for item in options if normalize(item["title"]) == normalize(expected)
        ]

        if len(matches) != 1:
            record_failure(
                report,
                label,
                "Option not uniquely identified",
            )
            return

        await matches[0]["locator"].click(timeout=TIMEOUT)

        actual = await field.evaluate("""element => {
                const values = [];

                if ("value" in element && element.value) {
                    values.push(String(element.value));
                }

                const ariaValue = element.getAttribute(
                    "aria-valuetext"
                );

                if (ariaValue) {
                    values.push(ariaValue);
                }

                if (element.innerText) {
                    values.push(element.innerText.trim());
                }

                return values;
            }""")

        if any(normalize(item) == normalize(expected) for item in actual):
            record_success(report, label)
            return

        selected = page.locator(
            'li[role="option"][aria-selected="true"] ' 'a[role="menuitem"][title]'
        )

        selected_titles = await selected.evaluate_all("""elements => elements.map(
                element => element.getAttribute("title")
            )""")

        if any(normalize(title) == normalize(expected) for title in selected_titles):
            record_success(report, label)
            return

        record_failure(
            report,
            label,
            "Option clicked but selection not verified",
        )

    except Exception as error:
        record_failure(
            report,
            label,
            f"{type(error).__name__}: {error}",
        )


# ==================================================
# PROFILE INFORMATION
# ==================================================


async def fill_standard_fields(page, profile, report):
    print("\nPROFILE INFORMATION")

    if not await open_section(page, "Profile Information"):
        record_failure(
            report,
            "Profile Information",
            "Section not expanded",
        )
        return

    for label in [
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
    ]:
        await fill_text(
            page,
            label,
            find_standard_answer(label, profile),
            report,
        )

    for label in [
        "Country of Residence",
        "Province/State",
    ]:
        await select_dropdown(
            page,
            label,
            find_standard_answer(label, profile),
            report,
        )


# ==================================================
# DATE HANDLING
# ==================================================


def parse_profile_date(value):
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    text = str(value).strip()

    for date_format in [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%d/%m/%Y",
    ]:
        try:
            return datetime.strptime(
                text,
                date_format,
            ).date()
        except ValueError:
            continue

    return None


async def fill_date_field(field, value, name, report, page=None):
    target_date = parse_profile_date(value)

    if target_date is None:
        record_failure(
            report,
            name,
            f"Invalid date: {value!r}",
        )
        return False

    expected = target_date.strftime("%d/%m/%Y")

    try:
        await field.click(timeout=TIMEOUT)

        await field.fill(
            expected,
            timeout=TIMEOUT,
        )

        # Commit the date by moving focus away.
        if page is not None:
            await page.locator("#rmkContent").click(
                timeout=TIMEOUT,
            )
        else:
            await field.press(
                "Tab",
                timeout=TIMEOUT,
            )

        await expect(field).to_have_value(
            expected,
            timeout=TIMEOUT,
        )

        record_success(report, name)
        return True

    except Exception as error:
        record_failure(
            report,
            name,
            f"{type(error).__name__}: {error}",
        )
        return False


def get_education_record(profile):
    for key in ["education", "education_history"]:
        value = profile.get(key)

        if isinstance(value, dict):
            return value

        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    return item

    return {}


def get_education_date(profile, label):
    education = get_education_record(profile)

    keys = (
        ["start_date", "from_date"] if label == "From Date" else ["end_date", "to_date"]
    )

    for key in keys:
        value = education.get(key)

        if value is not None:
            return value

    return None


async def fill_education_date(page, label, value, report):
    name = f"Education: {label}"

    if value is None:
        record_failure(
            report,
            name,
            "Education date missing from profile",
        )
        return False

    education_group = page.get_by_role(
        "group",
        name="Formal Education",
    )

    field = education_group.get_by_role(
        "textbox",
        name=label,
        exact=True,
    )

    count = await field.count()

    if count != 1:
        record_failure(
            report,
            name,
            f"Expected one field, found {count}",
        )
        return False

    return await fill_date_field(
        field,
        value,
        name,
        report,
        page=page,
    )


async def fill_employment_date(
    page,
    label,
    index,
    value,
    report,
):
    name = f"Employment {index + 1}: {label}"

    fields = page.get_by_role(
        "textbox",
        name=label,
        exact=True,
    )

    if await fields.count() <= index:
        record_failure(
            report,
            name,
            "Date field not found",
        )
        return False

    field = fields.nth(index)

    return await fill_date_field(
        field,
        value,
        name,
        report,
    )


# ==================================================
# FORMAL EDUCATION
# ==================================================


async def fill_education(page, profile, report):
    print("\nFORMAL EDUCATION")

    if not await open_section(page, "Formal Education"):
        record_failure(
            report,
            "Formal Education",
            "Section not expanded",
        )
        return

    await fill_text(
        page,
        "School",
        find_standard_answer("School", profile),
        report,
    )

    for label in ["Major", "Degree"]:
        await select_dropdown(
            page,
            label,
            find_standard_answer(label, profile),
            report,
        )

    for label in ["From Date", "End Date"]:
        value = get_education_date(profile, label)

        await fill_education_date(
            page,
            label,
            value,
            report,
        )


# ==================================================
# EMPLOYMENT HISTORY
# ==================================================


async def add_employment_record(page):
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
        return None

    fields = page.get_by_role(
        "textbox",
        name="Company Name",
        exact=True,
    )

    before = await fields.count()

    await button.click(timeout=TIMEOUT)

    await expect(fields).to_have_count(
        before + 1,
        timeout=TIMEOUT,
    )

    return before


async def fill_employment_history(page, profile, report):
    print("\nEMPLOYMENT HISTORY")

    jobs = profile.get("employment_history", [])

    if not isinstance(jobs, list) or not jobs:
        record_skip(
            report,
            "Employment History",
            "No employment records available",
        )
        return

    # Validate profile before changing existing records.
    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            record_failure(
                report,
                "Employment History",
                f"Invalid record {index + 1}",
            )
            return

        for key in [
            "company",
            "job_title",
            "start_date",
            "end_date",
        ]:
            if not job.get(key):
                record_failure(
                    report,
                    "Employment History",
                    f"Record {index + 1} missing {key}",
                )
                return

        for key in ["start_date", "end_date"]:
            if parse_profile_date(job[key]) is None:
                record_failure(
                    report,
                    "Employment History",
                    f"Record {index + 1} has invalid {key}",
                )
                return

    if not await open_section(
        page,
        "External Work Experience",
    ):
        record_failure(
            report,
            "Employment History",
            "Section not expanded",
        )
        return

    company_fields = page.get_by_role(
        "textbox",
        name="Company Name",
        exact=True,
    )

    delete_buttons = page.locator('div[role="button"][title="Delete Row"]').filter(
        has=page.locator(
            ".hiddenAriaContent" '[aria-label="External Work Experience "]'
        )
    )

    print("\nREMOVING EXISTING EMPLOYMENT")

    while await company_fields.count() > 0:
        before = await company_fields.count()

        if await delete_buttons.count() != before:
            record_failure(
                report,
                "Employment Delete",
                "Delete buttons do not match employment records",
            )
            return

        try:
            await delete_buttons.last.click(
                timeout=TIMEOUT,
            )

            await expect(company_fields).to_have_count(
                before - 1,
                timeout=TIMEOUT,
            )

            print(f"Removed employment record {before}")

        except Exception as error:
            record_failure(
                report,
                "Employment Delete",
                f"{type(error).__name__}: {error}",
            )
            return

    print("Existing employment records removed.")

    for job_number, job in enumerate(jobs, start=1):
        print(f"\nCREATING EMPLOYMENT {job_number}")

        try:
            index = await add_employment_record(page)

            if index is None:
                record_failure(
                    report,
                    f"Employment {job_number}",
                    "Unable to create new record",
                )
                continue

            for label, key in [
                ("Company Name", "company"),
                ("Title", "job_title"),
            ]:
                field = page.get_by_role(
                    "textbox",
                    name=label,
                    exact=True,
                ).nth(index)

                await fill_verified(field, job[key])

                record_success(
                    report,
                    f"Employment {job_number}: {label}",
                )

            for label, key in [
                ("From Date", "start_date"),
                ("End Date", "end_date"),
            ]:
                await fill_employment_date(
                    page,
                    label,
                    index,
                    job[key],
                    report,
                )

            print(f"Employment {job_number} processed.")

        except Exception as error:
            record_failure(
                report,
                f"Employment {job_number}",
                f"{type(error).__name__}: {error}",
            )


# ==================================================
# GEOGRAPHIC MOBILITY
# ==================================================


async def fill_geographic_mobility(page, profile, report):
    print("\nGEOGRAPHIC MOBILITY")

    if not await open_section(page, "Geographic Mobility"):
        record_failure(
            report,
            "Geographic Mobility",
            "Section not expanded",
        )
        return

    conditions = profile.get("work_conditions", {})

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
            button = await unique_visible(
                page.get_by_role(
                    "button",
                    name=re.compile(
                        r"Add Geographic Mobility$",
                        re.IGNORECASE,
                    ),
                )
            )

            if button is None:
                record_failure(
                    report,
                    "Geographic Mobility",
                    "Add button unavailable",
                )
                return

            await button.click(timeout=TIMEOUT)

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


# ==================================================
# JOB-SPECIFIC QUESTIONS
# ==================================================


async def fill_job_questions(page, profile, report):
    print("\nJOB-SPECIFIC QUESTIONS")

    if not await open_section(
        page,
        "Job-Specific Information",
    ):
        record_failure(
            report,
            "Job-Specific Information",
            "Section not expanded",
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
                await fill_verified(textbox, answer)
                record_success(report, question)
                continue

            radio = await unique_visible(
                container.get_by_role(
                    "radio",
                    name=as_text(answer),
                    exact=True,
                )
            )

            if radio is not None:
                await radio.check(timeout=TIMEOUT)

                await expect(radio).to_be_checked(
                    timeout=TIMEOUT,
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


# ==================================================
# MAIN SAP PROCESSOR
# ==================================================


async def process_sapsf(page: Page, profile: dict):
    """
    SAP SuccessFactors automation.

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
        if not await attempt_login(page, profile):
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

    await process_documents(page, profile, report)

    await fill_standard_fields(page, profile, report)

    await fill_education(page, profile, report)

    await fill_employment_history(page, profile, report)

    await fill_geographic_mobility(page, profile, report)

    await fill_job_questions(page, profile, report)

    print("\n" + "=" * 50)
    print("SAP COMPLETION SUMMARY")
    print("=" * 50)

    print(f"Verified: {len(report['filled_fields'])}")
    print(f"Needs attention: {len(report['attention_fields'])}")
    print(f"Skipped: {len(report['skipped_questions'])}")

    print("SUBMISSION: NOT ATTEMPTED")

    return report
