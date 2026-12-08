from app.agents.state import AgentState


def route_after_guard(state: AgentState) -> str:
    if state.get("requires_human"):
        return "human"
    return "classify"


def route_after_qualification(state: AgentState) -> str:
    if state.get("requires_human"):
        return "human"
    if state.get("intent") == "spam_irrelevant":
        return "draft"
    return "tools"


def route_after_validation(state: AgentState) -> str:
    if state.get("requires_human"):
        return "human"
    return "done"
