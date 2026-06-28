"""Tool registry: the single source of truth for every tool Kram exposes.

The agent loop reads this dict to know (a) which tool schemas to send to the
model and (b) which Python function to run when the model asks for a tool.
Adding a new tool is one entry here.
"""

from services.tools.search import INDEX_SCHEMA as LAW_INDEX_SCHEMA
from services.tools.search import READ_SCHEMA as LAW_READ_SCHEMA
from services.tools.search import SEARCH_SCHEMA as LAW_SEARCH_SCHEMA
from services.tools.search import law_index, law_read, law_search
from services.tools.inventory import SCHEMA as LIST_LAWS_SCHEMA
from services.tools.inventory import list_laws
from services.tools.analysis import SCHEMA as LEGAL_ANALYSIS_SCHEMA
from services.tools.analysis import legal_analysis

TOOLS = {
        "law_index": {
            "schema": LAW_INDEX_SCHEMA,
            "function": law_index,
            },
        "law_read": {
            "schema": LAW_READ_SCHEMA,
            "function": law_read,
            },
        "law_search": {
            "schema": LAW_SEARCH_SCHEMA,
            "function": law_search,
            },
        "list_laws": {
            "schema": LIST_LAWS_SCHEMA,
            "function": list_laws,
            },
        "legal_analysis": {
            "schema": LEGAL_ANALYSIS_SCHEMA,
            "function": legal_analysis,
            },
        }

def get_schemas():
    """Return the list of schemas to send to the model."""
    return [tool["schema"] for tool in TOOLS.values()]

def run_tool(name, arguments):
    """Look up a tool by name and run it with the model's arguments.

    Returns the standard tool-result dict {"text": ..., "sources": [...]}.
    Raises KeyError if the model invents a tool name that does not exist -- the agent loop
    catches that and tells the model.
    """
    tool = TOOLS[name]
    return tool["function"](**arguments)
