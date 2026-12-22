# coding=utf-8
"""
agentgate package: AgentGateWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .agentgate import AgentGateWidget
except ImportError:
    from agentgate import AgentGateWidget

__all__ = ['AgentGateWidget']  # type: list[str]
