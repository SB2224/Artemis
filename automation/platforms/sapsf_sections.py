import re

from automation.platforms.sapsf_answers import (
    find_standard_answer,
)

from automation.platforms.sapsf_fields import (
    locate_field,
    fill_field,
    normalize,
)


def text(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"

    if value is None:
        return None

    return str(value)


async def get_section(page, name):
    """
    Identify a section by its visible title.
    """

    sections = page.locator(".rcmFormSection")

    matches = []

    for index in range(await sections.count()):
        section = sections.nth(index)

        heading = section.locator("h2.rcmFormSectionTitle")

        if await heading.count() != 1:
            continue

        title = (await heading.inner_text()).strip()

        if normalize(title) == normalize(name):
            matches.append(section)

    return matches[0] if len(matches) == 1 else None


async def expand_section(section):
    """
    Expand through the actual accessible button,
    not the decorative heading.
    """

    if section is None:
        return False

    try:
        heading = section.locator("h2.rcmFormSectionTitle")

        if await heading.count() != 1:
            return False

        name = (await heading.inner_text()).strip()

        button = section.get_by_role(
            "button",
            name=name,
            exact=True,
        )

        if await button.count() != 1:
            return False

        expanded = await button.get_attribute("aria-expanded")

        if expanded == "true":
            return True

        await button.click(timeout=5000)

        await section.page.wait_for_timeout(400)

        expanded = await button.get_attribute("aria-expanded")

        return expanded == "true"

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

    field = await locate_field(
        scope,
        label,
    )

    if field is None:
        report["attention_fields"].append(f"{name}: Field not identified")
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
        section = await get_section(
            page,
            section_name,
        )

        if section is None:
            report["attention_fields"].append(f"{section_name}: Section not found")
            continue

        if not await expand_section(section):
            report["attention_fields"].append(f"{section_name}: Expansion not verified")
            continue

        for label in labels:
            value = find_standard_answer(
                label,
                profile,
            )

            await fill_labeled(
                page,
                section,
                label,
                value,
                report,
            )


async def find_add_control(section):
    """
    Find an Add control using its accessible name.

    The recording established names such as:
    Add External Work Experience
    Add Geographic Mobility
    """

    if section is None:
        return None

    try:
        heading = section.locator("h2.rcmFormSectionTitle")

        if await heading.count() != 1:
            return None

        section_name = (await heading.inner_text()).strip()

        buttons = section.get_by_role("button")

        matches = []

        for index in range(await buttons.count()):
            button = buttons.nth(index)

            if not await button.is_visible():
                continue

            name = await button.get_attribute("aria-label")

            if not name:
                name = await button.inner_text()

            normalized = normalize(name)

            expected = normalize(f"Add {section_name}")

            if expected in normalized:
                matches.append(button)

        if len(matches) == 1:
            return matches[0]

    except Exception:
        pass

    return None


async def add_entry(section):
    """
    Click Add and verify that the section changed.

    A click alone is not proof of success.
    """

    button = await find_add_control(section)

    if button is None:
        return False, "Add control not identified"

    try:
        before = await section.locator("input, textarea, select").count()

        await button.click(timeout=5000)

        await section.page.wait_for_timeout(500)

        after = await section.locator("input, textarea, select").count()

        if after > before:
            return True, "New controls detected"

        return False, "No new controls detected"

    except Exception as error:
        return False, type(error).__name__


async def get_repeated_field(section, label, index):
    """
    Identify repeated fields through accessible
    names, then HTML label associations.
    """

    candidates = [
        section.get_by_role(
            "textbox",
            name=label,
            exact=True,
        ),
        section.get_by_role(
            "combobox",
            name=label,
            exact=True,
        ),
    ]

    for locator in candidates:
        try:
            matches = []

            for position in range(await locator.count()):
                item = locator.nth(position)

                if await item.is_visible():
                    matches.append(item)

            if len(matches) > index:
                return matches[index]

        except Exception:
            continue

    labels = section.locator("label.rcmFormFieldLabel")

    matches = []

    for position in range(await labels.count()):
        item = labels.nth(position)

        label_text = normalize((await item.inner_text()).lstrip("*"))

        if label_text != normalize(label):
            continue

        target_id = await item.get_attribute("for")

        if not target_id:
            continue

        field = section.locator(f'[id="{target_id}"]')

        if await field.count() == 1:
            matches.append(field)

    if len(matches) > index:
        return matches[index]

    return None


async def fill_employment_history(page, profile, report):
    jobs = profile.get(
        "employment_history",
        [],
    )

    if not isinstance(jobs, list) or not jobs:
        return

    section = await get_section(
        page,
        "External Work Experience",
    )

    if section is None:
        report["attention_fields"].append("Employment: Section not found")
        return

    if not await expand_section(section):
        report["attention_fields"].append("Employment: Section expansion not verified")
        return

    async def record_count():
        fields = section.get_by_role(
            "textbox",
            name="Company Name",
        )

        return await fields.count()

    existing = await record_count()

    while existing < len(jobs):
        success, reason = await add_entry(section)

        if not success:
            report["attention_fields"].append(f"Employment: {reason}")
            break

        new_count = await record_count()

        if new_count <= existing:
            report["attention_fields"].append("Employment: New record not verified")
            break

        existing = new_count

    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            report["attention_fields"].append(f"Employment {index + 1}: Invalid record")
            continue

        mapping = {
            "Company Name": job.get("company"),
            "Title": job.get("job_title"),
            "From Date": job.get("start_date"),
            "End Date": job.get("end_date"),
        }

        for label, value in mapping.items():
            name = f"Employment {index + 1}: {label}"

            if value is None:
                report["skipped_questions"].append(f"{name}: No stored value")
                continue

            field = await get_repeated_field(
                section,
                label,
                index,
            )

            if field is None:
                report["attention_fields"].append(f"{name}: Field not identified")
                continue

            success, reason = await fill_field(
                page,
                field,
                text(value),
            )

            if success:
                report["filled_fields"].append(name)

            else:
                report["attention_fields"].append(f"{name}: {reason}")


async def fill_geographic_mobility(
    page,
    profile,
    report,
):
    section = await get_section(
        page,
        "Geographic Mobility",
    )

    if section is None:
        report["attention_fields"].append("Geographic Mobility: Section not found")
        return

    if not await expand_section(section):
        report["attention_fields"].append("Geographic Mobility: Expansion not verified")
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
        report["skipped_questions"].append(
            "Geographic Mobility: No stored relocation answer"
        )
        return

    field = await locate_field(
        section,
        "Willing to Relocate",
    )

    if field is None:
        success, reason = await add_entry(section)

        if not success:
            report["attention_fields"].append(f"Geographic Mobility: {reason}")
            return

        field = await locate_field(
            section,
            "Willing to Relocate",
        )

    if field is None:
        report["attention_fields"].append(
            "Geographic Mobility: Relocation field not identified"
        )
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
