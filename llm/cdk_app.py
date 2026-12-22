"""CDK app for Use Case 2 (GenAI outbound call).

Creates everything the flow needs in the target account:
  DynamoDB session table -> Lambda code hook -> Lex V2 bot (imported from
  voice_outbound_llm_lex.zip) + version + "live" alias -> Lex association on
  the Connect instance -> contact flow (voice_outbound_llm_flow.json with the
  Lex alias and queue ARNs replaced).

Context values (pass with -c key=value):
  instance_id  Amazon Connect instance ID (required)
  queue_id     Queue ID used for transfers to an agent (required)
  model_id     Bedrock model / inference profile ID
               (default us.anthropic.claude-haiku-4-5-20251001-v1:0)
"""

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    RemovalPolicy,
    Stack,
    aws_connect as connect,
    aws_dynamodb as dynamodb,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_lex as lex,
    aws_s3_assets as s3_assets,
)
from constructs import Construct

HERE = Path(__file__).resolve().parent
LOCALE_ID = "zh_CN"
DEFAULT_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

# ARNs hard-coded in voice_outbound_llm_flow.json (the author's demo account);
# replaced with the ARNs created by this stack.
FLOW_LEX_ALIAS_ARN = "arn:aws:lex:us-east-1:991727053196:bot-alias/Q2Y8ZIPP3Q/TSTALIASID"
FLOW_QUEUE_ARN = (
    "arn:aws:connect:us-east-1:991727053196:instance/"
    "b7e4b4ed-1bdf-4b14-b624-d9328f08725a/queue/cc9cc2ae-3b36-4cbb-8ba3-a1e6d6880781"
)


class VoiceOutboundStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, instance_id: str,
                 queue_id: str, model_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        instance_arn = (f"arn:{self.partition}:connect:{self.region}:{self.account}"
                        f":instance/{instance_id}")
        queue_arn = f"{instance_arn}/queue/{queue_id}"

        # Per-call prompt + conversation history, written by voice_outbound_llm.py
        table = dynamodb.Table(
            self, "SessionTable",
            partition_key=dynamodb.Attribute(name="SessionKey", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ExpiresAt",
            removal_policy=RemovalPolicy.DESTROY,
        )

        fn = _lambda.Function(
            self, "VoiceOutboundLambda",
            runtime=_lambda.Runtime.PYTHON_3_13,
            handler="lambda_function.lambda_handler",
            code=_lambda.Code.from_asset(str(HERE / "lambda")),
            timeout=Duration.seconds(30),
            memory_size=256,
            environment={"TABLE_NAME": table.table_name, "MODEL_ID": model_id},
        )
        table.grant_read_write_data(fn)
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel"],
            resources=self._model_arns(model_id),
        ))

        # Lex V2 bot imported from the exported bot definition
        lex_role = iam.Role(self, "LexRole", assumed_by=iam.ServicePrincipal("lexv2.amazonaws.com"))
        lex_role.add_to_policy(iam.PolicyStatement(actions=["polly:SynthesizeSpeech"], resources=["*"]))
        bot_file = s3_assets.Asset(self, "LexBotFile", path=str(HERE / "voice_outbound_llm_lex.zip"))
        bot_file.grant_read(lex_role)

        bot = lex.CfnBot(
            self, "LexBot",
            name=f"{self.stack_name}-DebtCollectionBot",
            role_arn=lex_role.role_arn,
            # Plain dict: the generated DataPrivacyProperty serializes as "childDirected",
            # which CloudFormation rejects (it expects "ChildDirected").
            data_privacy={"ChildDirected": False},
            idle_session_ttl_in_seconds=300,
            auto_build_bot_locales=True,
            bot_file_s3_location=lex.CfnBot.S3LocationProperty(
                s3_bucket=bot_file.s3_bucket_name,
                s3_object_key=bot_file.s3_object_key,
            ),
        )
        version = lex.CfnBotVersion(
            self, "LexBotVersion",
            bot_id=bot.ref,
            bot_version_locale_specification=[
                lex.CfnBotVersion.BotVersionLocaleSpecificationProperty(
                    locale_id=LOCALE_ID,
                    bot_version_locale_details=lex.CfnBotVersion.BotVersionLocaleDetailsProperty(
                        source_bot_version="DRAFT"),
                )
            ],
        )
        alias = lex.CfnBotAlias(
            self, "LexBotAlias",
            bot_id=bot.ref,
            bot_alias_name="live",
            bot_version=version.attr_bot_version,
            bot_alias_locale_settings=[
                lex.CfnBotAlias.BotAliasLocaleSettingsItemProperty(
                    locale_id=LOCALE_ID,
                    bot_alias_locale_setting=lex.CfnBotAlias.BotAliasLocaleSettingsProperty(
                        enabled=True,
                        code_hook_specification=lex.CfnBotAlias.CodeHookSpecificationProperty(
                            lambda_code_hook=lex.CfnBotAlias.LambdaCodeHookProperty(
                                code_hook_interface_version="1.0",
                                lambda_arn=fn.function_arn,
                            )
                        ),
                    ),
                )
            ],
        )
        fn.add_permission(
            "AllowLexAlias",
            principal=iam.ServicePrincipal("lexv2.amazonaws.com"),
            source_arn=alias.attr_arn,
        )

        # Make the bot usable from contact flows on this instance
        lex_association = connect.CfnIntegrationAssociation(
            self, "LexAssociation",
            instance_id=instance_arn,
            integration_type="LEX_BOT",
            integration_arn=alias.attr_arn,
        )

        flow_text = (HERE / "voice_outbound_llm_flow.json").read_text(encoding="utf-8")
        flow_text = flow_text.replace(FLOW_LEX_ALIAS_ARN, alias.attr_arn)
        flow_text = flow_text.replace(FLOW_QUEUE_ARN, queue_arn)
        flow = connect.CfnContactFlow(
            self, "VoiceOutboundFlow",
            instance_arn=instance_arn,
            name=f"{self.stack_name}-VoiceOutboundLLMFlow",
            type="CONTACT_FLOW",
            state="ACTIVE",
            content=flow_text,
        )
        flow.add_resource_dependency(lex_association)

        # Values voice_outbound_llm.py needs (CONTACT_FLOW_ID / SESSION_TABLE_NAME)
        cdk.CfnOutput(self, "ContactFlowId",
                      value=cdk.Fn.select(3, cdk.Fn.split("/", flow.attr_contact_flow_arn)))
        cdk.CfnOutput(self, "SessionTableName", value=table.table_name)
        cdk.CfnOutput(self, "LambdaFunctionName", value=fn.function_name)
        cdk.CfnOutput(self, "LexBotAliasArn", value=alias.attr_arn)

    def _model_arns(self, model_id):
        """IAM resources for a foundation model ID or a cross-region inference profile ID."""
        prefix, _, base_id = model_id.partition(".")
        if prefix in ("us", "eu", "apac", "jp", "au", "ca", "global") and base_id:
            return [
                f"arn:{self.partition}:bedrock:{self.region}:{self.account}:inference-profile/{model_id}",
                f"arn:{self.partition}:bedrock:*::foundation-model/{base_id}",
            ]
        return [f"arn:{self.partition}:bedrock:{self.region}::foundation-model/{model_id}"]


app = cdk.App()
instance_id = app.node.try_get_context("instance_id")
queue_id = app.node.try_get_context("queue_id")
if not instance_id or not queue_id:
    raise SystemExit("Missing context: pass -c instance_id=<id> -c queue_id=<id>")
VoiceOutboundStack(
    app, app.node.try_get_context("stack_name") or "VoiceOutboundStack",
    instance_id=instance_id,
    queue_id=queue_id,
    model_id=app.node.try_get_context("model_id") or DEFAULT_MODEL_ID,
)
app.synth()
