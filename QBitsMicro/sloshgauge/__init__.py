# coding=utf-8
"""
sloshgauge package: SloshGaugeWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .sloshgauge import SloshGaugeWidget
except:
    from sloshgauge import SloshGaugeWidget

__all__ = ['SloshGaugeWidget']  # type: list[str]
