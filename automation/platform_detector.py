from urllib.parse import urlparse


def detect_platform(url: str) -> str:
    hostname = (urlparse(url).hostname or "").lower()

    if hostname in (
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
    ):
        return "greenhouse"

    if hostname in (
        "jobs.lever.co",
        "jobs.eu.lever.co",
    ):
        return "lever"

    if hostname.endswith(".myworkdayjobs.com"):
        return "workday"

    if hostname == "sapsf.com" or hostname.endswith(".sapsf.com"):
        return "sapsf"

    return "unsupported"
