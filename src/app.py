"""
AgentCore Runtime entrypoint. This is what the Docker image's CMD runs.

The Lambda trigger (lambda/handler.py) calls bedrock-agentcore-control's
InvokeAgentRuntime with a JSON payload shaped like schemas.AlarmPayload; this
just unwraps it and hands off to the orchestrator.
"""
import logging

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from agents.sre_orchestrator import handle_alarm

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sre-orchestrator")

app = BedrockAgentCoreApp()


@app.entrypoint
def invoke(payload: dict) -> dict:
    logger.info("Received alarm payload: %s", payload)
    try:
        result = handle_alarm(payload)
        logger.info("Case closed: %s", result)
        return result
    except Exception:
        logger.exception("Unhandled error while processing alarm payload")
        raise


if __name__ == "__main__":
    app.run()
