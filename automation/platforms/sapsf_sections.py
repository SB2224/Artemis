import re

from automation.platforms.sapsf_answers import (
    find_standard_answer,
    normalize,
)

from automation.platforms.sapsf_fields import (
    fill_field,
)

# --------------------------------------------------
# Helpers
# --------------------------------------------------


def text(value):
    if value is None:
        return None

    if isinstance(value, bool):
        return "Yes" if value else "No"

    return str(value)


async def find_field(page, label):
    """
    Find a uniquely labeled field.
    """

    field = page.get_by_label(
        label,
        exact=True,
    )

    if await field.count() == 1:
        return field

    return None


# --------------------------------------------------
# Standard Fields
# --------------------------------------------------


async def fill_standard_fields(page, profile, report):
    """
    Fill recognized standard profile fields.
    """

    labels = [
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
        "School",
        "Major",
        "Degree",
        "Willing to Relocate",
    ]

    for label in labels:
        value = find_standard_answer(
            label,
            profile,
        )

        if value is None:
            report["skipped_questions"].append(f"{label}: No stored value")
            continue

        field = await find_field(
            page,
            label,
        )

        if field is None:
            report["attention_fields"].append(f"{label}: Field not uniquely found")
            continue

        success = await fill_field(
            page,
            field,
            value,
        )

        if success:
            report["filled_fields"].append(label)

        else:
            report["attention_fields"].append(f"{label}: Could not verify value")


# --------------------------------------------------
# Repeatable Section Helpers
# --------------------------------------------------


async def find_section(page, section_name):
    """
    Locate a section by its visible heading.

    Return None if a unique section container
    cannot be established.
    """

    heading = page.get_by_text(
        section_name,
        exact=True,
    )

    if await heading.count() != 1:
        return None

    return heading


async def click_add(page, section_name):
    """
    Click Add associated with a section.

    Never clicks an unrelated Add control.
    """

    heading = await find_section(
        page,
        section_name,
    )

    if heading is None:
        return False

    # Find a containing section with an Add control.
    container = heading.locator(
        "xpath=ancestor::*" "[.//*[normalize-space(text())='Add']]"
    ).first

    if await container.count() != 1:
        return False

    add = container.get_by_text(
        "Add",
        exact=True,
    )

    if await add.count() != 1:
        return False

    try:
        await add.click(
            timeout=4000,
        )

        return True

    except Exception:
        return False


# --------------------------------------------------
# Employment History
# --------------------------------------------------


async def fill_employment_history(
    page,
    profile,
    report,
):
    """
    Populate employment records.

    Uses only stored employment information.
    """

    jobs = profile.get(
        "employment_history",
        [],
    )

    if not isinstance(jobs, list):
        return

    if not jobs:
        return

    section_name = "External Work Experience"

    heading = await find_section(
        page,
        section_name,
    )

    if heading is None:
        report["attention_fields"].append("External Work Experience: Section not found")
        return

    # SAP may already contain an entry.
    # We do not blindly add duplicates.
    company_fields = page.get_by_label(
        "Company Name",
        exact=True,
    )

    existing = await company_fields.count()

    while existing < len(jobs):
        added = await click_add(
            page,
            section_name,
        )

        if not added:
            report["attention_fields"].append(
                "External Work Experience: " "Could not add another entry"
            )
            break

        new_count = await company_fields.count()

        if new_count <= existing:
            report["attention_fields"].append(
                "External Work Experience: " "Add did not create a detectable entry"
            )
            break

        existing = new_count

    # Fill records by position.
    for index, job in enumerate(jobs):
        mapping = {
            "Company Name": job.get("company"),
            "Title": job.get("job_title"),
            "From Date": job.get("start_date"),
            "End Date": job.get("end_date"),
        }

        for label, value in mapping.items():
            if value is None:
                continue

            fields = page.get_by_label(
                label,
                exact=True,
            )

            if await fields.count() <= index:
                report["attention_fields"].append(
                    f"Employment {index + 1}: " f"{label} not found"
                )
                continue

            field = fields.nth(index)

            success = await fill_field(
                page,
                field,
                text(value),
            )

            if success:
                report["filled_fields"].append(f"Employment {index + 1}: {label}")

            else:
                report["attention_fields"].append(
                    f"Employment {index + 1}: " f"{label} not verified"
                )


# --------------------------------------------------
# Geographic Mobility
# --------------------------------------------------


async def fill_geographic_mobility(
    page,
    profile,
    report,
):
    """
    Populate known geographic mobility preferences.
    """

    conditions = profile.get(
        "work_conditions",
        {},
    )

    if isinstance(conditions, list):
        conditions = conditions[0] if conditions else {}

    if not isinstance(conditions, dict):
        return

    willing = conditions.get("willing_to_relocate")

    if willing is None:
        return

    field = await find_field(
        page,
        "Willing to Relocate",
    )

    if field is None:
        report["attention_fields"].append(
            "Geographic Mobility: " "Willing to Relocate field not found"
        )
        return

    success = await fill_field(
        page,
        field,
        text(willing),
    )

    if success:
        report["filled_fields"].append("Geographic Mobility: Willing to Relocate")

    else:
        report["attention_fields"].append(
            "Geographic Mobility: " "Relocation answer not verified"
        )
