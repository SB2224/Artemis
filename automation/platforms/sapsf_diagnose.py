"""
Artemis SAP SuccessFactors comprehensive diagnostic.

Purpose:
    Discover how the visible SAP interface works.

Tests:
    - Visible section headings
    - Visible field and question labels
    - Accessible roles and names
    - Section expansion
    - Dropdown opening and available options
    - Add controls and repeatable records
    - Document upload interface
    - Frames
    - Before-and-after interaction states

Safety:
    - Never submits an application
    - Never saves an application
    - Never deletes records
    - Never enters fabricated values
    - Never uploads a document
    - May expand sections and create empty records

Entry point:
    diagnose_sapsf(page, profile)
"""

import json
import re
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_DIRECTORY = PROJECT_ROOT / "data"

OUTPUT_DIRECTORY.mkdir(
    parents=True,
    exist_ok=True,
)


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


def clean_error(error):
    return str(error).split("\n")[0][:300]


def add_result(results, name, status, reason, **details):
    results.append(
        {
            "test": name,
            "status": status,
            "reason": reason,
            **details,
        }
    )


async def inspect_dom(page):
    """
    Inspect the actual rendered interface.

    Do not rely on SAP-specific element IDs.
    Do not retrieve personal field values.
    """

    return await page.evaluate(r"""
        () => {
            const clean = value =>
                String(value || "")
                    .replace(/\s+/g, " ")
                    .trim();

            const visible = element => {
                if (!element) return false;

                const style = getComputedStyle(element);
                const rect = element.getBoundingClientRect();

                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    style.display !== "none" &&
                    style.visibility !== "hidden"
                );
            };

            const describe = element => {
                if (!element) return null;

                const rect = element.getBoundingClientRect();

                return {
                    tag: element.tagName.toLowerCase(),
                    id: element.id || null,
                    className:
                        typeof element.className === "string"
                            ? element.className.slice(0, 200)
                            : null,
                    text: clean(
                        element.innerText ||
                        element.getAttribute("aria-label") ||
                        element.getAttribute("title")
                    ).slice(0, 250),
                    role: element.getAttribute("role"),
                    ariaLabel: element.getAttribute("aria-label"),
                    ariaControls: element.getAttribute("aria-controls"),
                    ariaExpanded: element.getAttribute("aria-expanded"),
                    ariaHaspopup: element.getAttribute("aria-haspopup"),
                    type: element.getAttribute("type"),
                    htmlFor: element.getAttribute("for"),
                    visible: visible(element),
                    disabled: Boolean(element.disabled),
                    readOnly: Boolean(element.readOnly),
                    populated: Boolean(
                        "value" in element &&
                        String(element.value || "").trim()
                    ),
                    bounds: {
                        x: Math.round(rect.x),
                        y: Math.round(rect.y),
                        width: Math.round(rect.width),
                        height: Math.round(rect.height)
                    }
                };
            };

            const sections = [
                ...document.querySelectorAll(
                    ".rcmFormSection"
                )
            ].map(section => {
                const heading = section.querySelector(
                    "h2.rcmFormSectionTitle"
                );

                return {
                    heading: clean(heading?.innerText),
                    headingElement: describe(heading),
                    sectionElement: describe(section),
                    visibleControls: [
                        ...section.querySelectorAll(
                            "input, textarea, select, " +
                            "button, a, [role='button'], " +
                            "[role='combobox']"
                        )
                    ]
                    .filter(visible)
                    .map(describe),
                    labels: [
                        ...section.querySelectorAll("label")
                    ].map(label => ({
                        text: clean(label.innerText),
                        element: describe(label),
                        target: label.htmlFor
                            ? describe(
                                document.getElementById(
                                    label.htmlFor
                                )
                            )
                            : null
                    }))
                };
            });

            const interactive = [
                ...document.querySelectorAll(
                    "button, a, input, select, textarea, " +
                    "[role='button'], [role='combobox'], " +
                    "[role='option'], [role='listbox'], " +
                    "[tabindex], [onclick], " +
                    ".attachmentBtn"
                )
            ]
            .filter(visible)
            .map(describe);

            const questions = [
                ...document.querySelectorAll(
                    ".rcmFormQuestionLabel"
                )
            ].map(element => ({
                text: clean(element.innerText),
                element: describe(element),
                parent: describe(element.parentElement)
            }));

            return {
                title: document.title,
                sections,
                interactive,
                questions,
                frameCount:
                    document.querySelectorAll("iframe").length
            };
        }
        """)


async def accessibility_snapshot(page):
    """
    Capture the accessibility representation.

    If unsupported, report UNKNOWN instead of
    pretending that the accessibility tree is empty.
    """

    try:
        snapshot = await page.locator("body").aria_snapshot()

        return {
            "status": "PASS",
            "snapshot": snapshot,
        }

    except Exception as error:
        return {
            "status": "UNKNOWN",
            "reason": clean_error(error),
        }


async def inspect_frames(page):
    frames = []

    for frame in page.frames:
        try:
            frames.append(
                {
                    "name": frame.name,
                    "url": frame.url,
                    "is_main": frame == page.main_frame,
                    "body_available": (await frame.locator("body").count()) > 0,
                }
            )

        except Exception as error:
            frames.append(
                {
                    "status": "UNKNOWN",
                    "reason": clean_error(error),
                }
            )

    return frames


async def inspect_sections(page, results):
    """
    Discover and expand sections using their
    displayed titles.
    """

    initial = await inspect_dom(page)

    names = []

    for section in initial["sections"]:
        name = section["heading"]

        if name and name not in names:
            names.append(name)

    for name in names:
        test_name = f"Section: {name}"

        try:
            section = page.locator(".rcmFormSection").filter(
                has=page.locator(
                    "h2.rcmFormSectionTitle",
                    has_text=name,
                )
            )

            if await section.count() != 1:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Section not uniquely identified",
                    matches=await section.count(),
                )
                continue

            before = await section.locator(
                "input:visible, " "textarea:visible, " "select:visible"
            ).count()

            if before > 0:
                add_result(
                    results,
                    test_name,
                    "PASS",
                    "Section already expanded",
                    visible_before=before,
                )
                continue

            heading = section.locator("h2.rcmFormSectionTitle")

            if await heading.count() != 1:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Heading not uniquely identified",
                )
                continue

            try:
                await heading.click(timeout=4000)

            except Exception as error:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Heading click unavailable",
                    error=clean_error(error),
                )
                continue

            await page.wait_for_timeout(500)

            after = await section.locator(
                "input:visible, " "textarea:visible, " "select:visible"
            ).count()

            add_result(
                results,
                test_name,
                "PASS" if after > before else "UNKNOWN",
                (
                    "Visible controls increased"
                    if after > before
                    else "No increase in visible form controls"
                ),
                visible_before=before,
                visible_after=after,
            )

        except Exception as error:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                clean_error(error),
            )


async def inspect_dropdowns(page, results):
    """
    Discover comboboxes by accessible role.

    Open each visible combobox and record what
    actually appears.

    Do not select an option or change its value.
    """

    comboboxes = page.get_by_role("combobox")

    count = await comboboxes.count()

    for index in range(count):
        test_name = f"Combobox {index + 1}"

        try:
            box = comboboxes.nth(index)

            if not await box.is_visible():
                continue

            before = await box.evaluate("""element => ({
                    ariaLabel: element.getAttribute("aria-label"),
                    ariaControls: element.getAttribute("aria-controls"),
                    ariaExpanded: element.getAttribute("aria-expanded"),
                    populated: Boolean(element.value)
                })""")

            name = before.get("ariaLabel") or test_name

            before_dom = await inspect_dom(page)

            try:
                await box.click(timeout=4000)

            except Exception as error:
                add_result(
                    results,
                    f"Dropdown: {name}",
                    "UNKNOWN",
                    "Click unsuccessful",
                    error=clean_error(error),
                    before=before,
                )
                continue

            await page.wait_for_timeout(500)

            after = await box.evaluate("""element => ({
                    ariaLabel: element.getAttribute("aria-label"),
                    ariaControls: element.getAttribute("aria-controls"),
                    ariaExpanded: element.getAttribute("aria-expanded"),
                    populated: Boolean(element.value)
                })""")

            after_dom = await inspect_dom(page)

            visible_options = [
                item
                for item in after_dom["interactive"]
                if item.get("role") == "option"
            ]

            visible_listboxes = [
                item
                for item in after_dom["interactive"]
                if item.get("role") == "listbox"
            ]

            opened = (
                after.get("ariaExpanded") == "true"
                or len(visible_options) > 0
                or len(visible_listboxes) > 0
            )

            add_result(
                results,
                f"Dropdown: {name}",
                "PASS" if opened else "UNKNOWN",
                (
                    "Dropdown opening observed"
                    if opened
                    else "Click occurred but opening not confirmed"
                ),
                before=before,
                after=after,
                visible_options=visible_options,
                visible_listboxes=visible_listboxes,
                interactive_before=len(before_dom["interactive"]),
                interactive_after=len(after_dom["interactive"]),
            )

            try:
                await box.press("Escape", timeout=2000)

            except Exception:
                pass

        except Exception as error:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                clean_error(error),
            )


async def inspect_add_controls(page, results):
    """
    Investigate Add controls inside repeatable sections.

    The program must not assume Add is a button.
    """

    target_sections = [
        "External Work Experience",
        "Geographic Mobility",
        "Formal Education",
    ]

    for name in target_sections:
        test_name = f"Add control: {name}"

        try:
            section = page.locator(".rcmFormSection").filter(
                has=page.locator(
                    "h2.rcmFormSectionTitle",
                    has_text=name,
                )
            )

            if await section.count() != 1:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Section unavailable",
                )
                continue

            before_dom = await inspect_dom(page)

            candidates = section.locator(
                "button, a, [role='button'], " "[tabindex], [onclick]"
            )

            matches = []

            for index in range(await candidates.count()):
                candidate = candidates.nth(index)

                if not await candidate.is_visible():
                    continue

                description = await candidate.evaluate("""element => ({
                        tag: element.tagName.toLowerCase(),
                        text: (
                            element.innerText ||
                            element.getAttribute("aria-label") ||
                            element.getAttribute("title") ||
                            ""
                        ).trim(),
                        role: element.getAttribute("role"),
                        className: element.className
                    })""")

                if normalize(description["text"]) == "add":
                    matches.append(
                        {
                            "locator": candidate,
                            "description": description,
                        }
                    )

            if len(matches) != 1:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Visible Add control not uniquely identified",
                    candidates=[item["description"] for item in matches],
                    all_visible_controls=(
                        next(
                            (
                                item["visibleControls"]
                                for item in before_dom["sections"]
                                if item["heading"] == name
                            ),
                            [],
                        )
                    ),
                )
                continue

            before_count = await section.locator("input, textarea, select").count()

            try:
                await matches[0]["locator"].click(timeout=4000)

            except Exception as error:
                add_result(
                    results,
                    test_name,
                    "UNKNOWN",
                    "Add click unsuccessful",
                    error=clean_error(error),
                )
                continue

            await page.wait_for_timeout(600)

            after_count = await section.locator("input, textarea, select").count()

            after_dom = await inspect_dom(page)

            created = after_count > before_count

            add_result(
                results,
                test_name,
                "PASS" if created else "UNKNOWN",
                (
                    "Additional form controls appeared"
                    if created
                    else "No additional controls confirmed"
                ),
                before_count=before_count,
                after_count=after_count,
                clicked_control=matches[0]["description"],
                section_after=next(
                    (item for item in after_dom["sections"] if item["heading"] == name),
                    None,
                ),
            )

        except Exception as error:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                clean_error(error),
            )


async def inspect_upload(page, results):
    """
    Investigate the visible document interface.

    Does not select or upload a file.
    """

    test_name = "Document upload"

    try:
        section = page.locator(".rcmFormSection").filter(
            has=page.locator(
                "h2.rcmFormSectionTitle",
                has_text="My Documents",
            )
        )

        if await section.count() != 1:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                "My Documents section unavailable",
            )
            return

        before = await inspect_dom(page)

        controls = section.locator(
            "button, a, [role='button'], " ".attachmentBtn, [tabindex]"
        )

        candidates = []

        for index in range(await controls.count()):
            control = controls.nth(index)

            if not await control.is_visible():
                continue

            description = await control.evaluate("""element => ({
                    tag: element.tagName.toLowerCase(),
                    text: (
                        element.innerText ||
                        element.getAttribute("aria-label") ||
                        element.getAttribute("title") ||
                        ""
                    ).trim(),
                    className: element.className,
                    role: element.getAttribute("role")
                })""")

            candidates.append(
                {
                    "locator": control,
                    "description": description,
                }
            )

        upload_candidates = [
            item
            for item in candidates
            if (
                "attachmentBtn" in str(item["description"]["className"])
                or "document" in normalize(item["description"]["text"])
                or "upload" in normalize(item["description"]["text"])
            )
        ]

        if len(upload_candidates) != 1:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                "Upload trigger not uniquely identified",
                candidates=[item["description"] for item in candidates],
            )
            return

        try:
            await upload_candidates[0]["locator"].click(timeout=4000)

        except Exception as error:
            add_result(
                results,
                test_name,
                "UNKNOWN",
                "Upload trigger click unsuccessful",
                error=clean_error(error),
            )
            return

        await page.wait_for_timeout(500)

        after = await inspect_dom(page)

        upload_options = [
            item
            for item in after["interactive"]
            if (
                "upload" in normalize(item["text"])
                or "device" in normalize(item["text"])
                or item["type"] == "file"
            )
        ]

        add_result(
            results,
            test_name,
            "PASS" if upload_options else "UNKNOWN",
            (
                "Upload-related controls observed"
                if upload_options
                else "Upload interface not confirmed"
            ),
            clicked_control=upload_candidates[0]["description"],
            upload_options=upload_options,
            interactive_before=len(before["interactive"]),
            interactive_after=len(after["interactive"]),
        )

    except Exception as error:
        add_result(
            results,
            test_name,
            "UNKNOWN",
            clean_error(error),
        )


async def diagnose_sapsf(page, profile):
    """
    One comprehensive SAP interface discovery run.

    Never submits an application.
    """

    print("\n" + "=" * 60)
    print("ARTEMIS SAP ACCESSIBILITY DIAGNOSTIC")
    print("=" * 60)

    results = []

    report = {
        "diagnostic": "SAP Accessibility Discovery",
        "timestamp": datetime.now().isoformat(),
        "submission": "NOT ATTEMPTED",
        "save": "NOT ATTEMPTED",
        "upload": "NOT ATTEMPTED",
        "tests": results,
    }

    print("\nInspecting initial interface...")

    try:
        report["initial_dom"] = await inspect_dom(page)

    except Exception as error:
        report["initial_dom_error"] = clean_error(error)

    print("Inspecting frames...")

    report["frames"] = await inspect_frames(page)

    print("Inspecting accessibility tree...")

    report["initial_accessibility"] = await accessibility_snapshot(page)

    print("Testing section expansion...")

    await inspect_sections(page, results)

    print("Inspecting expanded interface...")

    try:
        report["expanded_dom"] = await inspect_dom(page)

    except Exception as error:
        report["expanded_dom_error"] = clean_error(error)

    report["expanded_accessibility"] = await accessibility_snapshot(page)

    print("Testing dropdown opening...")

    await inspect_dropdowns(page, results)

    print("Testing repeatable sections...")

    await inspect_add_controls(page, results)

    print("Inspecting document upload interface...")

    await inspect_upload(page, results)

    print("Capturing final interface...")

    try:
        report["final_dom"] = await inspect_dom(page)

    except Exception as error:
        report["final_dom_error"] = clean_error(error)

    report["final_accessibility"] = await accessibility_snapshot(page)

    report["PASS"] = sum(item["status"] == "PASS" for item in results)

    report["FAIL"] = sum(item["status"] == "FAIL" for item in results)

    report["UNKNOWN"] = sum(item["status"] == "UNKNOWN" for item in results)

    output_path = OUTPUT_DIRECTORY / "sapsf_accessibility_diagnostic.json"

    try:
        output_path.write_text(
            json.dumps(
                report,
                indent=2,
                ensure_ascii=False,
                default=str,
            ),
            encoding="utf-8",
        )

        print(f"\nDetailed report saved: {output_path}")

    except Exception as error:
        print(
            "Could not save detailed report:",
            clean_error(error),
        )

    print("\n" + "=" * 60)
    print("DIAGNOSTIC RESULTS")
    print("=" * 60)

    for item in results:
        print(f"[{item['status']}] " f"{item['test']}: " f"{item['reason']}")

    print("\nSUMMARY")
    print(f"PASS: {report['PASS']}")
    print(f"FAIL: {report['FAIL']}")
    print(f"UNKNOWN: {report['UNKNOWN']}")

    print("\nSUBMISSION: NOT ATTEMPTED")
    print("SAVE: NOT ATTEMPTED")
    print("UPLOAD: NOT ATTEMPTED")

    print("=" * 60)

    return report
