# coding=utf-8
"""
rubbersegment package: RubberSegmentWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .rubbersegment import RubberSegmentWidget
except:
    from rubbersegment import RubberSegmentWidget

__all__ = ['RubberSegmentWidget']  # type: list[str]
