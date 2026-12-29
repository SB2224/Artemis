import re
from pathlib import Path

from automation.cover_letter import generate_cover_letter

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------
# Helpers
# --------------------------------------------------


def resolve_document(path_value):
    if not path_value:
        return None

    path = Path(path_value)

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    path = path.resolve()

    return path if path.is_file() else None


# --------------------------------------------------
# Upload Document
# --------------------------------------------------


async def upload_document(
    page,
    label,
    path_value,
):
    """
    Upload a document through SAP's upload menu.

    Does not assume the file input exists
    before the upload menu is opened.
    """

    path = resolve_document(path_value)

    if path is None:
        return False

    try:
        # Find the relevant document area.
        document_label = page.get_by_text(
            label,
            exact=True,
        )

        if await document_label.count() != 1:
            return False

        container = document_label.locator(
            "xpath=ancestor::*" "[.//*[contains(text(),'Add a Document')]]"
        ).first

        if await container.count() != 1:
            return False

        add_button = container.get_by_text(
            "Add a Document",
            exact=True,
        )

        if await add_button.count() != 1:
            return False

        await add_button.click(
            timeout=4000,
        )

        upload_option = page.get_by_text(
            "Upload from device",
            exact=True,
        )

        if await upload_option.count() != 1:
            return False

        # Some SAP upload controls open a file chooser.
        async with page.expect_file_chooser(
            timeout=5000,
        ) as chooser_info:
            await upload_option.click()

        chooser = await chooser_info.value

        await chooser.set_files(str(path))

        # File selection succeeded.
        # Confirm attachment separately.
        return True

    except Exception:
        return False


# --------------------------------------------------
# Document Processing
# --------------------------------------------------


async def process_documents(
    page,
    profile,
    report,
    company=None,
    position=None,
):
    """
    Process available application documents.
    """

    documents = profile.get(
        "documents",
        {},
    )

    resume = documents.get("resume")

    if resume:
        success = await upload_document(
            page,
            "Resume/CV",
            resume,
        )

        if success:
            report["filled_fields"].append("Resume/CV: File selected")
        else:
            report["attention_fields"].append("Resume/CV: Upload not confirmed")

    template = documents.get("cover_letter")

    if template and company and position:
        try:
            generated = generate_cover_letter(
                template_path=template,
                company=company,
                position=position,
            )

            success = await upload_document(
                page,
                "Cover Letter",
                generated,
            )

            if success:
                report["filled_fields"].append("Cover Letter: File selected")
            else:
                report["attention_fields"].append("Cover Letter: Upload not confirmed")

        except Exception:
            report["attention_fields"].append("Cover Letter: Generation failed")

    elif template:
        report["attention_fields"].append(
            "Cover Letter: Company or position unavailable"
        )
