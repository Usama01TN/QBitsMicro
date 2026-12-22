# coding=utf-8
"""
contextmeter package: ContextMeterWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .contextmeter import ContextMeterWidget
except ImportError:
    from contextmeter import ContextMeterWidget

__all__ = ['ContextMeterWidget']  # type: list[str]
