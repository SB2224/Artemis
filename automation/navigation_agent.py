import json

from ollama import AsyncClient

# ==================================================
# CONFIGURATION
# ==================================================

MODEL = "qwen3:4b-instruct"

client = AsyncClient(timeout=45.0)


# ==================================================
# RESPONSE SCHEMA
# ==================================================

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {"selected_id": {"type": ["integer", "null"]}},
    "required": ["selected_id"],
    "additionalProperties": False,
}


# ==================================================
# NAVIGATION AGENT
# ==================================================


async def ask_navigation_agent(question: str) -> str:
    """
    Ask the local AI to identify the next navigation control.

    The AI returns structured JSON.

    This function converts the selected ID into the
    string format expected by application_navigation.py.

    Returns:
        "0", "1", "2", etc. for a selected control.
        "NONE" when no suitable control exists.
    """

    response = await client.chat(
        model=MODEL,
        think=False,
        format=RESPONSE_SCHEMA,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are Artemis's AI navigation decision engine. "
                    "YOUR OBJECTIVE: "
                    "Identify which webpage control should be activated "
                    "next to reach a job application form or applicant "
                    "login page. "
                    "You are responsible only for navigation. "
                    "You must never complete or submit applications. "
                    "DECISION RULES: "
                    "1. Examine the numbered webpage controls provided. "
                    "2. Select the control most likely to advance "
                    "toward starting or continuing a job application. "
                    "3. Strongly prioritize controls labeled "
                    "Apply, Apply Now, Apply for This Job, "
                    "Start Application, or equivalent wording. "
                    "4. Select Continue, Next, or Proceed only when "
                    "the context indicates that the control advances "
                    "the application process. "
                    "5. Select Sign In or Log In only when "
                    "authentication is necessary to continue "
                    "an application. "
                    "6. Never select controls for saving, bookmarking, "
                    "sharing, printing, subscribing, searching, "
                    "or browsing unrelated jobs. "
                    "7. Never select controls that submit a completed "
                    "application, accept cookies, delete information, "
                    "or withdraw an application. "
                    "8. Never invent controls or identifiers. "
                    "Only select an ID explicitly provided. "
                    "9. If multiple controls have the same appropriate "
                    "label, select the lowest numbered suitable control. "
                    "10. If no suitable control exists, select null. "
                    "OUTPUT REQUIREMENTS: "
                    "Return exactly one JSON object containing "
                    "the field selected_id. "
                    "selected_id must contain either an integer "
                    "corresponding to a provided control identifier "
                    "or null. "
                    "Do not include explanations, reasoning, "
                    "commentary, Markdown, or additional fields. "
                    'Valid example: {"selected_id": 1}. '
                    'Uncertain example: {"selected_id": null}.'
                ),
            },
            {
                "role": "user",
                "content": question,
            },
        ],
        options={
            "temperature": 0,
            "num_predict": 64,
            "num_ctx": 2048,
        },
        keep_alive="10m",
    )

    # ==================================================
    # VALIDATE AI RESPONSE
    # ==================================================

    raw = response.message.content or ""

    try:
        data = json.loads(raw)

    except json.JSONDecodeError:
        print(f"AI returned invalid JSON: {raw!r}")
        return "NONE"

    if not isinstance(data, dict):
        print("AI response was not a JSON object.")
        return "NONE"

    selected_id = data.get("selected_id")

    if selected_id is None:
        return "NONE"

    if type(selected_id) is not int:
        print(f"AI returned invalid selected_id: " f"{selected_id!r}")
        return "NONE"

    if selected_id < 0:
        print(f"AI returned negative selected_id: " f"{selected_id}")
        return "NONE"

    return str(selected_id)
