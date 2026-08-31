"""
ServiceNow RITM tools, exposed to the SRE orchestrator agent via @tool.

Auth is pulled from Secrets Manager at call time (not at import time) so the
container never has to be rebuilt to rotate credentials.
"""
import json
from functools import lru_cache

import boto3
import requests
from strands import tool

from config import settings


@lru_cache(maxsize=1)
def _snow_auth() -> tuple[str, str] | None:
    """Returns (username, password) for basic auth, or None if using a bearer token."""
    if not settings.SNOW_AUTH_SECRET_ID:
        raise RuntimeError("SNOW_AUTH_SECRET_ID is not configured")
    sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
    secret = json.loads(sm.get_secret_value(SecretId=settings.SNOW_AUTH_SECRET_ID)["SecretString"])
    if "token" in secret:
        return None
    return secret["username"], secret["password"]


def _snow_headers() -> dict:
    if _snow_auth() is None:
        sm = boto3.client("secretsmanager", region_name=settings.AWS_REGION)
        secret = json.loads(sm.get_secret_value(SecretId=settings.SNOW_AUTH_SECRET_ID)["SecretString"])
        return {"Authorization": f"Bearer {secret['token']}", "Content-Type": "application/json"}
    return {"Content-Type": "application/json"}


def _snow_request(method: str, path: str, **kwargs) -> dict:
    url = f"{settings.SNOW_INSTANCE_URL.rstrip('/')}{path}"
    auth = _snow_auth()
    resp = requests.request(
        method,
        url,
        auth=auth,
        headers=_snow_headers(),
        timeout=30,
        **kwargs,
    )
    resp.raise_for_status()
    return resp.json()


@tool
def get_ritm(ritm_number: str) -> dict:
    """Fetch a ServiceNow RITM record by number (e.g. 'RITM0012345').

    Args:
        ritm_number: The RITM record number.

    Returns:
        A dict with the RITM's sys_id, number, short_description, state, and work_notes.
    """
    data = _snow_request(
        "GET",
        "/api/now/table/sc_req_item",
        params={"sysparm_query": f"number={ritm_number}", "sysparm_limit": 1},
    )
    results = data.get("result", [])
    if not results:
        return {"found": False, "ritm_number": ritm_number}
    record = results[0]
    return {
        "found": True,
        "sys_id": record.get("sys_id"),
        "number": record.get("number"),
        "short_description": record.get("short_description"),
        "state": record.get("state"),
        "work_notes": record.get("work_notes"),
    }


@tool
def create_ritm(short_description: str, description: str, cmdb_ci: str = "") -> dict:
    """Create a new ServiceNow RITM when the alarm didn't arrive with one already open.

    Args:
        short_description: One-line summary, e.g. the alarm name.
        description: Full alarm context (state, resource, threshold, etc).
        cmdb_ci: Optional CMDB CI name/sys_id for the affected resource.

    Returns:
        A dict with the new RITM's sys_id and number.
    """
    body = {"short_description": short_description, "description": description}
    if cmdb_ci:
        body["cmdb_ci"] = cmdb_ci
    data = _snow_request("POST", "/api/now/table/sc_req_item", json=body)
    record = data.get("result", {})
    return {"sys_id": record.get("sys_id"), "number": record.get("number")}


@tool
def add_ritm_work_note(ritm_number: str, note: str) -> dict:
    """Append a work note to a ServiceNow RITM. Use this after every stage of the
    investigation/remediation pipeline (triage complete, remediation complete,
    PR raised, etc.) so the ticket has a full audit trail.

    Args:
        ritm_number: The RITM record number.
        note: The work note text to append.

    Returns:
        A dict confirming the update, or found=False if the RITM doesn't exist.
    """
    lookup = get_ritm(ritm_number)
    if not lookup["found"]:
        return {"updated": False, "reason": f"RITM {ritm_number} not found"}
    _snow_request(
        "PATCH",
        f"/api/now/table/sc_req_item/{lookup['sys_id']}",
        json={"work_notes": note},
    )
    return {"updated": True, "ritm_number": ritm_number}
