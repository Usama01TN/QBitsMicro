# coding=utf-8
"""
dodgefield package: DodgeFieldWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .dodgefield import DodgeFieldWidget
except:
    from dodgefield import DodgeFieldWidget

__all__ = ['DodgeFieldWidget']  # type: list[str]
