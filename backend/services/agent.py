from services.llm import generate_with_tools, generate_with_tools_stream
from services.prompt import build_messages
from services.tools import TOOLS, get_schemas


MAX_ITERATION = 25


def _summarize_tool_result(tool_name, tool_input, tool_result):
    text = tool_result.get("text", "")

    if tool_name == "list_laws":
        lines = [l for l in text.split("\n") if l.startswith("- ")]
        return {"count": len(lines)}

    if tool_name == "law_index":
        lines = [l for l in text.split("\n") if l.startswith("- ")]
        return {"law": tool_input.get("law_name", "all laws"), "sections": len(lines)}

    if tool_name == "law_read":
        return {
            "law": tool_input.get("law_name", ""),
            "section": tool_input.get("section_title", "all sections"),
        }

    if tool_name == "law_search":
        return {
            "query": tool_input.get("query", ""),
            "mode": tool_input.get("mode", "sections"),
        }

    if tool_name == "legal_analysis":
        elements = tool_input.get("elements", [])
        met = sum(1 for e in elements if e.get("status") == "met")
        total = len(elements)
        return {
            "conclusion": tool_input.get("conclusion", ""),
            "elements": f"{met}/{total} met",
            "provision": tool_input.get("provision", "")[:80],
        }

    return {}


def _dedup_sources(sources):
    seen = set()
    out = []
    for s in sources:
        if "law_name" in s:
            key = (s["law_name"], s["section_title"], s["page_number"])
        else:
            key = id(s)
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out

def run(message, history=None):
    """Run the agent loop for one user request."""
    history = history or []
    messages = build_messages(message, history)
    tools = get_schemas()
    all_sources = []

    for i in range(MAX_ITERATION):
        result = generate_with_tools(messages, tools)

        if result["stop_reason"] == "error":
            return {
                    "role": "assistant",
                    "content": result["error"],
                    "sources": _dedup_sources(all_sources),
                    }

        if result["stop_reason"] == "end_turn":
            return {
                    "role": "assistant",
                    "content": result["text"],
                    "sources": _dedup_sources(all_sources),
                    }

        if not result.get("tool_calls"):
            text = result.get("text", "")
            if result["stop_reason"] == "max_tokens" and text:
                text += "\n\n*(Response was truncated due to length. Please ask a more specific question for the remaining details.)*"
            return {
                    "role": "assistant",
                    "content": text,
                    "sources": _dedup_sources(all_sources),
                    }

        messages.append({
            "role": "assistant",
            "content": result["assistant_content"],
        })

        tool_results = []
        for call in result["tool_calls"]:
            try:
                entry = TOOLS[call["tool_name"]]
            except KeyError:
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": call["tool_use_id"],
                    "content": f"Error: unknown tool '{call['tool_name']}'",
                    "is_error": True,
                })
                continue
            try:
                tool_result = entry["function"](**call["tool_input"])
            except Exception as exc:
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": call["tool_use_id"],
                    "content": f"Tool error: {exc}",
                    "is_error": True,
                })
                continue
            all_sources.extend(tool_result.get("sources", []))
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": call["tool_use_id"],
                "content": tool_result["text"],
            })

        messages.append({"role": "user", "content": tool_results})

    return {
        "role": "assistant",
        "content": "I was unable to complete the request within the allowed steps. Please try rephrasing your question.",
        "sources": _dedup_sources(all_sources),
    }


def run_stream(message, history=None):
    """Streaming version of run(). Yields SSE event dicts."""
    history = history or []
    messages = build_messages(message, history)
    tools = get_schemas()
    all_sources = []
    total_input = 0
    total_output = 0
    total_cache_read = 0
    total_cache_create = 0

    for i in range(MAX_ITERATION):
        result_info = None

        for event_type, payload in generate_with_tools_stream(messages, tools):
            if event_type == "text":
                yield {"type": "content", "text": payload}
            elif event_type == "tool_start":
                pass
            elif event_type == "error":
                yield {"type": "error", "message": payload}
                yield {"type": "sources", "sources": _dedup_sources(all_sources)}
                yield {"type": "done"}
                return
            elif event_type == "result":
                result_info = payload

        if result_info is None:
            yield {"type": "error", "message": "No result from model."}
            return

        usage = result_info.get("usage", {})
        total_input += usage.get("input_tokens", 0)
        total_output += usage.get("output_tokens", 0)
        total_cache_read += usage.get("cache_read_input_tokens", 0)
        total_cache_create += usage.get("cache_creation_input_tokens", 0)
        yield {
            "type": "usage",
            "input_tokens": total_input,
            "output_tokens": total_output,
            "cache_read_input_tokens": total_cache_read,
            "cache_creation_input_tokens": total_cache_create,
        }

        if result_info["stop_reason"] == "max_tokens":
            yield {"type": "content", "text": "\n\n*(Response was truncated due to length. Please ask a more specific question for the remaining details.)*"}
            break

        if result_info["stop_reason"] == "repetition":
            yield {"type": "content", "text": "\n\n*(Response was cut short because the model entered a repetition loop. Please try rephrasing your question.)*"}
            break

        if result_info["stop_reason"] == "end_turn":
            break

        if not result_info["tool_calls"]:
            break

        messages.append({
            "role": "assistant",
            "content": result_info["content_blocks"],
        })

        tool_results = []
        for call in result_info["tool_calls"]:
            tool_name = call["name"]
            tool_input = call["input"]
            tool_id = call["id"]

            yield {
                "type": "tool_start",
                "tool_id": tool_id,
                "tool": tool_name,
                "input": tool_input,
            }

            try:
                entry = TOOLS[tool_name]
            except KeyError:
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": f"Error: unknown tool '{tool_name}'",
                    "is_error": True,
                })
                yield {"type": "tool_done", "tool_id": tool_id, "summary": {}, "is_error": True}
                continue
            try:
                tool_result = entry["function"](**tool_input)
            except Exception as exc:
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": f"Tool error: {exc}",
                    "is_error": True,
                })
                yield {"type": "tool_done", "tool_id": tool_id, "summary": {}, "is_error": True}
                continue

            all_sources.extend(tool_result.get("sources", []))
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_id,
                "content": tool_result["text"],
            })
            yield {
                "type": "tool_done",
                "tool_id": tool_id,
                "summary": _summarize_tool_result(tool_name, tool_input, tool_result),
                "is_error": False,
            }

        messages.append({"role": "user", "content": tool_results})
    else:
        yield {
            "type": "content",
            "text": "\n\nI was unable to complete the request within the allowed steps. Please try rephrasing your question.",
        }

    yield {"type": "sources", "sources": _dedup_sources(all_sources)}
    yield {"type": "done"}
