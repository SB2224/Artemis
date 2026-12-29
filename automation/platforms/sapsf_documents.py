import asyncio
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


async def upload_document(page, document_name, path_value):
    path = resolve_document(path_value)

    if path is None:
        return False, "Document not found"

    section = page.locator(".rcmFormSection").filter(
        has=page.locator(
            "h2.rcmFormSectionTitle",
            has_text="My Documents",
        )
    )

    if await section.count() != 1:
        return False, "Document section not found"

    # Existing attachment controls may differ
    # from the empty Add a Document tile.
    controls = section.locator("[role='button'], button, a, " ".attachmentBtn")

    matches = []

    for index in range(await controls.count()):
        item = controls.nth(index)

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

        if "add a document" in label.lower() or "upload" in label.lower():
            matches.append(item)

    if len(matches) != 1:
        return False, "Upload control not uniquely identified"

    try:
        await matches[0].click(timeout=4000)

        upload_option = page.get_by_text(
            "Upload from device",
            exact=True,
        )

        if await upload_option.count() != 1:
            return False, "Upload from device unavailable"

        async with page.expect_file_chooser(timeout=5000) as chooser_info:
            await upload_option.click()

        chooser = await chooser_info.value

        await chooser.set_files(str(path))

        await page.wait_for_timeout(1200)

        # Do not assume the website accepted the file.
        filename = page.get_by_text(
            path.name,
            exact=False,
        )

        if await filename.count() > 0:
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
    documents = profile.get("documents", {})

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

        print(f"Generated cover letter: {generated}")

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
