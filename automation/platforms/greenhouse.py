import asyncio
import re
from pathlib import Path
from automation.cover_letter import generate_cover_letter

from playwright.async_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------
# Helper Functions
# --------------------------------------------------


def normalize(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().rstrip("*").strip().lower()


def get_answer(value):
    if isinstance(value, bool):
        return "Yes" if value else "No"

    if value is None:
        return None

    value = str(value).strip()

    return value if value else None


def format_phone(phone, country):
    phone = str(phone or "").strip()
    country = normalize(country)

    digits = re.sub(r"\D", "", phone)

    if country in ("canada", "united states"):
        if len(digits) == 11 and digits.startswith("1"):
            return digits[1:]

    return phone


def phone_matches(actual, expected):
    actual_digits = re.sub(r"\D", "", actual)
    expected_digits = re.sub(r"\D", "", expected)

    return actual_digits == expected_digits


def find_answer(field_id, label, profile):
    personal = profile.get("personal_information", {})
    links = profile.get("professional_links", {})
    answers = profile.get("application_answers", [])

    field_mapping = {
        "first_name": personal.get("first_name"),
        "last_name": personal.get("last_name"),
        "preferred_name": personal.get("preferred_name"),
        "email": personal.get("email"),
        "phone": format_phone(
            personal.get("phone"),
            personal.get("country"),
        ),
        "country": personal.get("country"),
        "candidate-location": personal.get("city"),
    }

    if field_id in field_mapping:
        return get_answer(field_mapping[field_id])

    normalized_label = normalize(label)

    if "linkedin profile" in normalized_label:
        return get_answer(links.get("linkedin"))

    if normalized_label == "website":
        return get_answer(links.get("website"))

    # Match application questions using AND keyword logic.
    matching_answers = []

    for rule in answers:
        keywords = rule.get("keywords", [])
        answer = rule.get("answer")

        if not keywords or answer is None:
            continue

        if all(normalize(keyword) in normalized_label for keyword in keywords):
            matching_answers.append(answer)

    # Only answer when exactly one rule matches.
    if len(matching_answers) == 1:
        return get_answer(matching_answers[0])

    return None


# --------------------------------------------------
# Form Inspection
# --------------------------------------------------


async def inspect_fields(page):
    fields = page.locator(
        'input:not([aria-hidden="true"]):not([id^="iti-"]), ' "select, textarea"
    )

    results = []

    count = await fields.count()

    for index in range(count):
        field = fields.nth(index)

        details = await field.evaluate("""
            element => {
                const id = element.id || null;
                const tag = element.tagName.toLowerCase();
                const role = element.getAttribute("role");

                let label = null;

                if (element.labels && element.labels.length) {
                    label = element.labels[0].innerText.trim();
                }

                if (!label && id) {
                    const labelElement = document.querySelector(
                        `label[for="${CSS.escape(id)}"]`
                    );

                    if (labelElement) {
                        label = labelElement.innerText.trim();
                    }
                }

                if (!label) {
                    label = element.getAttribute("aria-label");
                }

                const type =
                    role === "combobox"
                        ? "dropdown"
                        : element.type || tag;

                const style = window.getComputedStyle(element);

                const visible =
                    style.display !== "none" &&
                    style.visibility !== "hidden" &&
                    element.getClientRects().length > 0;

                const required =
                    element.required ||
                    element.getAttribute("aria-required") === "true";

                return {
                    id,
                    label,
                    tag,
                    type,
                    visible,
                    required
                };
            }
        """)

        if details["id"] and details["visible"]:
            results.append(details)

    return results


# --------------------------------------------------
# Text Fields
# --------------------------------------------------


async def fill_text(page, field_id, value):
    field = page.locator(f'[id="{field_id}"]')

    await field.fill(value)

    actual = await field.input_value()

    if field_id == "phone":
        return phone_matches(actual, value)

    return normalize(actual) == normalize(value)


# --------------------------------------------------
# Dropdown Fields
# --------------------------------------------------


async def get_selected_dropdown_value(field):
    return await field.evaluate("""
        element => {
            const container = element.closest(".select-shell");

            if (!container) return null;

            const selected = container.querySelector(
                '[class*="singleValue"], [class*="multiValue"]'
            );

            return selected
                ? selected.textContent.trim()
                : null;
        }
    """)


async def verify_country(field, expected):
    country_state = await field.evaluate("""
        element => {
            const container = element.closest(".select-shell");

            if (!container) {
                return {
                    selectedText: null,
                    flagClasses: []
                };
            }

            const selected = container.querySelector(
                '[class*="singleValue"]'
            );

            if (!selected) {
                return {
                    selectedText: null,
                    flagClasses: []
                };
            }

            const flag = selected.querySelector(".iti__flag");

            return {
                selectedText: selected.textContent.trim(),
                flagClasses: flag
                    ? Array.from(flag.classList)
                    : []
            };
        }
    """)

    expected_normalized = normalize(expected)
    selected_text = normalize(country_state["selectedText"])
    flag_classes = country_state["flagClasses"]

    country_codes = {
        "canada": "iti__ca",
        "united states": "iti__us",
    }

    expected_flag = country_codes.get(expected_normalized)

    if expected_flag and expected_flag in flag_classes:
        return True

    # Fallback requested for Canada and the United States.
    if expected_normalized in ("canada", "united states"):
        return selected_text == "+1"

    return selected_text == expected_normalized


async def fill_dropdown(page, field_id, value):
    field = page.locator(f'[id="{field_id}"]')

    await field.click()

    options = page.get_by_role("option")

    if await options.count() == 0:
        await field.press("Escape")
        return None

    pattern = re.compile(
        rf"^{re.escape(value)}(?:\s+\+\d+)?$",
        re.IGNORECASE,
    )

    matching = options.filter(has_text=pattern)

    if await matching.count() != 1:
        await field.press("Escape")
        return False

    await matching.click()

    if field_id == "country":
        return await verify_country(field, value)

    selected = await get_selected_dropdown_value(field)

    if selected is None:
        return False

    selected_normalized = normalize(selected)
    expected_normalized = normalize(value)

    return selected_normalized == expected_normalized or selected_normalized.startswith(
        expected_normalized + " +"
    )


# --------------------------------------------------
# Searchable Fields
# --------------------------------------------------


async def fill_searchable_field(page, field_id, value, country=None):
    field = page.locator(f'[id="{field_id}"]')

    await field.click()
    await field.fill(value)

    options = page.get_by_role("option")

    try:
        await options.first.wait_for(
            state="visible",
            timeout=5000,
        )

    except PlaywrightTimeoutError:
        print(f"  No suggestions appeared: {field_id}")
        return False

    city_pattern = re.compile(
        rf"\b{re.escape(value)}\b",
        re.IGNORECASE,
    )

    matching = options.filter(has_text=city_pattern)

    if await matching.count() > 1 and country:
        matching = matching.filter(
            has_text=re.compile(
                re.escape(country),
                re.IGNORECASE,
            )
        )

    if await matching.count() != 1:
        print(f"  Could not identify a unique location: {value}")
        return False

    await matching.click()

    await page.locator("body").click()

    actual = await field.input_value()

    if normalize(actual) == normalize(value):
        return True

    selected = await get_selected_dropdown_value(field)

    return selected is not None and normalize(value) in normalize(selected)


# --------------------------------------------------
# Document Uploads
# --------------------------------------------------


async def upload_document(page, field_id, path_value):
    if not path_value:
        return False

    path = Path(path_value)

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    if not path.is_file():
        print(f"  Document not found: {field_id}")
        return False

    field = page.locator(f'[id="{field_id}"]')

    if await field.count() != 1:
        return False

    try:
        await field.set_input_files(
            str(path),
            timeout=3000,
        )

        # Greenhouse removes the original file input after upload.
        # A completed upload action is accepted as FILLED.
        return True

    except PlaywrightTimeoutError:
        print(f"  Upload action timed out: {field_id}")
        return False


# --------------------------------------------------
# Final Verification
# --------------------------------------------------


async def verify_fields(page, profile, results):
    print("\nFinal Field Verification")
    print("------------------------")

    verification_fields = [
        "first_name",
        "last_name",
        "preferred_name",
        "email",
        "phone",
        "country",
        "candidate-location",
        "question_71801803",
        "question_71801804",
    ]

    for field_id in verification_fields:
        field = page.locator(f'[id="{field_id}"]')

        if await field.count() != 1:
            continue

        expected = find_answer(
            field_id,
            field_id,
            profile,
        )

        if expected is None:
            continue

        if field_id == "country":
            matches = await verify_country(field, expected)

        else:
            actual = await field.input_value()

            if field_id == "phone":
                matches = phone_matches(actual, expected)

            else:
                matches = normalize(actual) == normalize(expected)

                if not matches and field_id == "candidate-location":
                    selected = await get_selected_dropdown_value(field)

                    matches = (
                        selected is not None
                        and re.search(
                            rf"\b{re.escape(normalize(expected))}\b",
                            normalize(selected),
                        )
                        is not None
                    )

        if matches:
            results[field_id] = "FILLED"
            print(f"{field_id}: PASS")

        else:
            results[field_id] = "NEEDS ATTENTION"
            print(f"{field_id}: FAIL")


async def verify_documents(page, profile, results):
    print("\nFinal Document Verification")
    print("---------------------------")

    for field_id in ("resume", "cover_letter"):
        path_value = profile.get("documents", {}).get(field_id)

        if not path_value:
            continue

        # The original input disappears after successful upload.
        # Preserve the result returned by upload_document().
        if results.get(field_id) == "FILLED":
            print(f"{field_id}: PASS")
        else:
            print(f"{field_id}: FAIL")


# --------------------------------------------------
# Submission Eligibility
# --------------------------------------------------


def check_submission_eligibility(fields, results):
    """
    Determine whether all required application fields
    have been successfully completed.

    Returns:
        (eligible, incomplete_fields)
    """

    incomplete_fields = []

    for details in fields:
        if not details["required"]:
            continue

        field_id = details["id"]
        status = results.get(field_id)

        if status != "FILLED":
            incomplete_fields.append(
                {
                    "id": field_id,
                    "label": details["label"] or field_id,
                    "status": status or "NOT PROCESSED",
                }
            )

    return len(incomplete_fields) == 0, incomplete_fields


# --------------------------------------------------
# Manual Verification Detection
# --------------------------------------------------


async def requires_manual_verification(page):
    """
    Detect whether Greenhouse is requesting
    additional email or human verification.
    """

    return await page.evaluate("""
        () => {
            const text = document.body.innerText.toLowerCase();

            const verificationPhrases = [
                "verification code was sent",
                "security code was sent",
                "enter the verification code",
                "enter the security code",
                "verify your email",
                "confirm your email address",
                "confirm you're a human",
                "complete the recaptcha"
            ];

            return verificationPhrases.some(
                phrase => text.includes(phrase)
            );
        }
    """)


# --------------------------------------------------
# Automatic Submission
# --------------------------------------------------


# --------------------------------------------------
# Automatic Submission
# --------------------------------------------------


async def submit_application(page, fields, results):
    """
    Submit a completed Greenhouse application once.

    Returns:
        SUBMITTED
        NEEDS VERIFICATION
        NEEDS ATTENTION
        UNCERTAIN
    """

    eligible, incomplete_fields = check_submission_eligibility(
        fields,
        results,
    )

    if not eligible:
        return "NEEDS ATTENTION"

    submit_button = page.get_by_role(
        "button",
        name=re.compile(
            r"^\s*submit application\s*$",
            re.IGNORECASE,
        ),
    )

    if await submit_button.count() != 1:
        return "NEEDS ATTENTION"

    try:
        await submit_button.click(
            trial=True,
            timeout=5000,
        )

    except Exception:
        return "NEEDS ATTENTION"

    # ----------------------------------------------
    # Submit Once
    # ----------------------------------------------

    try:
        await submit_button.click(
            timeout=10000,
        )

    except Exception:
        # Submission may have reached the website.
        # Never retry automatically.
        pass

    # ----------------------------------------------
    # Check Result
    # ----------------------------------------------

    confirmation = page.get_by_role(
        "heading",
        name=re.compile(
            r"(thank you for applying|"
            r"application submitted|"
            r"application received|"
            r"application successfully submitted)",
            re.IGNORECASE,
        ),
    )

    # Allow time for the website to respond.
    for attempt in range(15):
        try:
            if await confirmation.count() > 0:
                if await confirmation.first.is_visible():
                    return "SUBMITTED"

            if await requires_manual_verification(page):
                return "NEEDS VERIFICATION"

        except Exception:
            return "UNCERTAIN"

        await asyncio.sleep(1)

    return "UNCERTAIN"


# --------------------------------------------------
# Main Greenhouse Automation
# --------------------------------------------------


async def process_greenhouse(page: Page, profile: dict):
    print("\nGreenhouse automation module activated.")
    print(f"Processing Greenhouse application: {page.url}")

    fields = await inspect_fields(page)

    print(f"\nFound {len(fields)} visible application fields.")

    results = {}

    # Generate the customized cover letter once per application.
    customized_cover_letter = None

    if any(field["id"] == "cover_letter" for field in fields):
        page_title = await page.title()

        match = re.search(
            r"Job Application for (.+?) at (.+)",
            page_title,
            re.IGNORECASE,
        )

        if match:
            position = match.group(1).strip()
            company = match.group(2).split(" - ")[0].strip()

            print(f"\nDetected company: {company}")
            print(f"Detected position: {position}")

            template_path = profile.get("documents", {}).get("cover_letter")

            if template_path:
                try:
                    customized_cover_letter = await asyncio.to_thread(
                        generate_cover_letter,
                        template_path=template_path,
                        company=company,
                        position=position,
                    )

                    print(
                        f"Customized cover letter ready: "
                        f"{customized_cover_letter.name}"
                    )

                except Exception as error:
                    print(
                        f"Cover letter generation failed: "
                        f"{type(error).__name__}: {error}"
                    )

            else:
                print("No cover letter template found in profile.")

        else:
            print(
                "Could not identify company and position " "from the application title."
            )

    for details in fields:
        field_id = details["id"]
        label = details["label"] or field_id
        field_type = details["type"]

        print(f"\nProcessing: {label}")

        try:
            if field_type == "file":
                document_key = (
                    "resume"
                    if field_id == "resume"
                    else "cover_letter" if field_id == "cover_letter" else None
                )

                if document_key is None:
                    results[field_id] = "NEEDS ATTENTION"
                    continue

                if document_key == "cover_letter":
                    path = customized_cover_letter
                else:
                    path = profile.get("documents", {}).get(document_key)

                success = await upload_document(
                    page,
                    field_id,
                    path,
                )

            else:
                value = find_answer(
                    field_id,
                    label,
                    profile,
                )

                if value is None:
                    results[field_id] = (
                        "NEEDS ATTENTION" if details["required"] else "SKIPPED"
                    )

                    print(f"  {results[field_id]}: No stored answer")

                    continue

                if field_type == "dropdown":
                    success = await fill_dropdown(
                        page,
                        field_id,
                        value,
                    )

                    if success is None:
                        success = await fill_searchable_field(
                            page,
                            field_id,
                            value,
                            profile.get("personal_information", {}).get("country"),
                        )

                elif field_type in (
                    "text",
                    "email",
                    "tel",
                    "textarea",
                ):
                    success = await fill_text(
                        page,
                        field_id,
                        value,
                    )

                else:
                    results[field_id] = "NEEDS ATTENTION"
                    print("  Unsupported field type")
                    continue

            if success is None:
                results[field_id] = (
                    "NEEDS ATTENTION" if details["required"] else "SKIPPED"
                )

            elif success:
                results[field_id] = "FILLED"

            else:
                results[field_id] = "NEEDS ATTENTION"

            print(f"  Result: {results[field_id]}")

        except PlaywrightTimeoutError:
            results[field_id] = "NEEDS ATTENTION"
            print("  Result: Timed out")

        except Exception as error:
            results[field_id] = "NEEDS ATTENTION"
            print(f"  Result: {type(error).__name__}")

    # Final verification
    await verify_fields(
        page,
        profile,
        results,
    )

    await verify_documents(
        page,
        profile,
        results,
    )

    print("\nGreenhouse Form Completion Report")
    print("--------------------------------")

    for field_id, status in results.items():
        print(f"{field_id}: {status}")

        # ----------------------------------------------
    # Submission Eligibility
    # ----------------------------------------------

    eligible, incomplete_fields = check_submission_eligibility(
        fields,
        results,
    )

    print("\nSubmission Eligibility")
    print("----------------------")

    if eligible:
        print("READY TO SUBMIT")
        print("All required fields are FILLED.")

    else:
        print("NOT READY TO SUBMIT")
        print("The following required fields need attention:")

        for field in incomplete_fields:
            print(f"- {field['label']} " f"({field['id']}): {field['status']}")

    # ----------------------------------------------
    # Automatic Submission
    # ----------------------------------------------

    submission_status = await submit_application(
        page,
        fields,
        results,
    )

    print("\nGreenhouse Submission Report")
    print("----------------------------")
    print(f"Application URL: {page.url}")
    print(f"Submission status: {submission_status}")

    results["submission_status"] = submission_status

    results["skipped_questions"] = [
        details["label"] or details["id"]
        for details in fields
        if results.get(details["id"]) == "SKIPPED"
    ]

    results["attention_fields"] = [
        details["label"] or details["id"]
        for details in fields
        if results.get(details["id"]) == "NEEDS ATTENTION"
    ]

    return results
