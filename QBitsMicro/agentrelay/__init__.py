# coding=utf-8
"""
agentrelay package: AgentRelayWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .agentrelay import AgentRelayWidget
except ImportError:
    from agentrelay import AgentRelayWidget

__all__ = ['AgentRelayWidget']  # type: list[str]
