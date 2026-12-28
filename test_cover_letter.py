from automation.cover_letter import generate_cover_letter

pdf_path = generate_cover_letter(
    template_path="documents/SandraBlachier_CoverLetter.docx",
    company="CLEAR",
    position="Engineering Intern",
)

print(f"Generated PDF: {pdf_path}")
