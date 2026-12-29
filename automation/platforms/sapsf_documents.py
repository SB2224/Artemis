import asyncio
import re

from pathlib import Path

from automation.cover_letter import generate_cover_letter

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def resolve_document(value):
    if not value:
        return None

    path = Path(value)

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    path = path.resolve()

    return path if path.is_file() else None


async def find_document_section(page):
    sections = page.locator(".rcmFormSection")

    matches = []

    for index in range(await sections.count()):
        section = sections.nth(index)

        heading = section.locator("h2.rcmFormSectionTitle")

        if await heading.count() != 1:
            continue

        title = (await heading.inner_text()).strip()

        if title.lower() == "my documents":
            matches.append(section)

    return matches[0] if len(matches) == 1 else None


async def upload_document(
    page,
    document_name,
    path_value,
):
    path = resolve_document(path_value)

    if path is None:
        return False, "Document not found"

    section = await find_document_section(page)

    if section is None:
        return False, "My Documents section not found"

    try:
        upload_control = page.get_by_role(
            "button",
            name="Upload from Device",
            exact=True,
        )

        if document_name == "Cover Letter":
            cover_button = page.get_by_role(
                "button",
                name=re.compile(
                    r"Cover Letter.*Attach a Cover",
                    re.IGNORECASE,
                ),
            )

            if await cover_button.count() != 1:
                return False, "Cover letter attachment control unavailable"

            await cover_button.click(timeout=5000)

        if await upload_control.count() != 1:
            return False, "Upload from Device control not unique"

        await upload_control.set_input_files(
            str(path),
            timeout=5000,
        )

        await page.wait_for_timeout(1000)

        filename = page.get_by_text(
            path.name,
            exact=False,
        )

        visible = False

        for index in range(await filename.count()):
            if await filename.nth(index).is_visible():
                visible = True
                break

        if visible:
            return True, "Attachment visible"

        return False, "File selected but attachment not confirmed"

    except Exception as error:
        return False, type(error).__name__


async def process_documents(
    page,
    profile,
    report,
    company=None,
    position=None,
):
    documents = profile.get(
        "documents",
        {},
    )

    if not isinstance(documents, dict):
        report["attention_fields"].append("Documents: Invalid profile configuration")
        return

    resume = documents.get("resume")

    if resume:
        success, reason = await upload_document(
            page,
            "Resume/CV",
            resume,
        )

        if success:
            report["filled_fields"].append("Resume/CV")

        else:
            report["attention_fields"].append(f"Resume/CV: {reason}")

    template = documents.get("cover_letter")

    if not template:
        return

    if not company or not position:
        report["attention_fields"].append(
            "Cover Letter: Company and position unavailable"
        )
        return

    try:
        generated = await asyncio.to_thread(
            generate_cover_letter,
            template_path=template,
            company=company,
            position=position,
        )

        success, reason = await upload_document(
            page,
            "Cover Letter",
            generated,
        )

        if success:
            report["filled_fields"].append("Cover Letter")

        else:
            report["attention_fields"].append(f"Cover Letter: {reason}")

    except Exception as error:
        report["attention_fields"].append(f"Cover Letter: {type(error).__name__}")
