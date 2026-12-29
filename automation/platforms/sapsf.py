import re
from datetime import date

from playwright.async_api import Page, expect

from automation.platforms.sapsf_answers import (
    find_standard_answer,
    find_question_answer,
)

from automation.platforms.sapsf_documents import (
    process_documents,
)

TIMEOUT = 15000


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

    return matches[0] if len(matches) == 1 else None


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
            return False

        await username_field.fill(
            str(username),
            timeout=TIMEOUT,
        )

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
        print(
            "Login failed:",
            type(error).__name__,
        )
        return False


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
        print(f"Section {name}: " f"{type(error).__name__}")
        return False


async def fill_text(page, label, value, report):
    if value is None:
        record_skip(
            report,
            label,
            "No stored value",
        )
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
                label,
                "Textbox not uniquely identified",
            )
            return

        await field.fill(
            expected,
            timeout=TIMEOUT,
        )

        await expect(field).to_have_value(
            expected,
            timeout=TIMEOUT,
        )

        record_success(report, label)

    except Exception as error:
        record_failure(
            report,
            label,
            type(error).__name__,
        )


# --------------------------------------------------
# SAP DROPDOWN HANDLING
# --------------------------------------------------

DROPDOWN_ALIASES = {
    "degree": {
        "bachelor of science": "Bachelor of Science - BSc",
        "bachelor of science - bsc": "Bachelor of Science - BSc",
    },
}


def resolve_dropdown_value(label, value):
    """
    Convert known profile values to their
    recorded SAP option labels.

    Never invent an option.
    """

    expected = as_text(value)

    if expected is None:
        return None

    aliases = DROPDOWN_ALIASES.get(
        normalize(label),
        {},
    )

    return aliases.get(
        normalize(expected),
        expected,
    )


async def get_dropdown_control(page, label):
    """
    SAP uses both button and combobox controls.
    """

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
    """
    SAP Codegen HTML:

    <li role="option">
        <a role="menuitem" title="Canada">
            Canada
        </a>
    </li>

    Only inspect options currently visible.
    """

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
        record_skip(
            report,
            label,
            "No stored value",
        )
        return

    expected = resolve_dropdown_value(
        label,
        value,
    )

    print(f"\nDROPDOWN: {label}")
    print(f"  Profile value: {as_text(value)}")
    print(f"  SAP target: {expected}")

    try:
        field = await get_dropdown_control(
            page,
            label,
        )

        if field is None:
            record_failure(
                report,
                label,
                "Dropdown control not identified",
            )
            return

        # Always open the dropdown, even when
        # it already contains a value.
        await field.click(timeout=TIMEOUT)

        # The HTML confirms SAP uses menuitem
        # elements inside role=option elements.
        target = page.locator('li[role="option"] a[role="menuitem"][title]').filter(
            has_text=re.compile(
                rf"^\s*{re.escape(expected)}\s*$",
                re.IGNORECASE,
            )
        )

        # Wait for the expected option to appear.
        try:
            await target.first.wait_for(
                state="visible",
                timeout=TIMEOUT,
            )

        except Exception:
            options = await get_visible_dropdown_options(page)

            available = [item["title"] for item in options]

            print(f"  Available options: {available}")

            record_failure(
                report,
                label,
                f"Option '{expected}' not found",
            )
            return

        # Match by the recorded title attribute,
        # not by the parent option's accessible name.
        options = await get_visible_dropdown_options(page)

        matches = [
            item for item in options if normalize(item["title"]) == normalize(expected)
        ]

        if len(matches) != 1:
            print(
                "  Matching options:",
                len(matches),
            )

            record_failure(
                report,
                label,
                "Option not uniquely identified",
            )
            return

        option = matches[0]["locator"]

        await option.click(timeout=TIMEOUT)

        # Read the field after selection.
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

        verified = any(normalize(item) == normalize(expected) for item in actual)

        if verified:
            record_success(report, label)
            return

        # Some SAP controls retain the selected
        # option through aria-selected.
        selected = page.locator(
            'li[role="option"][aria-selected="true"] ' 'a[role="menuitem"][title]'
        )

        selected_titles = await selected.evaluate_all("""elements => elements.map(
                element => element.getAttribute("title")
            )""")

        if any(normalize(title) == normalize(expected) for title in selected_titles):
            record_success(report, label)
            return

        print(f"  Field values after click: {actual}")
        print(f"  Selected option titles: {selected_titles}")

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


# --------------------------------------------------
# PROFILE INFORMATION
# --------------------------------------------------


async def fill_standard_fields(page, profile, report):
    print("\nPROFILE INFORMATION")

    if not await open_section(
        page,
        "Profile Information",
    ):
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
            find_standard_answer(
                label,
                profile,
            ),
            report,
        )

    for label in [
        "Country of Residence",
        "Province/State",
    ]:
        await select_dropdown(
            page,
            label,
            find_standard_answer(
                label,
                profile,
            ),
            report,
        )


# --------------------------------------------------
# FORMAL EDUCATION
# --------------------------------------------------


async def fill_education(page, profile, report):
    print("\nFORMAL EDUCATION")

    if not await open_section(
        page,
        "Formal Education",
    ):
        record_failure(
            report,
            "Formal Education",
            "Section not expanded",
        )
        return

    await fill_text(
        page,
        "School",
        find_standard_answer(
            "School",
            profile,
        ),
        report,
    )

    for label in [
        "Major",
        "Degree",
    ]:
        await select_dropdown(
            page,
            label,
            find_standard_answer(
                label,
                profile,
            ),
            report,
        )


# --------------------------------------------------
# EMPLOYMENT HISTORY
# --------------------------------------------------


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
        return False

    fields = page.get_by_role(
        "textbox",
        name=re.compile(
            r"^Company Name$",
            re.IGNORECASE,
        ),
    )

    before = await fields.count()

    await button.click(timeout=TIMEOUT)

    try:
        await expect(fields).to_have_count(
            before + 1,
            timeout=TIMEOUT,
        )

        return True

    except Exception:
        return False


async def fill_employment_date(
    page,
    label,
    index,
    value,
    report,
):
    name = f"Employment {index + 1}: {label}"

    if value is None:
        record_skip(
            report,
            name,
            "No stored date",
        )
        return

    try:
        parsed = date.fromisoformat(str(value))

        expected = parsed.isoformat()

    except ValueError:
        record_failure(
            report,
            name,
            "Invalid ISO date",
        )
        return

    try:
        fields = page.get_by_role(
            "textbox",
            name=label,
            exact=True,
        )

        if await fields.count() <= index:
            record_skip(
                report,
                name,
                "Date input not identified",
            )
            return

        field = fields.nth(index)

        input_type = await field.get_attribute("type")

        if input_type == "date":
            await field.fill(
                expected,
                timeout=TIMEOUT,
            )

            await expect(field).to_have_value(
                expected,
                timeout=TIMEOUT,
            )

            record_success(report, name)
            return

        record_skip(
            report,
            name,
            "SAP calendar requires month/year navigation",
        )

    except Exception as error:
        record_failure(
            report,
            name,
            type(error).__name__,
        )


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
            "Section not expanded",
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
            if not await add_employment_record(page):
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
                "Invalid record",
            )
            continue

        for label, key in [
            ("Company Name", "company"),
            ("Title", "job_title"),
        ]:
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
                    timeout=TIMEOUT,
                )

                await expect(field).to_have_value(
                    as_text(value),
                    timeout=TIMEOUT,
                )

                record_success(report, name)

            except Exception as error:
                record_failure(
                    report,
                    name,
                    type(error).__name__,
                )

        for label, key in [
            ("From Date", "start_date"),
            ("End Date", "end_date"),
        ]:
            await fill_employment_date(
                page,
                label,
                index,
                job.get(key),
                report,
            )


# --------------------------------------------------
# GEOGRAPHIC MOBILITY
# --------------------------------------------------


async def fill_geographic_mobility(
    page,
    profile,
    report,
):
    print("\nGEOGRAPHIC MOBILITY")

    if not await open_section(
        page,
        "Geographic Mobility",
    ):
        record_failure(
            report,
            "Geographic Mobility",
            "Section not expanded",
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


# --------------------------------------------------
# JOB-SPECIFIC QUESTIONS
# --------------------------------------------------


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
                await textbox.fill(
                    as_text(answer),
                    timeout=TIMEOUT,
                )

                await expect(textbox).to_have_value(
                    as_text(answer),
                    timeout=TIMEOUT,
                )

                record_success(
                    report,
                    question,
                )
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

                record_success(
                    report,
                    question,
                )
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


# --------------------------------------------------
# MAIN SAP PROCESSOR
# --------------------------------------------------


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

    # Preserve the working document-first order.
    await process_documents(
        page,
        profile,
        report,
    )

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

    print("\n" + "=" * 50)
    print("SAP COMPLETION SUMMARY")
    print("=" * 50)

    print(f"Verified: {len(report['filled_fields'])}")
    print(f"Needs attention: {len(report['attention_fields'])}")
    print(f"Skipped: {len(report['skipped_questions'])}")

    print("SUBMISSION: NOT ATTEMPTED")

    return report
