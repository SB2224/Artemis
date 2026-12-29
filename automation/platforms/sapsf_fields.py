import re
from datetime import datetime

from playwright.async_api import TimeoutError as PlaywrightTimeoutError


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


def date_value(value):
    """
    Convert complete dates to DD/MM/YYYY.

    Never invent missing day information.
    """
    value = str(value or "").strip()

    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y/%m/%d",
    ):
        try:
            return datetime.strptime(
                value,
                fmt,
            ).strftime("%d/%m/%Y")

        except ValueError:
            continue

    return None


async def locate_field(scope, label):
    """
    Locate a field using its displayed label.

    Prefer accessible names, then HTML label
    associations as a fallback.
    """

    candidates = [
        scope.get_by_role(
            "textbox",
            name=label,
            exact=True,
        ),
        scope.get_by_role(
            "combobox",
            name=label,
            exact=True,
        ),
        scope.get_by_label(
            label,
            exact=True,
        ),
    ]

    for locator in candidates:
        try:
            matches = []

            for index in range(await locator.count()):
                item = locator.nth(index)

                if await item.is_visible():
                    matches.append(item)

            if len(matches) == 1:
                return matches[0]

        except Exception:
            continue

    labels = scope.locator("label.rcmFormFieldLabel")

    matches = []

    for index in range(await labels.count()):
        item = labels.nth(index)

        text = normalize((await item.inner_text()).lstrip("*"))

        if text != normalize(label):
            continue

        target_id = await item.get_attribute("for")

        if not target_id:
            continue

        target = scope.locator(f'[id="{target_id}"]')

        if await target.count() == 1:
            matches.append(target)

    if len(matches) == 1:
        return matches[0]

    return None


async def ensure_visible(field):
    try:
        return await field.is_visible()

    except Exception:
        return False


async def fill_text(field, value):
    if value is None:
        return False, "No stored value"

    if not await ensure_visible(field):
        return False, "Field not visible"

    expected = str(value)

    try:
        await field.fill(
            expected,
            timeout=5000,
        )

        actual = await field.input_value()

        if normalize(actual) == normalize(expected):
            return True, "Verified"

        return False, "Entered value did not match"

    except Exception as error:
        return False, type(error).__name__


async def fill_dropdown(page, field, value):
    """
    Use accessibility-based option selection.

    Do not assume the option list is located
    inside a specific HTML container.
    """

    if value is None:
        return False, "No stored value"

    if not await ensure_visible(field):
        return False, "Dropdown not visible"

    expected = str(value)

    try:
        await field.click(timeout=5000)

        option = page.get_by_role(
            "option",
            name=expected,
            exact=True,
        )

        await option.wait_for(
            state="visible",
            timeout=5000,
        )

        if await option.count() != 1:
            return False, "Dropdown option not unique"

        await option.click(timeout=5000)

        actual = await field.input_value()

        if normalize(actual) != normalize(expected):
            return False, "Selected value not verified"

        return True, "Verified"

    except Exception as error:
        return False, (f"Dropdown interaction failed: " f"{type(error).__name__}")


async def fill_radio(group, answer):
    if answer is None:
        return False, "No stored answer"

    expected = str(answer)

    try:
        option = group.get_by_role(
            "radio",
            name=expected,
            exact=True,
        )

        if await option.count() == 1:
            await option.check(timeout=5000)

            if await option.is_checked():
                return True, "Verified"

        labels = group.locator(".radioLabel")

        matches = []

        for index in range(await labels.count()):
            label = labels.nth(index)

            if normalize(await label.inner_text()) == normalize(expected):
                matches.append(label)

        if len(matches) != 1:
            return False, "Radio option not uniquely identified"

        await matches[0].click(timeout=5000)

        checked = await matches[0].evaluate("""element => {
                const input =
                    element.control ||
                    element.querySelector("input");

                if (input) {
                    return input.checked === true;
                }

                const radio = element.closest(
                    "[role='radio']"
                );

                return radio
                    ? radio.getAttribute("aria-checked") === "true"
                    : false;
            }""")

        return (
            checked,
            "Verified" if checked else "Radio selection not verified",
        )

    except Exception as error:
        return False, type(error).__name__


async def fill_field(page, field, value):
    """
    Select the appropriate interaction based on
    the actual control type.
    """

    if value is None:
        return False, "No stored value"

    try:
        tag = await field.evaluate("element => element.tagName.toLowerCase()")

        role = await field.get_attribute("role")

        field_type = await field.get_attribute("type")

        field_id = await field.get_attribute("id") or ""

        if role == "combobox":
            return await fill_dropdown(
                page,
                field,
                value,
            )

        if tag == "select":
            await field.select_option(
                label=str(value),
                timeout=5000,
            )

            selected = await field.evaluate("""element =>
                    element.selectedOptions[0]?.textContent
                """)

            verified = normalize(selected) == normalize(value)

            return (
                verified,
                "Verified" if verified else "Selection not verified",
            )

        if field_type == "date" or field_id.endswith("_datepicker"):
            converted = date_value(value)

            if converted is None:
                return False, "Date requires an exact day"

            return await fill_text(
                field,
                converted,
            )

        return await fill_text(
            field,
            value,
        )

    except Exception as error:
        return False, type(error).__name__
