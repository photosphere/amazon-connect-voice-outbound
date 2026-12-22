"""Lex V2 code hook for the GenAI outbound-call bot.

Every customer utterance that Lex routes to FallbackIntent is answered by a
Bedrock model through the Converse API. The conversation history and the
per-call system prompt live in a DynamoDB item keyed by SessionKey, so each
turn sees the whole call so far and concurrent calls can use different prompts.

The model can end the call or hand it to an agent by appending [END] or
[TRANSFER] to its reply. The marker is stripped before the reply is spoken and
returned to the contact flow as the Lex session attribute "next_action"
($.Lex.SessionAttributes.next_action), which the flow branches on.

Environment variables:
  TABLE_NAME         DynamoDB table (partition key "SessionKey", TTL "ExpiresAt").
                     Unset = stateless mode: no history, prompt from fallbacks.
  MODEL_ID           Bedrock model or inference profile ID.
  MAX_TOKENS         Upper bound for one spoken reply (default 300).
  MAX_HISTORY_TURNS  Customer/assistant pairs kept in the model context (default 20).
  UseExternalPrompt  Optional s3://bucket/key fallback system prompt.
  Prompt             Optional fallback system prompt text.
"""

import logging
import os
import re
import time

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLE_NAME = os.environ.get("TABLE_NAME", "")
MODEL_ID = os.environ.get("MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0")
MAX_TOKENS = int(os.environ.get("MAX_TOKENS", "300"))
MAX_HISTORY_TURNS = int(os.environ.get("MAX_HISTORY_TURNS", "20"))
SESSION_TTL_SECONDS = 24 * 3600

FALLBACK_REPLY = "抱歉，我刚才没有听清楚，请您再说一遍。"
TRANSFER_REPLY = "好的，正在为您转接人工客服，请稍候。"
END_REPLY = "感谢您的接听，再见。"

DEFAULT_PROMPT = (
    "你是一个信用卡还款提醒中心的AI助手，正在进行外呼服务。"
    "请保持语气专业、友善且有耐心，每次回答控制在150字以内。"
)

# Appended to every system prompt so the flow can act on the model's decision.
CALL_CONTROL_RULES = """

# 通话控制规则（系统规则，必须遵守）
- 你的回复会被直接转成语音播放给客户，只输出要说的话，不要使用表情符号、Markdown、列表符号或括号注释。
- 当客户明确要求转人工、或选择由人工客服处理时：先用一句话告知正在转接，然后在回复最后单独加上标记 [TRANSFER]。
- 当对话已经完成（已道别，或客户明确表示要挂断、没有其他问题）时：说完结束语后，在回复最后单独加上标记 [END]。
- 其他情况不要输出任何标记。"""

ACTION_MARKERS = {"[TRANSFER]": "transfer", "[END]": "end"}
MARKER_RE = re.compile(r"\[(TRANSFER|END)\]", re.IGNORECASE)

_bedrock = boto3.client("bedrock-runtime")
_table = boto3.resource("dynamodb").Table(TABLE_NAME) if TABLE_NAME else None
_s3 = None


# ---------------------------------------------------------------- session state

def load_session(session_key):
    """Return the DynamoDB item for this call, or {} when there is none."""
    if not _table:
        return {}
    try:
        return _table.get_item(Key={"SessionKey": session_key}).get("Item", {})
    except Exception:
        logger.exception("DynamoDB get_item failed for %s", session_key)
        return {}


def save_history(session_key, history):
    if not _table:
        return
    try:
        _table.update_item(
            Key={"SessionKey": session_key},
            UpdateExpression="SET History = :h, ExpiresAt = :t",
            ExpressionAttributeValues={
                ":h": history,
                ":t": int(time.time()) + SESSION_TTL_SECONDS,
            },
        )
    except Exception:
        logger.exception("DynamoDB update_item failed for %s", session_key)


def fallback_prompt():
    """Prompt used when the call has no per-call prompt in DynamoDB."""
    url = os.environ.get("UseExternalPrompt", "")
    if url.startswith("s3://"):
        global _s3
        bucket, _, key = url[5:].partition("/")
        try:
            _s3 = _s3 or boto3.client("s3")
            return _s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
        except Exception:
            logger.exception("Reading external prompt %s failed", url)
    return os.environ.get("Prompt") or DEFAULT_PROMPT


def build_system_prompt(item, session_attributes):
    prompt = item.get("Prompt") or fallback_prompt()
    user_name = item.get("UserName") or session_attributes.get("UserName", "")
    context = ""
    if user_name:
        # Must match the welcome message spoken by the contact flow.
        context = (
            f"\n\n# 通话背景\n- 客户称呼：{user_name}\n"
            f"- 系统已经播报开场白：「您好，请问您是{user_name}吗？」"
            "客户的第一句话是对这句开场白的回应。"
        )
    return prompt + context + CALL_CONTROL_RULES


# ---------------------------------------------------------------- model call

def ask_model(system_prompt, history, user_text):
    """Return the raw model reply, or "" if Bedrock failed."""
    messages = [
        {"role": turn["role"], "content": [{"text": turn["text"]}]}
        for turn in history[-MAX_HISTORY_TURNS * 2:]
    ]
    messages.append({"role": "user", "content": [{"text": user_text}]})
    try:
        response = _bedrock.converse(
            modelId=MODEL_ID,
            system=[{"text": system_prompt}],
            messages=messages,
            inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.1},
        )
        blocks = response["output"]["message"]["content"]
        return "".join(b.get("text", "") for b in blocks).strip()
    except Exception:
        logger.exception("Bedrock converse failed (model %s)", MODEL_ID)
        return ""


def split_action(reply):
    """Strip [TRANSFER]/[END] from the reply; return (spoken_text, next_action)."""
    action = ""
    for match in MARKER_RE.finditer(reply):
        action = ACTION_MARKERS["[" + match.group(1).upper() + "]"]
    text = MARKER_RE.sub("", reply).strip()
    if not text:
        text = {"transfer": TRANSFER_REPLY, "end": END_REPLY}.get(action, FALLBACK_REPLY)
    return text, action


# ---------------------------------------------------------------- Lex plumbing

def get_session_attributes(intent_request):
    return intent_request.get("sessionState", {}).get("sessionAttributes") or {}


def session_key_of(intent_request, session_attributes):
    # SessionKey is passed by the contact flow ($.Attributes.SessionKey);
    # the Lex session ID is the fallback.
    return session_attributes.get("SessionKey") or intent_request["sessionId"]


def close(intent_request, session_attributes, messages):
    intent = intent_request["sessionState"]["intent"]
    intent["state"] = "Fulfilled"
    response = {
        "sessionState": {
            "sessionAttributes": session_attributes,
            "dialogAction": {"type": "Close"},
            "intent": intent,
        },
        "messages": messages,
        "sessionId": intent_request["sessionId"],
    }
    if "requestAttributes" in intent_request:
        response["requestAttributes"] = intent_request["requestAttributes"]
    return response


def handle_fallback(intent_request):
    session_attributes = get_session_attributes(intent_request)
    session_key = session_key_of(intent_request, session_attributes)
    user_text = (intent_request.get("inputTranscript") or "").strip()

    if not user_text:
        reply, action = FALLBACK_REPLY, ""
    else:
        item = load_session(session_key)
        history = item.get("History", [])
        raw = ask_model(build_system_prompt(item, session_attributes), history, user_text)
        if raw:
            reply, action = split_action(raw)
            history = history + [
                {"role": "user", "text": user_text},
                {"role": "assistant", "text": reply},
            ]
            save_history(session_key, history)
        else:
            # Do not store a failed turn: the next attempt retries with clean history.
            reply, action = FALLBACK_REPLY, ""

    session_attributes["next_action"] = action
    logger.info(
        "session=%s turn_chars=%d reply_chars=%d next_action=%s",
        session_key, len(user_text), len(reply), action or "-",
    )
    return close(
        intent_request,
        session_attributes,
        [{"contentType": "PlainText", "content": reply}],
    )


def dispatch(intent_request):
    intent_name = intent_request["sessionState"]["intent"]["name"]
    if intent_name == "FallbackIntent":
        return handle_fallback(intent_request)
    # Other intents are routed by the contact flow; nothing to say here.
    session_attributes = get_session_attributes(intent_request)
    session_attributes["next_action"] = ""
    return close(intent_request, session_attributes, [])


def lambda_handler(event, context):
    if "Details" in event:  # invoked directly by a contact flow, not by Lex
        return None
    return dispatch(event)
