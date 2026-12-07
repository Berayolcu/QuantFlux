"""
QuantFlux AI Copilot Modular Agentic Package.
- Layer 1 (`nlu.py`): Deterministic Turkish NLU (Intent Classification & Numeric Parameter Extraction).
- Layer 2 (`tools.py`): Agentic Quantitative Tool Orchestrator & Safe Frontend `ui_actions` Engine.
- Layer 3 (`evalops.py`): Advanced EvalOps Numerical Faithfulness Auditor & Hallucination Shield.
"""

from backend.copilot.evalops import (
    HALLUCINATION_SHIELD_PREFIX,
    STRUCTURAL_CONSTANTS,
    apply_hallucination_shield,
    audit_copilot_response,
    build_eval_meta,
    extract_grounded_number_index,
)
from backend.copilot.nlu import (
    CANONICAL_INTENTS,
    SECTOR_KEYWORD_MAP,
    VIEW_KEYWORD_MAP,
    analyze_user_intent,
)
from backend.copilot.tools import (
    VIEW_ACTION_LABELS,
    build_ui_actions,
    make_trace_entry,
    run_bist100_screener_tool,
    run_custom_stress_tool,
    run_multi_compare_tool,
)

__all__ = [
    "CANONICAL_INTENTS",
    "HALLUCINATION_SHIELD_PREFIX",
    "SECTOR_KEYWORD_MAP",
    "STRUCTURAL_CONSTANTS",
    "VIEW_ACTION_LABELS",
    "VIEW_KEYWORD_MAP",
    "analyze_user_intent",
    "apply_hallucination_shield",
    "audit_copilot_response",
    "build_eval_meta",
    "build_ui_actions",
    "extract_grounded_number_index",
    "make_trace_entry",
    "run_bist100_screener_tool",
    "run_custom_stress_tool",
    "run_multi_compare_tool",
]
