from playwright.async_api import Page


async def process_greenhouse(page: Page, profile: dict):
    print("Greenhouse received the personal profile.")
    print("\nGreenhouse automation module activated.")
    print(f"Processing Greenhouse application: {page.url}")

    fields = page.locator('input:not([aria-hidden="true"]), select, textarea')

    field_count = await fields.count()

    print(f"\nFound {field_count} form elements:\n")

    for index in range(field_count):
        field = fields.nth(index)

        details = await field.evaluate("""
            (element) => {
                const tag = element.tagName.toLowerCase();

                const id = element.id || null;
                const name = element.name || null;
                const role = element.getAttribute("role");

                const type =
                    role === "combobox"
                        ? "dropdown"
                        : element.type || null;

                // Find associated label
                let label = null;

                if (element.labels && element.labels.length > 0) {
                    label = element.labels[0].innerText.trim();
                }

                if (!label && id) {
                    const associatedLabel = document.querySelector(
                        `label[for="${CSS.escape(id)}"]`
                    );

                    if (associatedLabel) {
                        label = associatedLabel.innerText.trim();
                    }
                }

                // Check accessibility attributes
                if (!label) {
                    label = element.getAttribute("aria-label");
                }

                // Check placeholder
                if (!label) {
                    label = element.getAttribute("placeholder");
                }

                // Check visibility
                const style = window.getComputedStyle(element);

                const visible =
                    style.display !== "none" &&
                    style.visibility !== "hidden" &&
                    element.getClientRects().length > 0;

                // Check required status
                const required =
                    element.required ||
                    element.getAttribute("aria-required") === "true";

                // Retrieve dropdown options
                let options = [];

                if (tag === "select") {
                    options = Array.from(element.options).map(option => ({
                        value: option.value,
                        text: option.text.trim()
                    }));
                }

                return {
                    tag,
                    type,
                    id,
                    name,
                    label,
                    required,
                    visible,
                    options
                };
            }
        """)

        print(f"Field {index + 1}:")
        print(f"  Label: {details['label']}")
        print(f"  Tag: {details['tag']}")
        print(f"  Type: {details['type']}")
        print(f"  Name: {details['name']}")
        print(f"  ID: {details['id']}")
        print(f"  Required: {details['required']}")
        print(f"  Visible: {details['visible']}")

        if details["type"] == "dropdown" and details["visible"]:
            field_id = details["id"]

            if field_id:
                await field.click()

                options = page.get_by_role("option")
                option_count = await options.count()
                if option_count == 0:
                    details["type"] = "text_or_searchable_dropdown"
                    print("  Classification: text_or_searchable_dropdown")

                print(f"  Dropdown options ({option_count}):")

                for option_index in range(option_count):
                    option = options.nth(option_index)
                    option_text = await option.inner_text()

                    print(f"    - {option_text}")

                await field.press("Escape")

        elif details["options"]:
            print("  Options:")

            for option in details["options"]:
                print(f"    - {option['text']} ({option['value']})")

        print()
        if details["id"] is None:
            diagnostic = await field.evaluate("""
                (element) => {
                    const parent = element.parentElement;

                    return {
                        outerHTML: element.outerHTML,
                        parentHTML: parent ? parent.outerHTML.slice(0, 2000) : null,
                        role: element.getAttribute("role"),
                        ariaExpanded: element.getAttribute("aria-expanded"),
                        ariaControls: element.getAttribute("aria-controls"),
                        ariaAutocomplete: element.getAttribute("aria-autocomplete"),
                        parentRole: parent ? parent.getAttribute("role") : null
                    };
                }
            """)

            print("  DROPDOWN DIAGNOSTIC:")
            print(f"    Role: {diagnostic['role']}")
            print(f"    ARIA Expanded: {diagnostic['ariaExpanded']}")
            print(f"    ARIA Controls: {diagnostic['ariaControls']}")
            print(f"    ARIA Autocomplete: {diagnostic['ariaAutocomplete']}")
            print(f"    Parent Role: {diagnostic['parentRole']}")
            print(f"    HTML: {diagnostic['outerHTML']}")
            print(f"    Parent HTML: {diagnostic['parentHTML']}")
            print()
