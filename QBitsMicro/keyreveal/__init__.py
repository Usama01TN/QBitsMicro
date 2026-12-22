# coding=utf-8
"""
keyreveal package: KeyRevealWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .keyreveal import KeyRevealWidget
except ImportError:
    from keyreveal import KeyRevealWidget

__all__ = ['KeyRevealWidget']  # type: list[str]
