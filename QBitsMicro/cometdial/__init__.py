# coding=utf-8
"""
cometdial package: CometDialWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .cometdial import CometDialWidget
except:
    from cometdial import CometDialWidget

__all__ = ['CometDialWidget']  # type: list[str]
