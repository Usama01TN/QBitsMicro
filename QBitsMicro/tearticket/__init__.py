# coding=utf-8
"""
tearticket package: TearTicketWidget.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

try:
    from .tearticket import TearTicketWidget
except:
    from tearticket import TearTicketWidget

__all__ = ['TearTicketWidget']  # type: list[str]
