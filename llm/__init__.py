"""
Package llm — Agent intelligent pour l'interface homme-machine.

Ce module fournit l'agent LLM qui sert d'intermédiaire entre
les opérateurs et le système de planification.
"""

from .agent import AgentPlanification

__all__ = [
    "AgentPlanification",
]