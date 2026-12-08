from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.agents.nodes import (
    classify_intent_node,
    draft_response_node,
    extract_lead_node,
    guard_input_node,
    human_handover_node,
    make_tools_node,
    qualify_lead_node,
    validate_response_node,
)
from app.agents.routing import (
    route_after_guard,
    route_after_qualification,
    route_after_validation,
)
from app.agents.state import AgentState


def build_agent_graph(db: Session):
    builder = StateGraph(AgentState)

    builder.add_node("guard_input", guard_input_node)
    builder.add_node("classify", classify_intent_node)
    builder.add_node("extract", extract_lead_node)
    builder.add_node("qualify", qualify_lead_node)
    builder.add_node("tools", make_tools_node(db))
    builder.add_node("draft", draft_response_node)
    builder.add_node("validate", validate_response_node)
    builder.add_node("human", human_handover_node)

    builder.add_edge(START, "guard_input")
    builder.add_conditional_edges(
        "guard_input",
        route_after_guard,
        {
            "human": "human",
            "classify": "classify",
        },
    )
    builder.add_edge("classify", "extract")
    builder.add_edge("extract", "qualify")
    builder.add_conditional_edges(
        "qualify",
        route_after_qualification,
        {
            "human": "human",
            "draft": "draft",
            "tools": "tools",
        },
    )
    builder.add_edge("tools", "draft")
    builder.add_edge("draft", "validate")
    builder.add_conditional_edges(
        "validate",
        route_after_validation,
        {
            "human": "human",
            "done": END,
        },
    )
    builder.add_edge("human", END)

    return builder.compile()
