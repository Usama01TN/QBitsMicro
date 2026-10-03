# coding=utf-8
"""
promptbar package: PromptBarWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .promptbar import PromptBarWidget
except:
    from promptbar import PromptBarWidget

__all__ = ['PromptBarWidget']  # type: list[str]
