from playwright.async_api import Page


async def process_greenhouse(page: Page):
    print("Greenhouse automation module activated.")
    print(f"Processing Greenhouse application: {page.url}")