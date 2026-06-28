import boto3
import json
import os
import time

from botocore.exceptions import ClientError
from botocore.config import Config

# AWS Bedrock API
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "60"))
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.3"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "8192"))

MODEL_ID = os.getenv("LLM_MODEL_ID", "global.anthropic.claude-haiku-4-5-20251001-v1:0")


# connect_timeout is short on purpose: when NAT has silently dropped a
# pooled connection, the reconnect should fail fast and be retried, not
# hang for the full read timeout.
client = boto3.client(
    "bedrock-runtime",
    region_name=AWS_REGION,
    config=Config(
        connect_timeout=5,
        read_timeout=LLM_TIMEOUT,
        retries={"max_attempts": 2, "mode": "adaptive"},
        tcp_keepalive=True,
    ),
)


def _cache_marker():
    return {"type": "ephemeral", "ttl": "1h"}


def _with_cache_breakpoint(tools):
    if not tools:
        return tools
    tools = [dict(t) for t in tools]
    tools[-1]["cache_control"] = _cache_marker()
    return tools


def _with_message_cache(messages):
    if not messages:
        return messages
    messages = list(messages)
    last = dict(messages[-1])
    content = last["content"]
    if isinstance(content, str):
        last["content"] = [
            {"type": "text", "text": content,
             "cache_control": _cache_marker()}
        ]
    elif isinstance(content, list) and content:
        content = list(content)
        content[-1] = dict(content[-1])
        content[-1]["cache_control"] = _cache_marker()
        last["content"] = content
    messages[-1] = last
    return messages


def generate_with_tools(messages, tools):
    """One non-streaming Bedrock call that may return text or tool requests.

    Returns one of:

      {"stop_reason": "end_turn",
       "text": "<final answer>",
       "assistant_content": [<content blocks>]}

      {"stop_reason": "tool_use",
       "tool_calls": [{"tool_use_id", "tool_name", "tool_input"}, ...],
       "assistant_content": [<content blocks including tool_use>]}

      {"stop_reason": "error", "error": "<message>"}
    """
    system_msg = next(
        (m["content"] for m in messages if m["role"] == "system"), ""
    )
    chat_messages = [m for m in messages if m["role"] != "system"]

    cached_tools = _with_cache_breakpoint(tools)

    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "system": [{"type": "text", "text": system_msg, "cache_control": _cache_marker()}],
        "messages": _with_message_cache(chat_messages),
        "tools": cached_tools,
    }

    for attempt in range(4):
        try:
            resp = client.invoke_model(modelId=MODEL_ID, body=json.dumps(body))
            payload = json.loads(resp["body"].read())
            break
        except ClientError as e:
            code = e.response["Error"]["Code"]
            if code == "AccessDeniedException":
                return {"stop_reason": "error",
                        "error": "Bedrock access denied. Check IAM or model access."}
            if code == "ThrottlingException" and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            return {"stop_reason": "error",
                    "error": "I'm receiving too many requests right now. Please try again in a moment."}
        except Exception as e:
            return {"stop_reason": "error", "error": f"Unexpected: {e}"}
    else:
        return {"stop_reason": "error",
                "error": "I'm receiving too many requests right now. Please try again in a moment."}

    stop_reason = payload.get("stop_reason")
    content_blocks = payload.get("content", [])
    usage = payload.get("usage", {})
    print(f"[bedrock] usage: {usage}")

    if stop_reason == "tool_use":
        tool_blocks = [
            b for b in content_blocks if b.get("type") == "tool_use"
        ]
        if not tool_blocks:
            return {"stop_reason": "error",
                    "error": "stop_reason was tool_use but no tool_use block found"}
        return {
            "stop_reason": "tool_use",
            "tool_calls": [
                {
                    "tool_use_id": b["id"],
                    "tool_name": b["name"],
                    "tool_input": b.get("input", {}),
                }
                for b in tool_blocks
            ],
            "assistant_content": content_blocks,
            "usage": usage,
        }

    text_parts = [
        b.get("text", "") for b in content_blocks if b.get("type") == "text"
    ]
    return {
        "stop_reason": stop_reason or "end_turn",
        "text": "".join(text_parts),
        "assistant_content": content_blocks,
        "usage": usage,
    }

def _detect_repetition(buf, min_pattern=8, threshold=4):
    """Check if the tail of buf contains a short pattern repeated many times."""
    n = len(buf)
    for plen in range(min_pattern, n // threshold + 1):
        pattern = buf[-plen:]
        count = 0
        pos = n - plen
        while pos >= 0 and buf[pos:pos + plen] == pattern:
            count += 1
            pos -= plen
        if count >= threshold:
            return True
    return False


def generate_with_tools_stream(messages, tools):
    """Streaming generate_with_tools. Yields (type, payload) tuples."""
    system_msg = next(
        (m["content"] for m in messages if m["role"] == "system"), ""
    )
    chat_messages = [m for m in messages if m["role"] != "system"]

    cached_tools = _with_cache_breakpoint(tools)

    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "system": [{"type": "text", "text": system_msg, "cache_control": _cache_marker()}],
        "messages": _with_message_cache(chat_messages),
        "tools": cached_tools,
    }

    response = None
    for attempt in range(4):
        try:
            response = client.invoke_model_with_response_stream(
                modelId=MODEL_ID, body=json.dumps(body),
            )
            break
        except ClientError as e:
            code = e.response["Error"]["Code"]
            if code == "AccessDeniedException":
                yield ("error", "Bedrock access denied. Check IAM or model access.")
                return
            if code == "ThrottlingException" and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            yield ("error", "I'm receiving too many requests right now. Please try again in a moment.")
            return
        except Exception as e:
            yield ("error", f"Unexpected: {e}")
            return
    if response is None:
        yield ("error", "I'm receiving too many requests right now. Please try again in a moment.")
        return

    content_blocks = []
    tool_json_parts = []
    stop_reason = None
    usage = {}
    _rep_buf = ""
    _REP_WINDOW = 300
    _REP_MIN_PATTERN = 8
    _REP_THRESHOLD = 4

    try:
        for event in response["body"]:
            chunk = json.loads(event["chunk"]["bytes"])
            ctype = chunk["type"]

            if ctype == "message_start":
                usage = chunk.get("message", {}).get("usage", {})

            elif ctype == "content_block_start":
                block = chunk["content_block"]
                content_blocks.append(dict(block))
                if block["type"] == "tool_use":
                    tool_json_parts = []
                    yield ("tool_start", {
                        "id": block["id"],
                        "name": block["name"],
                    })

            elif ctype == "content_block_delta":
                delta = chunk["delta"]
                idx = chunk["index"]
                if delta["type"] == "text_delta":
                    text = delta["text"]
                    content_blocks[idx]["text"] = (
                        content_blocks[idx].get("text", "") + text
                    )
                    _rep_buf = (_rep_buf + text)[-_REP_WINDOW:]
                    if len(_rep_buf) >= _REP_MIN_PATTERN * _REP_THRESHOLD:
                        if _detect_repetition(_rep_buf, _REP_MIN_PATTERN, _REP_THRESHOLD):
                            print("[bedrock] repetition loop detected, truncating")
                            stop_reason = "repetition"
                            break
                    yield ("text", text)
                elif delta["type"] == "input_json_delta":
                    tool_json_parts.append(delta["partial_json"])

            elif ctype == "content_block_stop":
                idx = chunk["index"]
                if content_blocks[idx]["type"] == "tool_use":
                    raw = "".join(tool_json_parts)
                    content_blocks[idx]["input"] = (
                        json.loads(raw) if raw else {}
                    )
                    tool_json_parts = []

            elif ctype == "message_delta":
                stop_reason = chunk.get("delta", {}).get("stop_reason")
                delta_usage = chunk.get("usage", {})
                if delta_usage:
                    usage["output_tokens"] = delta_usage.get("output_tokens", usage.get("output_tokens", 0))

    except Exception as e:
        yield ("error", f"Stream interrupted: {e}")
        return

    print(f"[bedrock] usage: {usage}")

    tool_calls = [
        {
            "id": b["id"],
            "name": b["name"],
            "input": b.get("input", {}),
            "tool_use_id": b["id"],
            "tool_name": b["name"],
            "tool_input": b.get("input", {}),
        }
        for b in content_blocks
        if b["type"] == "tool_use"
    ]

    yield ("result", {
        "stop_reason": stop_reason or "end_turn",
        "content_blocks": content_blocks,
        "tool_calls": tool_calls,
        "usage": usage,
    })


def health_check():
    """One tiny Bedrock call to verify IAM, region, and model ID at boot.
    Returns None on success, an error string on failure."""
    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }
    try:
        client.invoke_model(modelId=MODEL_ID, body=json.dumps(body))
        return None
    except ClientError as e:
        return f"Bedrock health check failed: {e.response['Error']['Code']}"
    except Exception as e:
        return f"Bedrock health check failed: {e}"
