"""
ProducerStack  –  Source account
Creates:
  • A custom EventBridge event bus
  • Cross-account forwarding rules (one per target account)
  • IAM role allowing EventBridge to put events on the destination bus
  • Producer Lambda function
"""
from __future__ import annotations

import json
from typing import Any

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


class ProducerStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        org_id: str,
        event_bus_name: str,
        rules: list[dict[str, Any]],
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # ── 1. Custom event bus ───────────────────────────────────────────────
        bus = events.EventBus(
            self,
            "ProducerEventBus",
            event_bus_name=event_bus_name,
        )

        # ── 2. IAM role for EventBridge → cross-account put-events ────────────
        eb_role = iam.Role(
            self,
            "CrossAccountEventBridgeRole",
            assumed_by=iam.ServicePrincipal("events.amazonaws.com"),
            description="Allows EventBridge in source account to forward events cross-account",
        )

        # ── 3. Cross-account forwarding rules ─────────────────────────────────
        for rule_def in rules:
            rule_id   = rule_def["id"]
            sources   = rule_def.get("sources", [])
            d_types   = rule_def.get("detail_types", [])
            rule_targets = rule_def.get("targets", [])

            rule = events.Rule(
                self,
                f"Rule{rule_id}",
                event_bus=bus,
                event_pattern=events.EventPattern(
                    source=sources,
                    detail_type=d_types,
                ),
                description=f"CrossAccountConnection rule: {rule_id}",
            )

            for tgt in rule_targets:
                dest_account = tgt["account_id"]
                dest_region  = tgt.get("region", self.region)
                dest_bus_arn = (
                    f"arn:aws:events:{dest_region}:{dest_account}"
                    f":event-bus/{event_bus_name}"
                )

                # Grant the role permission to put events on this destination bus
                eb_role.add_to_policy(
                    iam.PolicyStatement(
                        actions=["events:PutEvents"],
                        resources=[dest_bus_arn],
                    )
                )

                dest_bus = events.EventBus.from_event_bus_arn(
                    self,
                    f"DestBus{tgt['id']}",
                    dest_bus_arn,
                )

                rule.add_target(
                    targets.EventBus(dest_bus, role=eb_role)
                )

        # ── 4. Producer Lambda ────────────────────────────────────────────────
        producer_fn = _lambda.Function(
            self,
            "ProducerLambda",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="index.handler",
            code=_lambda.Code.from_inline(PRODUCER_LAMBDA_CODE),
            environment={
                "EVENT_BUS_NAME": bus.event_bus_name,
            },
            timeout=Duration.seconds(30),
            description="CrossAccountConnection – puts test events on the source event bus",
        )

        # Allow producer Lambda to put events on the custom bus
        bus.grant_put_events_to(producer_fn)

        # ── 5. Outputs ────────────────────────────────────────────────────────
        CfnOutput(self, "ProducerEventBusName", value=bus.event_bus_name)
        CfnOutput(self, "ProducerEventBusArn",  value=bus.event_bus_arn)
        CfnOutput(self, "ProducerLambdaArn",    value=producer_fn.function_arn)


# ── Inline Lambda source ───────────────────────────────────────────────────────
PRODUCER_LAMBDA_CODE = """
import json
import os
import boto3

client = boto3.client("events")

def handler(event, context):
    print(f"Received trigger payload: {json.dumps(event)}")

    response = client.put_events(
        Entries=[
            {
                "Source": "Producer",
                "DetailType": "TestType",
                "Detail": json.dumps({
                    "key1": "value1",
                    "key2": "value2",
                    "key3": "value3",
                }),
                "EventBusName": os.environ["EVENT_BUS_NAME"],
            }
        ]
    )

    print(f"PutEvents response: {json.dumps(response, default=str)}")
    failed = response.get("FailedEntryCount", 0)
    if failed > 0:
        raise RuntimeError(f"{failed} event(s) failed to publish: {response['Entries']}")

    return {"statusCode": 200, "body": "Event published successfully"}
"""
