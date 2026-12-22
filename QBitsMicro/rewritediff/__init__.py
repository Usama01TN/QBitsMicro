# coding=utf-8
"""
rewritediff package: RewriteDiffWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .rewritediff import RewriteDiffWidget
except ImportError:
    from rewritediff import RewriteDiffWidget

__all__ = ['RewriteDiffWidget']  # type: list[str]
