"""Legal analysis tool — forces structured reasoning before answering.

This tool does not call any external service. Its purpose is to make the model
decompose a provision into elements, test each element against the user's facts,
and surface exceptions and conflicts BEFORE writing its answer.

The structured input schema ensures the model cannot skip the analysis steps.
The formatted output goes back into the conversation context so the final
answer is grounded in explicit reasoning, not just retrieved text.
"""

SCHEMA = {
    "name": "legal_analysis",
    "description": (
        "Analyze a legal provision BEFORE writing your answer. "
        "Use this after you have found the relevant law text through "
        "law_search or law_read. Break the provision into its elements, "
        "test each element against the user's facts, check for exceptions, "
        "and reach a conclusion. You MUST use this tool for situational "
        "questions where a citizen describes what happened to them. "
        "Skip it only for simple factual lookups like 'what is the penalty "
        "for theft' or browsing questions like 'what does the Labour Law cover'."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "provision": {
                "type": "string",
                "description": (
                    "The provision being analyzed. Include the law name, "
                    "article number, and the key text. Example: "
                    "'Labour Law, Article 73 - An employer shall not "
                    "terminate an employee during maternity leave.'"
                ),
            },
            "elements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "element": {
                            "type": "string",
                            "description": "A condition or requirement stated in the provision.",
                        },
                        "status": {
                            "type": "string",
                            "enum": ["met", "not_met", "unclear"],
                            "description": (
                                "Whether the user's facts satisfy this element. "
                                "'met' = clearly satisfied, 'not_met' = clearly not "
                                "satisfied, 'unclear' = insufficient facts to determine."
                            ),
                        },
                        "reasoning": {
                            "type": "string",
                            "description": (
                                "Brief explanation of why this element is met, not met, "
                                "or unclear based on the user's facts."
                            ),
                        },
                    },
                    "required": ["element", "status", "reasoning"],
                },
                "description": (
                    "Each condition or requirement in the provision, with "
                    "whether the user's facts satisfy it."
                ),
            },
            "exceptions": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Any exceptions, defenses, or carve-outs found in the same "
                    "law or related provisions that could change the outcome. "
                    "Include the source. Use an empty array if none found."
                ),
            },
            "conflicts": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Any conflicts with higher law (Constitution), newer law, "
                    "or more specific law. Include which law prevails and why. "
                    "Use an empty array if no conflicts."
                ),
            },
            "conclusion": {
                "type": "string",
                "enum": ["applies", "does_not_apply", "partially_applies"],
                "description": (
                    "'applies' = all elements met, no blocking exceptions. "
                    "'does_not_apply' = key elements not met or exception blocks it. "
                    "'partially_applies' = some elements met but others unclear or "
                    "not met, or the provision is relevant but not decisive."
                ),
            },
            "practical_effect": {
                "type": "string",
                "description": (
                    "What this means for the user in plain language. What "
                    "penalty, remedy, obligation, or right follows from this "
                    "conclusion? Include amounts, timeframes, or procedures "
                    "if stated in the law."
                ),
            },
        },
        "required": [
            "provision",
            "elements",
            "exceptions",
            "conflicts",
            "conclusion",
            "practical_effect",
        ],
    },
}


def legal_analysis(provision, elements, exceptions, conflicts,
                   conclusion, practical_effect):
    """Format the structured analysis as readable text for the conversation."""

    lines = []
    lines.append(f"## Analysis: {provision[:120]}{'...' if len(provision) > 120 else ''}")
    lines.append("")

    met = sum(1 for e in elements if e["status"] == "met")
    not_met = sum(1 for e in elements if e["status"] == "not_met")
    unclear = sum(1 for e in elements if e["status"] == "unclear")
    lines.append(f"Elements: {met} met, {not_met} not met, {unclear} unclear")
    lines.append("")

    for i, e in enumerate(elements, 1):
        icon = {"met": "[YES]", "not_met": "[NO]", "unclear": "[?]"}[e["status"]]
        lines.append(f"  {i}. {icon} {e['element']}")
        lines.append(f"     {e['reasoning']}")

    if exceptions:
        lines.append("")
        lines.append("Exceptions/Defenses:")
        for ex in exceptions:
            lines.append(f"  - {ex}")

    if conflicts:
        lines.append("")
        lines.append("Hierarchy/Conflicts:")
        for c in conflicts:
            lines.append(f"  - {c}")

    lines.append("")
    conclusion_label = {
        "applies": "APPLIES",
        "does_not_apply": "DOES NOT APPLY",
        "partially_applies": "PARTIALLY APPLIES",
    }[conclusion]
    lines.append(f"Conclusion: {conclusion_label}")
    lines.append(f"Effect: {practical_effect}")

    return {"text": "\n".join(lines), "sources": []}
