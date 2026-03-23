"""
Package llm — Agent intelligent pour l'interface homme-machine.

Ce module fournit l'agent LLM qui sert d'intermédiaire entre
les opérateurs et le système de planification.
"""

from .agent import AgentPlanification
from .client import LLMClient, detect_provider, DEFAULT_MODELS

__all__ = [
    "AgentPlanification",
    "LLMClient",
    "detect_provider",
    "DEFAULT_MODELS",
]