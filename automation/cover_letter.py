import os
import re

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pythoncom
import win32com.client

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------
# Cover Letter Generation
# --------------------------------------------------


def generate_cover_letter(template_path, company, position):
    """
    Customize a Word cover letter and export it as PDF.

    Replaces:
        {company}
        {position}

    Returns:
        Path to the generated PDF.
    """

    template_path = Path(template_path)

    if not template_path.is_absolute():
        template_path = PROJECT_ROOT / template_path

    template_path = template_path.resolve()

    if not template_path.is_file():
        raise FileNotFoundError(f"Cover letter template not found: {template_path}")

    if template_path.suffix.lower() != ".docx":
        raise ValueError("Cover letter template must be a .docx file.")

    if not company or not position:
        raise ValueError("Company and position are required.")

    # ----------------------------------------------
    # Output Directory
    # ----------------------------------------------

    output_directory = PROJECT_ROOT / "data" / "cover_letters"

    output_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    filename = f"{company}_{position}_CoverLetter"

    filename = re.sub(
        r'[<>:"/\\|?*\x00-\x1f]',
        "_",
        filename,
    )

    pdf_path = output_directory / f"{filename}.pdf"

    # ----------------------------------------------
    # Placeholder Values
    # ----------------------------------------------

    replacements = {
        "{company}": str(company),
        "{position}": str(position),
    }

    word = None
    document = None

    pythoncom.CoInitialize()

    try:
        # ------------------------------------------
        # Open Microsoft Word
        # ------------------------------------------

        word = win32com.client.DispatchEx("Word.Application")

        word.Visible = False
        word.DisplayAlerts = 0

        document = word.Documents.Open(
            str(template_path),
            ReadOnly=True,
            AddToRecentFiles=False,
        )

        # ------------------------------------------
        # Replace Placeholders
        # ------------------------------------------

        replacement_counts = {placeholder: 0 for placeholder in replacements}

        for story in document.StoryRanges:
            current_story = story

            while current_story is not None:
                for placeholder, replacement in replacements.items():
                    search_range = current_story.Duplicate

                    find = search_range.Find

                    find.ClearFormatting()
                    find.Replacement.ClearFormatting()

                    find.Text = placeholder
                    find.Forward = True
                    find.Wrap = 0
                    find.MatchCase = True
                    find.MatchWholeWord = False
                    find.MatchWildcards = False

                    while find.Execute():
                        replacement_counts[placeholder] += 1

                        search_range.Text = replacement

                        search_range.SetRange(
                            search_range.End,
                            current_story.End,
                        )

                current_story = current_story.NextStoryRange

        # ------------------------------------------
        # Verify Replacements
        # ------------------------------------------

        for placeholder, count in replacement_counts.items():
            if count == 0:
                raise ValueError(f"Placeholder not found in template: {placeholder}")

            print(f"Replaced {placeholder}: " f"{count} occurrence(s)")

        # ------------------------------------------
        # Generate PDF
        # ------------------------------------------

        with TemporaryDirectory() as temporary_directory:
            temporary_pdf = Path(temporary_directory) / pdf_path.name

            document.ExportAsFixedFormat(
                OutputFileName=str(temporary_pdf.resolve()),
                ExportFormat=17,
            )

            if not temporary_pdf.is_file():
                raise RuntimeError("PDF was not generated.")

            if temporary_pdf.stat().st_size == 0:
                raise RuntimeError("Generated PDF is empty.")

            # --------------------------------------
            # Overwrite Existing PDF
            # --------------------------------------

            try:
                os.replace(
                    str(temporary_pdf),
                    str(pdf_path),
                )

                print("Existing PDF replaced successfully.")

            except PermissionError:
                # Existing PDF is locked or inaccessible.
                # Save the new version under a unique name.

                unique_name = f"{pdf_path.stem}_{uuid4().hex[:8]}.pdf"

                new_pdf_path = output_directory / unique_name

                os.replace(
                    str(temporary_pdf),
                    str(new_pdf_path),
                )

                pdf_path = new_pdf_path

                print(
                    "Existing PDF could not be overwritten. "
                    "Saved a new version instead."
                )

        # ------------------------------------------
        # Final Verification
        # ------------------------------------------

        if not pdf_path.is_file():
            raise RuntimeError("Final PDF file was not found.")

        if pdf_path.stat().st_size == 0:
            raise RuntimeError("Final PDF file is empty.")

        print("\nCover letter generated successfully.")
        print(f"Company: {company}")
        print(f"Position: {position}")
        print(f"PDF: {pdf_path}")

        return pdf_path

    finally:
        # ------------------------------------------
        # Close Microsoft Word
        # ------------------------------------------

        try:
            if document is not None:
                document.Close(SaveChanges=False)

            if word is not None:
                word.Quit()

        finally:
            pythoncom.CoUninitialize()
