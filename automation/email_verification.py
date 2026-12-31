import json
import os
import time

from datetime import datetime, timedelta, timezone
from pathlib import Path

import msal
import requests

from msal_extensions import (
    FilePersistenceWithDataProtection,
    PersistedTokenCache,
)

# ==================================================
# CONFIGURATION
# ==================================================

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "graph_config.json"

GRAPH_URL = "https://graph.microsoft.com/v1.0" "/me/mailFolders/inbox/messages"

LOOKBACK_MINUTES = 5
MAX_WAIT_SECONDS = 180
POLL_INTERVAL_SECONDS = 10


# ==================================================
# ENCRYPTED AUTHENTICATION CACHE
# ==================================================

CACHE_DIRECTORY = Path(os.environ["LOCALAPPDATA"]) / "Artemis"

CACHE_PATH = CACHE_DIRECTORY / "outlook_token_cache.bin"

_msal_app = None
_access_token = None
_token_expires_at = None


# ==================================================
# LOAD CONFIGURATION
# ==================================================


def load_graph_config():

    with open(
        CONFIG_PATH,
        "r",
        encoding="utf-8",
    ) as file:

        return json.load(file)


# ==================================================
# CREATE AUTHENTICATION CLIENT
# ==================================================


def get_msal_app():
    """
    Create one MSAL client per Python process.

    Authentication tokens are persisted using
    Windows DPAPI encryption.
    """

    global _msal_app

    if _msal_app is not None:
        return _msal_app

    config = load_graph_config()

    CACHE_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    persistence = FilePersistenceWithDataProtection(str(CACHE_PATH))

    cache = PersistedTokenCache(persistence)

    authority = "https://login.microsoftonline.com/" + config["tenant_id"]

    _msal_app = msal.PublicClientApplication(
        client_id=config["client_id"],
        authority=authority,
        token_cache=cache,
    )

    return _msal_app


# ==================================================
# MICROSOFT AUTHENTICATION
# ==================================================


def authenticate_outlook():
    """
    Authenticate only when Outlook access is needed.

    Reuse valid tokens in memory.

    Reuse encrypted cached authentication
    across separate Artemis executions.

    Never stores an Outlook password.
    """

    global _access_token
    global _token_expires_at

    if _access_token and _token_expires_at and time.time() < _token_expires_at - 60:
        return _access_token

    config = load_graph_config()

    scopes = config.get(
        "scopes",
        ["Mail.Read"],
    )

    app = get_msal_app()

    result = None

    # ----------------------------------------------
    # Try cached authentication
    # ----------------------------------------------

    accounts = app.get_accounts()

    for account in accounts:

        result = app.acquire_token_silent(
            scopes,
            account=account,
        )

        if result and "access_token" in result:
            print("Outlook authentication restored.")
            break

    # ----------------------------------------------
    # Authenticate if necessary
    # ----------------------------------------------

    if not result or "access_token" not in result:

        print("\nMicrosoft authentication required.")

        flow = app.initiate_device_flow(
            scopes=scopes,
        )

        if "user_code" not in flow:
            raise RuntimeError("Could not initiate Microsoft authentication.")

        print(flow["message"])

        result = app.acquire_token_by_device_flow(
            flow,
        )

    if "access_token" not in result:
        raise RuntimeError(
            "Microsoft authentication failed: "
            + result.get(
                "error_description",
                "Unknown error",
            )
        )

    _access_token = result["access_token"]

    expires_in = result.get(
        "expires_in",
        3600,
    )

    _token_expires_at = time.time() + int(expires_in)

    return _access_token


# ==================================================
# RETRIEVE RECENT EMAILS
# ==================================================


def get_recent_emails(access_token):
    """
    Retrieve inbox messages received within
    the last five minutes.
    """

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=LOOKBACK_MINUTES)

    cutoff_string = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }

    parameters = {
        "$filter": (f"receivedDateTime ge {cutoff_string}"),
        "$select": ("id,subject,from,receivedDateTime," "bodyPreview"),
        "$orderby": "receivedDateTime desc",
        "$top": 50,
    }

    response = requests.get(
        GRAPH_URL,
        headers=headers,
        params=parameters,
        timeout=15,
    )

    response.raise_for_status()

    return response.json().get(
        "value",
        [],
    )


# ==================================================
# MATCH CONFIRMATION EMAIL
# ==================================================


def matches_confirmation(
    message,
    expected_sender=None,
    expected_subject=None,
):
    """
    Match an email against the expected
    sender and/or subject.
    """

    if not expected_sender and not expected_subject:
        raise ValueError("An expected sender or subject is required.")

    sender = message.get("from", {}).get("emailAddress", {}).get("address", "").lower()

    subject = (message.get("subject") or "").lower()

    if expected_sender:
        if sender != expected_sender.lower():
            return False

    if expected_subject:
        if expected_subject.lower() not in subject:
            return False

    return True


# ==================================================
# MONITOR OUTLOOK
# ==================================================


def watch_confirmation_email(
    expected_sender=None,
    expected_subject=None,
):
    """
    Monitor Outlook for a confirmation email.

    Stop immediately when a matching email
    is found.

    Returns the matching message or None.
    """

    if not expected_sender and not expected_subject:
        raise ValueError("An expected sender or subject is required.")

    print("\nOUTLOOK VERIFICATION MONITOR")

    start_time = time.monotonic()

    seen_messages = set()

    try:

        while time.monotonic() - start_time < MAX_WAIT_SECONDS:

            access_token = authenticate_outlook()

            messages = get_recent_emails(access_token)

            for message in messages:

                message_id = message.get("id")

                if not message_id:
                    continue

                if message_id in seen_messages:
                    continue

                seen_messages.add(message_id)

                if matches_confirmation(
                    message,
                    expected_sender,
                    expected_subject,
                ):

                    print("Matching confirmation email found.")

                    return message

            remaining = MAX_WAIT_SECONDS - (time.monotonic() - start_time)

            if remaining <= 0:
                break

            time.sleep(
                min(
                    POLL_INTERVAL_SECONDS,
                    remaining,
                )
            )

        print("Confirmation email not found " "within the monitoring period.")

        return None

    finally:
        print("Outlook monitoring stopped.")


# ==================================================
# CLEAR IN-MEMORY SESSION
# ==================================================


def clear_outlook_session():
    """
    Clear in-memory authentication.

    Does not delete the encrypted cache.
    """

    global _msal_app
    global _access_token
    global _token_expires_at

    _msal_app = None
    _access_token = None
    _token_expires_at = None

    print("Outlook in-memory session cleared.")


# ==================================================
# DELETE TEMPORARY AUTHENTICATION CACHE
# ==================================================


def delete_outlook_cache():
    """
    Delete the locally stored encrypted cache.

    Use when finished testing or when you
    want Artemis to request authentication again.

    Does not revoke Microsoft account consent.
    """

    clear_outlook_session()

    if CACHE_PATH.exists():
        CACHE_PATH.unlink()
        print("Encrypted Outlook cache deleted.")
    else:
        print("No Outlook cache file found.")
