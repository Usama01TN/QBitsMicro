# coding=utf-8
"""
branchedmenu package: BranchedMenuWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .branchedmenu import BranchedMenuWidget
except:
    from branchedmenu import BranchedMenuWidget

__all__ = ['BranchedMenuWidget']  # type: list[str]
