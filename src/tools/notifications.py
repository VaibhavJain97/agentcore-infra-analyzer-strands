import boto3
from strands import tool

from config import settings

_sns = boto3.client("sns", region_name=settings.AWS_REGION)


@tool
def publish_sns_notification(subject: str, message: str) -> dict:
    """Publish a notification to the ops SNS topic, e.g. once a case is fully
    resolved (or fully triaged with no code change needed). Keep the subject
    under ~100 chars; put detail in the message body.

    Args:
        subject: Short notification subject line.
        message: Full notification body (root cause, action taken, PR link, RITM number).

    Returns:
        A dict with the SNS MessageId.
    """
    if not settings.SNS_TOPIC_ARN:
        return {"published": False, "reason": "SNS_TOPIC_ARN is not configured"}
    resp = _sns.publish(
        TopicArn=settings.SNS_TOPIC_ARN,
        Subject=subject[:100],
        Message=message,
    )
    return {"published": True, "message_id": resp["MessageId"]}
