# coding=utf-8
"""
warmtooltip package: WarmTooltipWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .warmtooltip import WarmTooltipWidget, warmTooltip
except:
    from warmtooltip import WarmTooltipWidget, warmTooltip

__all__ = ['WarmTooltipWidget', 'warmTooltip']  # type: list[str]
