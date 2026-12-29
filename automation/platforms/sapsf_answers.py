import re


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


def as_text(value):
    if value is None:
        return None

    if isinstance(value, bool):
        return "Yes" if value else "No"

    if isinstance(value, list):
        return ", ".join(str(item) for item in value)

    value = str(value).strip()

    return value or None


def get_object(profile, key):
    value = profile.get(key, {})

    if isinstance(value, dict):
        return value

    if isinstance(value, list) and value:
        if isinstance(value[0], dict):
            return value[0]

    return {}


def get_first(data, *keys):
    for key in keys:
        value = data.get(key)

        if value is not None and value != "":
            return value

    return None


def find_standard_answer(label, profile):
    """
    Retrieve answers for known standard fields.

    Does not infer missing information.
    """

    personal = get_object(
        profile,
        "personal_information",
    )

    academic = get_object(
        profile,
        "academic_information",
    )

    if not academic:
        academic = get_object(
            profile,
            "education",
        )

    conditions = get_object(
        profile,
        "work_conditions",
    )

    label = normalize(label).rstrip("*: ")

    mapping = {
        "legal first name": get_first(
            personal,
            "legal_first_name",
            "first_name",
        ),
        "legal middle name": personal.get("middle_name"),
        "legal last name": get_first(
            personal,
            "legal_last_name",
            "last_name",
        ),
        "preferred first name": get_first(
            personal,
            "preferred_first_name",
            "preferred_name",
            "first_name",
        ),
        "email address": personal.get("email"),
        "primary phone": personal.get("phone"),
        "alternative phone": personal.get("alternative_phone"),
        "address line 1": get_first(
            personal,
            "address_line_1",
            "address",
        ),
        "address line 2": personal.get("address_line_2"),
        "city": personal.get("city"),
        "postal zip code": get_first(
            personal,
            "postal_code",
            "zip_code",
        ),
        "country of residence": personal.get("country"),
        "province/state": get_first(
            personal,
            "province",
            "state",
        ),
        "school": get_first(
            academic,
            "school",
            "university",
            "institution",
        ),
        "major": get_first(
            academic,
            "major",
            "field_of_study",
        ),
        "degree": academic.get("degree"),
        "willing to relocate": conditions.get("willing_to_relocate"),
    }

    if label in mapping:
        return as_text(mapping[label])

    return None


def find_rule_answer(question, profile):
    """
    Existing case-insensitive AND keyword matching.

    Answer only when exactly one rule matches.
    """

    question = normalize(question)

    matches = []

    for rule in profile.get(
        "application_answers",
        [],
    ):
        keywords = rule.get("keywords", [])

        if not keywords:
            continue

        if all(normalize(keyword) in question for keyword in keywords):
            answer = rule.get("answer")

            if answer is not None:
                matches.append(answer)

    if len(matches) == 1:
        return as_text(matches[0])

    return None


def find_question_answer(question, profile):
    """
    Deterministic question answering.

    Future AI integration belongs here.

    The AI should return a reference to stored
    information, never fabricate an answer.
    """

    answer = find_rule_answer(
        question,
        profile,
    )

    if answer is not None:
        return answer

    # Known factual questions.
    q = normalize(question)

    academic = get_object(
        profile,
        "academic_information",
    )

    if not academic:
        academic = get_object(
            profile,
            "education",
        )

    if "name of the college or university" in q and "presently attend" in q:
        return as_text(
            get_first(
                academic,
                "school",
                "university",
                "institution",
            )
        )

    if "name of your program" in q:
        return as_text(
            get_first(
                academic,
                "program",
                "program_name",
            )
        )

    if "name of your major and minor" in q:
        major = academic.get("major")
        minor = academic.get("minor")

        if major:
            if minor:
                return f"{major} (Major), {minor} (Minor)"

            return f"{major} (Major)"

    if "anticipated graduation date" in q:
        return as_text(
            get_first(
                academic,
                "expected_graduation_date",
                "anticipated_graduation_date",
            )
        )

    if "proficiency level with microsoft power bi" in q:
        proficiency = get_object(
            profile,
            "skill_proficiency",
        )

        return as_text(
            get_first(
                proficiency,
                "Power BI",
                "power_bi",
            )
        )

    # Unknown questions remain unanswered.
    return None
