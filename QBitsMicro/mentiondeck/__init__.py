# coding=utf-8
"""
mentiondeck package: MentionDeckWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .mentiondeck import MentionDeckWidget
except ImportError:
    from mentiondeck import MentionDeckWidget

__all__ = ['MentionDeckWidget']  # type: list[str]
