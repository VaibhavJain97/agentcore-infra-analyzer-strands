"""
Fastest local test loop: calls the orchestrator directly, in-process, with no
Docker, no AgentCore Runtime, no Lambda/EventBridge. Just real AWS calls
(Bedrock, EC2 describe/tags, CloudWatch, Secrets Manager for the git token)
using whatever credentials are active in your shell.

Usage:
    export AWS_REGION=us-east-1
    export GIT_PROVIDER=github
    export GIT_TOKEN_SECRET_ID=arn:aws:secretsmanager:...:secret:git-token
    export SNS_TOPIC_ARN=""              # leave unset/empty to skip SNS too
    # SNOW_INSTANCE_URL / SNOW_AUTH_SECRET_ID left unset -> RITM steps are skipped

    python tests/local_invoke.py tests/sample_ebs_alarm_payload.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from agents.sre_orchestrator import handle_alarm  # noqa: E402


def main() -> None:
    payload_path = sys.argv[1] if len(sys.argv) > 1 else "tests/sample_ebs_alarm_payload.json"
    payload = json.loads(Path(payload_path).read_text())

    result = handle_alarm(payload)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
