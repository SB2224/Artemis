import re
from datetime import datetime

from playwright.async_api import TimeoutError as PlaywrightTimeoutError


def normalize(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def date_value(value):
    """
    Convert known date formats to DD/MM/YYYY.
    Do not invent a day for YYYY-MM dates.
    """
    value = str(value or "").strip()

    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).strftime("%d/%m/%Y")
        except ValueError:
            pass

    return None


async def locate_field(scope, label):
    """
    Resolve an SAP label through its HTML 'for'
    attribute, rather than relying exclusively
    on Playwright's accessible-name matching.
    """

    labels = scope.locator("label.rcmFormFieldLabel")

    matches = []

    for index in range(await labels.count()):
        item = labels.nth(index)

        text = normalize(await item.inner_text())
        text = text.lstrip("*").strip()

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

    # SAP comboboxes can expose duplicate accessible
    # matches. Prefer the actual input element.
    controls = scope.locator('input[role="combobox"]')

    found = []

    for index in range(await controls.count()):
        control = controls.nth(index)

        aria = await control.get_attribute("aria-label")

        if normalize(aria) == normalize(label):
            found.append(control)

    if len(found) == 1:
        return found[0]

    return None


async def ensure_visible(field):
    """
    The containing section must already be expanded.
    Never force interaction with hidden controls.
    """
    try:
        return await field.is_visible()
    except Exception:
        return False


async def fill_text(field, value):
    if value is None:
        return False, "No stored value"

    if not await ensure_visible(field):
        return False, "Field hidden or section collapsed"

    value = str(value)

    try:
        await field.fill(value, timeout=4000)

        actual = await field.input_value()

        if normalize(actual) == normalize(value):
            return True, "Verified"

        return False, "Value verification failed"

    except Exception as error:
        return False, type(error).__name__


async def fill_dropdown(page, field, value):
    if not await ensure_visible(field):
        return False, "Dropdown hidden"

    value = str(value)

    controls_id = await field.get_attribute("aria-controls")

    if not controls_id:
        return False, "Missing aria-controls"

    try:
        await field.click(timeout=4000)

        listbox = page.locator(f'[id="{controls_id}"]')

        if await listbox.count() != 1:
            return False, "Controlled list not found"

        options = listbox.locator('[role="option"]')

        matches = []

        for index in range(await options.count()):
            option = options.nth(index)

            if normalize(await option.inner_text()) == normalize(value):
                matches.append(option)

        if len(matches) != 1:
            await page.keyboard.press("Escape")
            return False, (f"Expected one matching option; found {len(matches)}")

        await matches[0].click(timeout=4000)

        actual = await field.input_value()

        if normalize(actual) == normalize(value):
            return True, "Verified"

        return False, "Dropdown selection not verified"

    except Exception as error:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass

        return False, type(error).__name__


async def fill_radio(group, answer):
    options = group.locator(".radioLabel")

    matches = []

    for index in range(await options.count()):
        option = options.nth(index)

        if normalize(await option.inner_text()) == normalize(answer):
            matches.append(option)

    if len(matches) != 1:
        return False, "Radio option not uniquely found"

    option = matches[0]

    try:
        await option.click(timeout=4000)

        verified = await option.evaluate("""
            element => {
                const input =
                    element.control ||
                    element.querySelector("input");

                if (input) return input.checked === true;

                const radio = element.closest("[role='radio']");

                if (radio) {
                    return radio.getAttribute("aria-checked") === "true";
                }

                return false;
            }
            """)

        if verified:
            return True, "Verified"

        return False, "Radio selection not verified"

    except Exception as error:
        return False, type(error).__name__


async def fill_field(page, field, value):
    if value is None:
        return False, "No stored value"

    tag = await field.evaluate("element => element.tagName.toLowerCase()")

    role = await field.get_attribute("role")
    field_type = await field.get_attribute("type")

    if role == "combobox":
        return await fill_dropdown(page, field, value)

    if tag == "select":
        try:
            await field.select_option(label=str(value))

            selected = await field.evaluate(
                "element => element.selectedOptions[0]?.textContent"
            )

            return (normalize(selected) == normalize(value), "Selection verified")
        except Exception as error:
            return False, type(error).__name__

    if field_type == "date" or (await field.get_attribute("id") or "").endswith(
        "_datepicker"
    ):
        converted = date_value(value)

        if converted is None:
            return False, "Date requires an exact day"

        return await fill_text(field, converted)

    return await fill_text(field, value)
