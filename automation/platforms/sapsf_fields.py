import re

from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from automation.platforms.sapsf_answers import normalize

# --------------------------------------------------
# Helpers
# --------------------------------------------------


def clean(value):
    return re.sub(
        r"\s+",
        " ",
        str(value or ""),
    ).strip()


def exact_pattern(value):
    return re.compile(
        r"^\s*" + re.escape(clean(value)) + r"\s*$",
        re.IGNORECASE,
    )


# --------------------------------------------------
# Text Fields
# --------------------------------------------------


async def fill_text_field(field, value):
    """
    Fill a text input or textarea.

    Verify the resulting value.
    """

    value = str(value)

    try:
        await field.fill(
            value,
            timeout=4000,
        )

        actual = await field.input_value()

        return clean(actual) == clean(value)

    except Exception:
        return False


# --------------------------------------------------
# Custom Dropdowns
# --------------------------------------------------


async def fill_dropdown(page, field, value):
    """
    Fill SAP SuccessFactors custom comboboxes.

    Uses the list associated with aria-controls.
    """

    value = str(value)

    try:
        controls_id = await field.get_attribute("aria-controls")

        if not controls_id:
            return False

        await field.click(
            timeout=4000,
        )

        options = page.locator('[role="option"]')

        # Restrict options to the controlled list.
        listbox = page.locator(f'[id="{controls_id}"]')

        if await listbox.count() == 1:
            options = listbox.locator('[role="option"]')

        matching = options.filter(has_text=exact_pattern(value))

        if await matching.count() != 1:
            await field.press("Escape")
            return False

        await matching.click(
            timeout=4000,
        )

        # Verify the selected value.
        actual = await field.input_value()

        if normalize(actual) == normalize(value):
            return True

        # Some custom components display their
        # selection outside the input.
        parent = field.locator("..")

        selected_text = await parent.inner_text()

        return normalize(value) in normalize(selected_text)

    except Exception:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass

        return False


# --------------------------------------------------
# Radio Groups
# --------------------------------------------------


async def fill_radio_group(group, value):
    """
    Select an option within a custom radioGroup.

    The question's container is used to prevent
    selecting an option from another question.
    """

    value = str(value)

    try:
        labels = group.locator(".radioLabel, label")

        matching = labels.filter(has_text=exact_pattern(value))

        if await matching.count() != 1:
            return False

        option = matching.first

        await option.click(
            timeout=4000,
        )

        # Check for an associated native input.
        associated = await option.evaluate("""
            element => {
                const input =
                    element.control ||
                    element.querySelector(
                        "input[type='radio']"
                    );

                if (input) {
                    return input.checked === true;
                }

                const radio = element.closest(
                    "[role='radio']"
                );

                if (radio) {
                    return radio.getAttribute(
                        "aria-checked"
                    ) === "true";
                }

                return null;
            }
            """)

        return associated is True

    except Exception:
        return False


# --------------------------------------------------
# Generic Field Completion
# --------------------------------------------------


async def fill_field(page, field, value):
    """
    Determine how to fill a field based on
    its actual HTML structure.
    """

    try:
        tag = await field.evaluate("element => element.tagName.toLowerCase()")

        role = await field.get_attribute("role")

        field_type = await field.get_attribute("type")

        if role == "combobox":
            return await fill_dropdown(
                page,
                field,
                value,
            )

        if tag == "textarea":
            return await fill_text_field(
                field,
                value,
            )

        if tag == "input":
            if field_type in (
                None,
                "text",
                "email",
                "tel",
                "number",
                "date",
            ):
                return await fill_text_field(
                    field,
                    value,
                )

        if tag == "select":
            await field.select_option(
                label=str(value),
                timeout=4000,
            )

            selected = await field.evaluate("""
                element =>
                    element.selectedOptions[0]
                        ?.textContent || ""
                """)

            return normalize(selected) == normalize(value)

    except Exception:
        return False

    return False
