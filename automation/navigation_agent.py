import json
from ollama import AsyncClient

# ==================================================
# CONFIGURATION
# ==================================================

MODEL = "qwen3:4b-instruct"

client = AsyncClient(timeout=45.0)


# ==================================================
# NAVIGATION STATES
# ==================================================

STAGES = {
    "JOB_LISTING",
    "LOGIN",
    "ACCOUNT_CREATION",
    "APPLICATION_FORM",
    "REVIEW",
    "COMPLETED",
    "UNKNOWN",
}

ACTIONS = {
    "NAVIGATE",
    "LOGIN",
    "FILL_FORM",
    "REVIEW",
    "STOP",
}

# Progress is tracked separately for each application.
_application_progress = {}


# ==================================================
# RESPONSE SCHEMAS
# ==================================================

CONTROL_SCHEMA = {
    "type": "object",
    "properties": {
        "selected_id": {
            "type": ["integer", "null"],
        },
    },
    "required": ["selected_id"],
    "additionalProperties": False,
}

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "stage": {
            "type": "string",
            "enum": sorted(STAGES),
        },
        "action": {
            "type": "string",
            "enum": sorted(ACTIONS),
        },
        "selected_id": {
            "type": ["integer", "null"],
        },
        "delegate_to_application_agent": {
            "type": "boolean",
        },
    },
    "required": [
        "stage",
        "action",
        "selected_id",
        "delegate_to_application_agent",
    ],
    "additionalProperties": False,
}


# ==================================================
# PROGRESS TRACKING
# ==================================================


def get_application_progress(application_id):
    """
    Return progress information for one application.
    """

    return _application_progress.setdefault(
        application_id,
        {
            "current_stage": "UNKNOWN",
            "completed_stages": [],
            "last_action": None,
        },
    )


def update_application_progress(
    application_id,
    stage,
    action,
):
    """
    Record the current stage and last action.

    A stage is not marked completed merely because
    the agent selected an action.
    """

    progress = get_application_progress(application_id)

    progress["current_stage"] = stage
    progress["last_action"] = action

    return progress


def mark_stage_completed(application_id, stage):
    """
    Mark a stage completed after external confirmation.
    """

    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")

    progress = get_application_progress(application_id)

    if stage not in progress["completed_stages"]:
        progress["completed_stages"].append(stage)

    return progress


# ==================================================
# AI REQUEST
# ==================================================


async def _ask_ai(system_prompt, question, schema):
    """
    Request structured JSON from the local AI.
    """

    response = await client.chat(
        model=MODEL,
        think=False,
        format=schema,
        messages=[
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": question,
            },
        ],
        options={
            "temperature": 0,
            "num_predict": 128,
            "num_ctx": 4096,
        },
        keep_alive="10m",
    )

    raw = response.message.content or ""

    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        print(f"Navigation AI returned invalid JSON: {raw!r}")
        return None

    if not isinstance(result, dict):
        print("Navigation AI returned an invalid response.")
        return None

    return result


# ==================================================
# EXISTING NAVIGATION INTERFACE
# ==================================================


async def ask_navigation_agent(question: str) -> str:
    """
    Preserve compatibility with application_navigation.py.

    Returns:
        "0", "1", "2", etc. for a selected control.
        "NONE" when no suitable control exists.
    """

    system_prompt = """
You are Artemis's AI navigation decision engine.

OBJECTIVE:
Identify which webpage control should be activated next
to reach or continue a job application.

RULES:
1. Examine only the numbered controls provided.
2. Prioritize Apply, Apply Now, and Start Application.
3. Use Sign In when authentication is necessary.
4. Use Create an Account when registration is necessary.
5. Use Continue or Next when appropriate.
6. Never select unrelated navigation controls.
7. Never select controls that submit a completed job
   application, withdraw an application, or delete data.
8. Never invent control identifiers.
9. If multiple controls are equally appropriate,
   select the lowest numbered suitable control.
10. If no suitable control exists, return null.

Return exactly:
{"selected_id": integer_or_null}
"""

    result = await _ask_ai(
        system_prompt,
        question,
        CONTROL_SCHEMA,
    )

    if result is None:
        return "NONE"

    selected_id = result.get("selected_id")

    if selected_id is None:
        return "NONE"

    if type(selected_id) is not int or selected_id < 0:
        print(f"Invalid navigation control: {selected_id!r}")
        return "NONE"

    return str(selected_id)


# ==================================================
# STRUCTURED NAVIGATION DECISION
# ==================================================


async def decide_navigation(
    application_id,
    page_description,
    controls,
):
    """
    Analyze the current page and decide what should
    happen next.

    This function does not interact with Playwright.

    Parameters:
        application_id:
            Unique identifier for the application.

        page_description:
            Description of the current webpage.

        controls:
            List of available webpage controls.

    Returns:
        Structured navigation decision.
    """

    progress = get_application_progress(application_id)

    question = json.dumps(
        {
            "page_description": page_description,
            "controls": controls,
            "progress": progress,
        },
        ensure_ascii=False,
    )

    system_prompt = """
You are Artemis's Navigation Agent.

Your objective is to guide Artemis through the
entire job application process.

You do not answer application questions.
You do not fill forms.
You do not submit job applications.

AVAILABLE STAGES:

JOB_LISTING:
A job description or application starting page.

LOGIN:
An existing-account authentication page.

ACCOUNT_CREATION:
A page requesting information to create an account.

APPLICATION_FORM:
A page requesting applicant information.

REVIEW:
An application review or confirmation page.

COMPLETED:
A page explicitly confirming completion.

UNKNOWN:
The current stage cannot be determined.

AVAILABLE ACTIONS:

NAVIGATE:
Select a control that advances the process.

LOGIN:
Existing-account authentication is required.

FILL_FORM:
A registration or application form requires answers.

REVIEW:
The application is ready for review.

STOP:
No safe next action can be determined.

MANDATORY FORM DELEGATION RULE:

When the current stage is ACCOUNT_CREATION and the page
contains registration fields requiring answers:

- stage MUST be ACCOUNT_CREATION.
- action MUST be FILL_FORM.
- delegate_to_application_agent MUST be true.
- selected_id MUST be null.

Do not select NAVIGATE merely because the page contains
a Create Account, Register, Continue, or Submit button.

Those controls are used only after the required form
fields have been completed.

The same principle applies to APPLICATION_FORM:
If application questions or fields require answers,
choose FILL_FORM and delegate to the Application Agent.

DECISION RULES:

1. Analyze the current page and prior progress.
2. Determine the current stage.
3. Determine the appropriate next action.
4. If a form needs answers, choose FILL_FORM.
5. When choosing FILL_FORM, set
   delegate_to_application_agent to true.
6. Otherwise set delegate_to_application_agent to false.
7. Select a control only for NAVIGATE.
8. Never invent control identifiers.
9. Never submit a completed job application.
10. If uncertain, choose UNKNOWN and STOP.

Return exactly one JSON object containing:
stage
action
selected_id
delegate_to_application_agent
"""

    result = await _ask_ai(
        system_prompt,
        question,
        DECISION_SCHEMA,
    )

    if result is None:
        return None

    stage = result.get("stage")
    action = result.get("action")
    selected_id = result.get("selected_id")
    delegate = result.get("delegate_to_application_agent")

    if stage not in STAGES:
        return None

    if action not in ACTIONS:
        return None

    if type(delegate) is not bool:
        return None

    if selected_id is not None:
        if type(selected_id) is not int:
            return None

        if selected_id < 0:
            return None

    if action == "NAVIGATE":
        if selected_id is None:
            return None

        if delegate:
            return None

    else:
        if selected_id is not None:
            return None

    if action == "FILL_FORM":
        if not delegate:
            return None

    elif delegate:
        return None

    if action == "FILL_FORM":
        if stage not in {
            "ACCOUNT_CREATION",
            "APPLICATION_FORM",
        }:
            return None

    update_application_progress(
        application_id,
        stage,
        action,
    )

    return result
