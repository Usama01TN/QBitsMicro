# coding=utf-8
"""
slidecommit package: SlideCommitWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .slidecommit import SlideCommitWidget
except:
    from slidecommit import SlideCommitWidget

__all__ = ['SlideCommitWidget']  # type: list[str]
