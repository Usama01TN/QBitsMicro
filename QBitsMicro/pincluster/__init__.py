# coding=utf-8
"""
pincluster package: PinClusterWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .pincluster import PinClusterWidget
except ImportError:
    from pincluster import PinClusterWidget

__all__ = ['PinClusterWidget']  # type: list[str]
