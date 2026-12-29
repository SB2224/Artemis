import re

from automation.platforms.sapsf_answers import (
    find_standard_answer,
)

from automation.platforms.sapsf_fields import (
    locate_field,
    fill_field,
)


def text(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"

    if value is None:
        return None

    return str(value)


async def get_section(page, name):
    """
    SAP section headings live inside .rcmFormSection.
    """

    sections = page.locator(".rcmFormSection")

    matches = []

    for index in range(await sections.count()):
        section = sections.nth(index)

        heading = section.locator("h2.rcmFormSectionTitle")

        if await heading.count() != 1:
            continue

        title = (await heading.inner_text()).strip()

        if title.lower() == name.lower():
            matches.append(section)

    return matches[0] if len(matches) == 1 else None


async def expand_section(section):
    """
    Expand a collapsed section through its header.
    """

    if section is None:
        return False

    heading = section.locator("h2.rcmFormSectionTitle")

    if await heading.count() != 1:
        return False

    # Check whether controls are already visible.
    controls = section.locator("input, textarea, select")

    for index in range(await controls.count()):
        if await controls.nth(index).is_visible():
            return True

    try:
        header = heading.locator("..")

        await header.click(timeout=4000)

        await section.page.wait_for_timeout(350)

        for index in range(await controls.count()):
            if await controls.nth(index).is_visible():
                return True

        return False

    except Exception:
        return False


async def fill_labeled(
    page,
    scope,
    label,
    value,
    report,
    prefix="",
):
    name = f"{prefix}{label}"

    if value is None:
        report["skipped_questions"].append(f"{name}: No stored value")
        return

    field = await locate_field(scope, label)

    if field is None:
        report["attention_fields"].append(f"{name}: Input not found")
        return

    success, reason = await fill_field(
        page,
        field,
        text(value),
    )

    if success:
        report["filled_fields"].append(name)
    else:
        report["attention_fields"].append(f"{name}: {reason}")


async def fill_standard_fields(page, profile, report):
    sections = {
        "Profile Information": [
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
            "Country of Residence",
            "Province/State",
        ],
        "Formal Education": [
            "School",
            "Major",
            "Degree",
        ],
    }

    for section_name, labels in sections.items():
        section = await get_section(page, section_name)

        if section is None:
            report["attention_fields"].append(f"{section_name}: Section not found")
            continue

        if not await expand_section(section):
            report["attention_fields"].append(
                f"{section_name}: Could not expand section"
            )
            continue

        for label in labels:
            value = find_standard_answer(label, profile)

            await fill_labeled(
                page,
                section,
                label,
                value,
                report,
            )


async def find_add_control(section):
    """
    Find an Add control within the correct section.
    Includes non-button elements used by SAP.
    """

    candidates = section.locator("a, button, [role='button'], " "[onclick], [tabindex]")

    matches = []

    for index in range(await candidates.count()):
        item = candidates.nth(index)

        if not await item.is_visible():
            continue

        label = await item.evaluate("""
            element => (
                element.innerText ||
                element.getAttribute("aria-label") ||
                element.getAttribute("title") ||
                ""
            ).trim()
            """)

        if label.lower() == "add":
            matches.append(item)

    return matches[0] if len(matches) == 1 else None


async def add_entry(section):
    button = await find_add_control(section)

    if button is None:
        return False, "Add control not found"

    try:
        await button.click(timeout=4000)
        return True, "Add clicked"

    except Exception as error:
        return False, type(error).__name__


async def fill_employment_history(page, profile, report):
    jobs = profile.get("employment_history", [])

    if not isinstance(jobs, list) or not jobs:
        return

    section = await get_section(
        page,
        "External Work Experience",
    )

    if section is None:
        report["attention_fields"].append("Employment: Section not found")
        return

    await expand_section(section)

    company_fields = section.locator('input[id$="_txtFld"]')

    async def entry_count():
        labels = section.locator("label.rcmFormFieldLabel")

        count = 0

        for index in range(await labels.count()):
            label = labels.nth(index)

            if (await label.inner_text()).strip().lstrip("*").strip() == "Company Name":
                count += 1

        return count

    existing = await entry_count()

    while existing < len(jobs):
        success, reason = await add_entry(section)

        if not success:
            report["attention_fields"].append(f"Employment: {reason}")
            break

        new_count = await entry_count()

        if new_count <= existing:
            report["attention_fields"].append(
                "Employment: Add did not create a new entry"
            )
            break

        existing = new_count

    for index, job in enumerate(jobs):
        mapping = {
            "Company Name": job.get("company"),
            "Title": job.get("job_title"),
            "From Date": job.get("start_date"),
            "End Date": job.get("end_date"),
        }

        for label, value in mapping.items():
            labels = section.locator("label.rcmFormFieldLabel")

            matching = []

            for position in range(await labels.count()):
                item = labels.nth(position)

                label_text = (await item.inner_text()).strip().lstrip("*").strip()

                if label_text == label:
                    matching.append(item)

            if len(matching) <= index:
                report["attention_fields"].append(
                    f"Employment {index + 1}: {label} unavailable"
                )
                continue

            target_id = await matching[index].get_attribute("for")

            if not target_id:
                report["attention_fields"].append(
                    f"Employment {index + 1}: Missing input association"
                )
                continue

            field = section.locator(f'[id="{target_id}"]')

            if await field.count() != 1:
                report["attention_fields"].append(
                    f"Employment {index + 1}: Input not unique"
                )
                continue

            success, reason = await fill_field(
                page,
                field,
                text(value),
            )

            name = f"Employment {index + 1}: {label}"

            if success:
                report["filled_fields"].append(name)
            else:
                report["attention_fields"].append(f"{name}: {reason}")


async def fill_geographic_mobility(page, profile, report):
    section = await get_section(
        page,
        "Geographic Mobility",
    )

    if section is None:
        report["attention_fields"].append("Geographic Mobility: Section not found")
        return

    await expand_section(section)

    conditions = profile.get("work_conditions", {})

    if isinstance(conditions, list):
        conditions = conditions[0] if conditions else {}

    if not isinstance(conditions, dict):
        return

    value = conditions.get("willing_to_relocate")

    field = await locate_field(
        section,
        "Willing to Relocate",
    )

    if field is None:
        success, reason = await add_entry(section)

        if success:
            field = await locate_field(
                section,
                "Willing to Relocate",
            )

    if field is None:
        report["attention_fields"].append("Geographic Mobility: Field unavailable")
        return

    success, reason = await fill_field(
        page,
        field,
        text(value),
    )

    if success:
        report["filled_fields"].append("Geographic Mobility: Willing to Relocate")
    else:
        report["attention_fields"].append(f"Geographic Mobility: {reason}")
