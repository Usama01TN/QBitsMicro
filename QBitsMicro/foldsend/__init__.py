# coding=utf-8
"""
foldsend package: FoldSendWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .foldsend import FoldSendWidget
except ImportError:
    from foldsend import FoldSendWidget

__all__ = ['FoldSendWidget']  # type: list[str]
