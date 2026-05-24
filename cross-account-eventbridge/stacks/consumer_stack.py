"""
ConsumerStack  –  Destination account
Creates:
  • A custom EventBridge event bus with a resource-based policy
    that allows any account in the organization to put events
  • EventBridge rule that forwards incoming events to the Consumer Lambda
  • Consumer Lambda function (logs the received event)
"""
from __future__ import annotations

import json

import aws_cdk as cdk
from aws_cdk import (
    Stack,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as _lambda,
    CfnOutput,
    Duration,
)
from constructs import Construct


class ConsumerStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        org_id: str,
        event_bus_name: str,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ── 1. Consumer Lambda ────────────────────────────────────────────────
        consumer_fn = _lambda.Function(
            self,
            "ConsumerLambda",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=_lambda.Code.from_inline(CONSUMER_LAMBDA_CODE),
            timeout=Duration.seconds(30),
            description="CrossAccountConnection – receives and logs cross-account events",
        )

        # ── 2. Custom event bus ───────────────────────────────────────────────
        bus = events.EventBus(
            self,
            "ConsumerEventBus",
            event_bus_name=event_bus_name,
        )

        # ── 3. Resource-based policy: allow entire org to put events ──────────
        #   Uses a low-level CfnEventBusPolicy because CDK's high-level API
        #   does not yet expose PrincipalOrgID conditions on event bus policies.
        cdk.CfnResource(
            self,
            "ConsumerEventBusPolicy",
            type="AWS::Events::EventBusPolicy",
            properties={
                "EventBusName": bus.event_bus_name,
                "StatementId": "AllowOrgToPutEvents",
                "Action": "events:PutEvents",
                "Principal": "*",
                "Condition": {
                    "Type": "StringEquals",
                    "Key": "aws:PrincipalOrgID",
                    "Value": org_id,
                },
            },
        )

        # ── 4. Rule: route ALL events on this bus to the Consumer Lambda ──────
        rule = events.Rule(
            self,
            "ConsumerRule",
            event_bus=bus,
            event_pattern=events.EventPattern(
                # Match anything forwarded from the source account
                source=events.Match.prefix(""),   # wildcard – match all sources
            ),
            description="CrossAccountConnection – forwards events to Consumer Lambda",
        )
        rule.add_target(targets.LambdaFunction(consumer_fn))

        # ── 5. Outputs ────────────────────────────────────────────────────────
        CfnOutput(self, "ConsumerEventBusName", value=bus.event_bus_name)
        CfnOutput(self, "ConsumerEventBusArn",  value=bus.event_bus_arn)
        CfnOutput(self, "ConsumerLambdaArn",    value=consumer_fn.function_arn)


# ── Inline Lambda source ───────────────────────────────────────────────────────
CONSUMER_LAMBDA_CODE = """
import json
import logging

logger = logging.getLogger()
logger.setLevel(logging.DEBUG)

def handler(event, context):
    logger.debug(f"Event: {json.dumps(event)}")
    print(f"CrossAccountConnection Consumer received event: {json.dumps(event, indent=2)}")
    return {"statusCode": 200}
"""
