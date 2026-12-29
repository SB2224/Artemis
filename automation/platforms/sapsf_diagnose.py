import json
import re
from pathlib import Path

from automation.platforms.sapsf_answers import (
    find_standard_answer,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------
# Helpers
# --------------------------------------------------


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


def print_json(value):
    print(
        json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            default=str,
        )
    )


def get_object(profile, key):
    value = profile.get(key, {})

    if isinstance(value, dict):
        return value

    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                return item

    return {}


def value_status(value):
    if value is None:
        return "MISSING"

    if isinstance(value, str):
        return "PRESENT" if value.strip() else "EMPTY"

    if isinstance(value, list):
        return f"LIST ({len(value)} items)"

    if isinstance(value, dict):
        return f"OBJECT ({len(value)} keys)"

    return "PRESENT"


# --------------------------------------------------
# Profile Diagnostics
# --------------------------------------------------


def inspect_profile(profile):
    """
    Report available keys without printing
    personal information or credentials.
    """

    sections = [
        "personal_information",
        "academic_information",
        "education",
        "work_conditions",
        "employment_history",
        "documents",
    ]

    result = {}

    for section in sections:
        value = profile.get(section)

        if isinstance(value, dict):
            result[section] = {key: value_status(item) for key, item in value.items()}

        elif isinstance(value, list):
            result[section] = {
                "type": "list",
                "count": len(value),
                "records": [
                    {key: value_status(item) for key, item in record.items()}
                    for record in value
                    if isinstance(record, dict)
                ],
            }

        else:
            result[section] = {"status": value_status(value)}

    return result


# --------------------------------------------------
# Profile Mapping Diagnostics
# --------------------------------------------------


def inspect_profile_mappings(profile):
    """
    Check whether the current standard-field
    answer function recognizes stored values.

    Does not print the values themselves.
    """

    labels = [
        "Legal First Name",
        "Legal Middle Name",
        "Legal Last Name",
        "Preferred First Name",
        "Email Address",
        "Primary Phone",
        "Alternative Phone",
        "Address line 1",
        "Address line 2",
        "City",
        "Postal Zip Code",
        "Country of Residence",
        "Province/State",
        "School",
        "Major",
        "Degree",
        "Willing to Relocate",
    ]

    results = []

    for label in labels:
        try:
            answer = find_standard_answer(
                label,
                profile,
            )

            results.append(
                {
                    "field": label,
                    "answer_available": answer is not None,
                    "status": ("MAPPED" if answer is not None else "NO MAPPED VALUE"),
                }
            )

        except Exception as error:
            results.append(
                {
                    "field": label,
                    "status": "ERROR",
                    "error": type(error).__name__,
                }
            )

    return results


# --------------------------------------------------
# Document Diagnostics
# --------------------------------------------------


def inspect_documents(profile):
    """
    Check document paths and generated PDFs.

    Does not generate or upload documents.
    """

    documents = get_object(
        profile,
        "documents",
    )

    result = {}

    for key in [
        "resume",
        "cover_letter",
        "transcript",
    ]:
        value = documents.get(key)

        if not value:
            result[key] = {
                "configured": False,
                "exists": False,
            }
            continue

        path = Path(value)

        if not path.is_absolute():
            path = PROJECT_ROOT / path

        path = path.resolve()

        result[key] = {
            "configured": True,
            "exists": path.is_file(),
            "extension": path.suffix.lower(),
            "path": str(path),
        }

    output_directory = PROJECT_ROOT / "data" / "cover_letters"

    generated = []

    if output_directory.is_dir():
        generated = sorted(
            output_directory.glob("*.pdf"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )

    result["generated_cover_letters"] = {
        "directory": str(output_directory),
        "directory_exists": output_directory.is_dir(),
        "count": len(generated),
        "recent_files": [
            {
                "name": path.name,
                "path": str(path),
                "size_bytes": path.stat().st_size,
            }
            for path in generated[:10]
        ],
    }

    return result


# --------------------------------------------------
# Playwright Label Diagnostics
# --------------------------------------------------


async def inspect_label_matching(page):
    """
    Compare exact Playwright label matching
    against actual controls.

    Does not modify any fields.
    """

    labels = [
        "Legal First Name",
        "Legal Last Name",
        "Preferred First Name",
        "Email Address",
        "Primary Phone",
        "Address line 1",
        "City",
        "Postal Zip Code",
        "Country of Residence",
        "Province/State",
        "School",
        "Major",
        "Degree",
        "Company Name",
        "Title",
        "From Date",
        "End Date",
        "Willing to Relocate",
    ]

    results = []

    for label in labels:
        try:
            locator = page.get_by_label(
                label,
                exact=True,
            )

            count = await locator.count()

            visible = 0

            for index in range(count):
                if await locator.nth(index).is_visible():
                    visible += 1

            results.append(
                {
                    "label": label,
                    "matches": count,
                    "visible_matches": visible,
                    "status": (
                        "NOT FOUND"
                        if count == 0
                        else "MULTIPLE MATCHES" if count > 1 else "FOUND"
                    ),
                }
            )

        except Exception as error:
            results.append(
                {
                    "label": label,
                    "status": "ERROR",
                    "error": type(error).__name__,
                }
            )

    return results


# --------------------------------------------------
# Page Structure Diagnostics
# --------------------------------------------------


async def inspect_page_structure(page):
    """
    Inspect the structure of SAP form controls.

    No clicks or field modifications.

    Existing values are represented only
    as empty/non-empty booleans.
    """

    return await page.evaluate(r"""
        () => {
            const clean = value =>
                String(value || "")
                    .replace(/\s+/g, " ")
                    .trim();

            const visible = element => {
                if (!element) return false;

                const rect = element.getBoundingClientRect();
                const style = getComputedStyle(element);

                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    style.display !== "none" &&
                    style.visibility !== "hidden"
                );
            };

            const info = element => {
                if (!element) return null;

                return {
                    tag: element.tagName.toLowerCase(),
                    id: element.id || null,
                    className:
                        typeof element.className === "string"
                            ? element.className.slice(0, 150)
                            : null,
                    role: element.getAttribute("role"),
                    ariaLabel:
                        element.getAttribute("aria-label"),
                    ariaControls:
                        element.getAttribute("aria-controls"),
                    visible: visible(element)
                };
            };

            const fieldLabels = [
                "Legal First Name",
                "Legal Last Name",
                "Preferred First Name",
                "Email Address",
                "Primary Phone",
                "Address line 1",
                "City",
                "Postal Zip Code",
                "Country of Residence",
                "Province/State",
                "School",
                "Major",
                "Degree",
                "Company Name",
                "Title",
                "From Date",
                "End Date",
                "Willing to Relocate",
                "Location Desired"
            ];

            // ----------------------------------
            // Field Structure
            // ----------------------------------

            const controls = [
                ...document.querySelectorAll(
                    "input, textarea, select, [role='combobox']"
                )
            ];

            const fields = [];

            for (const label of fieldLabels) {
                const matchingControls = controls.filter(
                    element => {
                        const aria = clean(
                            element.getAttribute("aria-label")
                        );

                        const labels = element.labels
                            ? [...element.labels]
                                .map(item => clean(item.innerText))
                                .join(" ")
                            : "";

                        return (
                            aria.toLowerCase() === label.toLowerCase() ||
                            labels.toLowerCase() === label.toLowerCase()
                        );
                    }
                );

                const matchingLabels = [
                    ...document.querySelectorAll("label")
                ].filter(
                    element =>
                        clean(element.innerText)
                            .replace(/^\*/, "")
                            .trim()
                            .toLowerCase() === label.toLowerCase()
                );

                fields.push({
                    label,
                    controlCount: matchingControls.length,
                    controls: matchingControls.map(
                        element => ({
                            element: info(element),
                            type:
                                element.getAttribute("type"),
                            required:
                                element.required === true ||
                                element.getAttribute(
                                    "aria-required"
                                ) === "true",
                            hasExistingValue:
                                Boolean(
                                    element.value &&
                                    String(element.value).trim()
                                ),
                            readOnly:
                                element.readOnly === true,
                            parent: info(
                                element.parentElement
                            )
                        })
                    ),
                    labelCount: matchingLabels.length,
                    labels: matchingLabels.map(
                        element => ({
                            element: info(element),
                            htmlFor:
                                element.getAttribute("for"),
                            parent: info(
                                element.parentElement
                            )
                        })
                    )
                });
            }

            // ----------------------------------
            // Add Controls
            // ----------------------------------

            const addControls = [
                ...document.querySelectorAll(
                    "a, button, [role='button']"
                )
            ]
            .filter(
                element =>
                    /^add$/i.test(
                        clean(element.innerText)
                    )
            )
            .map(element => {
                const ancestors = [];

                let current = element.parentElement;

                for (
                    let index = 0;
                    index < 6 && current;
                    index++
                ) {
                    ancestors.push(info(current));
                    current = current.parentElement;
                }

                return {
                    element: info(element),
                    ancestors
                };
            });

            // ----------------------------------
            // Repeatable Sections
            // ----------------------------------

            const sectionNames = [
                "External Work Experience",
                "Formal Education",
                "Geographic Mobility",
                "Professional Memberships",
                "Certifications/Licenses"
            ];

            const repeatableSections = [];

            for (const name of sectionNames) {
                const headings = [
                    ...document.querySelectorAll(
                        "h1, h2, h3, h4, " +
                        "[class*='header'], " +
                        "[class*='Header']"
                    )
                ];

                const matching = headings.filter(
                    element =>
                        clean(element.innerText)
                            .toLowerCase() === name.toLowerCase()
                );

                repeatableSections.push({
                    name,
                    headings: matching.map(
                        heading => ({
                            heading: info(heading),
                            parent: info(
                                heading.parentElement
                            ),
                            grandparent: info(
                                heading.parentElement
                                    ?.parentElement
                            )
                        })
                    )
                });
            }

            // ----------------------------------
            // Date Controls
            // ----------------------------------

            const dateControls = controls.filter(
                element => {
                    const label = clean(
                        element.getAttribute("aria-label")
                    );

                    return (
                        /date/i.test(label) ||
                        element.type === "date"
                    );
                }
            ).map(
                element => ({
                    element: info(element),
                    type:
                        element.getAttribute("type"),
                    hasExistingValue:
                        Boolean(
                            element.value &&
                            String(element.value).trim()
                        ),
                    readOnly:
                        element.readOnly === true,
                    parent: info(
                        element.parentElement
                    )
                })
            );

            // ----------------------------------
            // Upload Controls
            // ----------------------------------

            const uploadControls = [
                ...document.querySelectorAll(
                    "a, button, [role='button'], " +
                    "input[type='file'], " +
                    "[title], [aria-label]"
                )
            ]
            .filter(element => {
                const text = clean(
                    element.innerText ||
                    element.getAttribute("aria-label") ||
                    element.getAttribute("title")
                );

                return (
                    text.length < 150 &&
                    /add a document|resume\/cv|cover letter|upload from device/i
                        .test(text)
                );
            })
            .map(element => ({
                text: clean(
                    element.innerText ||
                    element.getAttribute("aria-label") ||
                    element.getAttribute("title")
                ).slice(0, 150),
                element: info(element),
                parent: info(
                    element.parentElement
                ),
                grandparent: info(
                    element.parentElement
                        ?.parentElement
                )
            }));

            return {
                fields,
                addControls,
                repeatableSections,
                dateControls,
                uploadControls
            };
        }
        """)


# --------------------------------------------------
# Main Diagnostic
# --------------------------------------------------


async def diagnose_sapsf(page, profile):
    """
    Diagnose current SAP form-completion failures.

    Does not modify the application.
    """

    print("\n" + "=" * 60)
    print("SAP SUCCESSFACTORS FAILURE DIAGNOSTIC")
    print("=" * 60)

    print("\n1. PROFILE STRUCTURE")
    print("--------------------")
    print_json(inspect_profile(profile))

    print("\n2. PROFILE FIELD MAPPINGS")
    print("-------------------------")
    mappings = inspect_profile_mappings(profile)
    print_json(mappings)

    print("\n3. DOCUMENT PATHS")
    print("-----------------")
    print_json(inspect_documents(profile))

    print("\n4. PLAYWRIGHT LABEL MATCHING")
    print("----------------------------")
    labels = await inspect_label_matching(page)
    print_json(labels)

    print("\n5. ACTUAL PAGE STRUCTURE")
    print("------------------------")
    structure = await inspect_page_structure(page)
    print_json(structure)

    print("\n6. DIAGNOSTIC SUMMARY")
    print("---------------------")

    summary = {
        "employment_records": (
            len(profile.get("employment_history", []))
            if isinstance(
                profile.get("employment_history"),
                list,
            )
            else 0
        ),
        "profile_mapping_failures": [
            item["field"] for item in mappings if item.get("status") != "MAPPED"
        ],
        "playwright_label_failures": [
            item["label"] for item in labels if item.get("status") != "FOUND"
        ],
        "add_controls_found": len(structure["addControls"]),
        "repeatable_sections_found": len(structure["repeatableSections"]),
        "date_controls_found": len(structure["dateControls"]),
        "upload_controls_found": len(structure["uploadControls"]),
    }

    print_json(summary)

    print("\nNo application fields were modified.")
    print("No documents were uploaded.")
    print("No application was submitted.")

    print("=" * 60)

    return summary
