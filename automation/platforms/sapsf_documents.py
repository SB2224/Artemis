import re
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def resolve_document(value):
    if not value:
        return None

    path = Path(value)

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    path = path.resolve()

    return path if path.is_file() else None


def record_success(report, name):
    report["filled_fields"].append(name)
    print(f"  PASS: {name}")


def record_failure(report, name, reason):
    report["attention_fields"].append(f"{name}: {reason}")
    print(f"  FAIL: {name}: {reason}")


def record_skip(report, name, reason):
    report["skipped_questions"].append(f"{name}: {reason}")
    print(f"  SKIP: {name}: {reason}")


async def upload_file(page, path, report, name):
    if path is None:
        record_failure(report, name, "Document not found")
        return False

    try:
        upload = page.get_by_role(
            "button",
            name="Upload from Device",
        )

        await upload.set_input_files(
            str(path),
            timeout=10000,
        )

        filename = page.get_by_text(
            path.name,
            exact=False,
        )

        await filename.first.wait_for(
            state="visible",
            timeout=10000,
        )

        record_success(report, name)
        return True

    except Exception as error:
        record_failure(
            report,
            name,
            f"{type(error).__name__}: {error}",
        )
        return False


async def replace_resume(page, path, report):
    print("\nRESUME")

    if path is None:
        record_failure(report, "Resume/CV", "Document not found")
        return

    try:
        # Open the resume attachment control.
        await page.locator('span.addAttachments.glyphicon-pencil[role="button"]').click(
            timeout=15000
        )

        # Existing resume does not block replacement.
        await upload_file(
            page,
            path,
            report,
            "Resume/CV",
        )

    except Exception as error:
        record_failure(
            report,
            "Resume/CV",
            f"{type(error).__name__}: {error}",
        )


async def replace_cover_letter(page, path, report):
    print("\nCOVER LETTER")

    if path is None:
        record_failure(report, "Cover Letter", "Document not found")
        return

    try:
        delete = page.get_by_role(
            "button",
            name="Cover Letter Delete document",
        )

        if await delete.count() == 1:
            await delete.click(timeout=5000)

            await page.get_by_role(
                "button",
                name="OK",
                exact=True,
            ).click(timeout=5000)

        await page.get_by_role(
            "button",
            name="Cover Letter Attach a Cover",
        ).click(timeout=5000)

        await upload_file(
            page,
            path,
            report,
            "Cover Letter",
        )

    except Exception as error:
        record_failure(
            report,
            "Cover Letter",
            f"{type(error).__name__}: {error}",
        )


async def replace_transcript(page, path, report):
    print("\nTRANSCRIPT")

    if path is None:
        record_failure(report, "Transcript", "Document not found")
        return

    try:
        # Check for an existing transcript.
        existing = page.get_by_role(
            "button",
            name=re.compile(
                r"Delete document.*Transcript\.pdf",
                re.IGNORECASE,
            ),
        )

        if await existing.count() == 1:
            await existing.click(timeout=5000)

            await page.get_by_role(
                "button",
                name="OK",
                exact=True,
            ).click(timeout=5000)

        else:
            transcript_text = page.get_by_text(
                re.compile(
                    r"Transcript.*\.pdf",
                    re.IGNORECASE,
                )
            )

            if await transcript_text.count() > 0:
                record_failure(
                    report,
                    "Transcript",
                    "Existing transcript found; deletion control not identified",
                )
                return

        await page.get_by_role(
            "button",
            name="Additional Document Add a",
        ).click(timeout=5000)

        await upload_file(
            page,
            path,
            report,
            "Transcript",
        )

    except Exception as error:
        record_failure(
            report,
            "Transcript",
            f"{type(error).__name__}: {error}",
        )


async def process_documents(page, profile, report):
    print("\nDOCUMENTS")

    documents = profile.get("documents", {})

    if not isinstance(documents, dict):
        record_failure(
            report,
            "Documents",
            "Invalid configuration",
        )
        return

    resume = resolve_document(documents.get("resume"))

    cover_letter = resolve_document(documents.get("cover_letter"))

    transcript = resolve_document(documents.get("transcript"))

    await replace_resume(
        page,
        resume,
        report,
    )

    if documents.get("cover_letter"):
        await replace_cover_letter(
            page,
            cover_letter,
            report,
        )
    else:
        record_skip(
            report,
            "Cover Letter",
            "No configured cover letter",
        )

    if documents.get("transcript"):
        await replace_transcript(
            page,
            transcript,
            report,
        )
    else:
        record_skip(
            report,
            "Transcript",
            "No configured transcript",
        )
