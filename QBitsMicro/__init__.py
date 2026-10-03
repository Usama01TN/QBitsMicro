# coding=utf-8
"""
QBitsMicro: ManyQt ports of the React Bits "Micro" components.
"""
from os.path import dirname
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

__version__ = '0.1.0'  # type: str

try:
    from .warmtooltip import WarmTooltipWidget, warmTooltip
    from .latticeloader import LatticeLoaderWidget
    from .rubbersegment import RubberSegmentWidget
    from .branchedmenu import BranchedMenuWidget
    from .papercrumple import PaperCrumpleWidget
    from .squishswitch import SquishSwitchWidget
    from .springcheck import SpringCheckWidget
    from .slingbutton import SlingButtonWidget
    from .slidecommit import SlideCommitWidget
    from .refineframe import RefineFrameWidget
    from .folderfloat import FolderFloatWidget
    from .glideselect import GlideSelectWidget
    from .thoughtline import ThoughtLineWidget
    from .scrubfield import ScrubFieldWidget
    from .fusebutton import FuseButtonWidget
    from .belltoggle import BellToggleWidget
    from .dodgefield import DodgeFieldWidget
    from .holdbutton import HoldButtonWidget
    from .pulseheart import PulseHeartWidget
    from .jellyradio import JellyRadioWidget
    from .peekrating import PeekRatingWidget
    from .statusmark import StatusMarkWidget
    from .sloshgauge import SloshGaugeWidget
    from .wakeslider import WakeSliderWidget
    from .swipetoast import SwipeToastWidget
    from .tearticket import TearTicketWidget
    from .codeslots import CodeSlotsWidget
    from .cometdial import CometDialWidget
    from .promptbar import PromptBarWidget
    from .voicepill import VoicePillWidget
    from .callchip import CallChipWidget
    from .flipcard import FlipCardWidget
    from .shredder import ShredderWidget
    from .swiperow import SwipeRowWidget
except:
    from warmtooltip import WarmTooltipWidget, warmTooltip
    from latticeloader import LatticeLoaderWidget
    from rubbersegment import RubberSegmentWidget
    from branchedmenu import BranchedMenuWidget
    from papercrumple import PaperCrumpleWidget
    from squishswitch import SquishSwitchWidget
    from springcheck import SpringCheckWidget
    from slingbutton import SlingButtonWidget
    from slidecommit import SlideCommitWidget
    from refineframe import RefineFrameWidget
    from folderfloat import FolderFloatWidget
    from glideselect import GlideSelectWidget
    from thoughtline import ThoughtLineWidget
    from scrubfield import ScrubFieldWidget
    from fusebutton import FuseButtonWidget
    from belltoggle import BellToggleWidget
    from dodgefield import DodgeFieldWidget
    from holdbutton import HoldButtonWidget
    from pulseheart import PulseHeartWidget
    from jellyradio import JellyRadioWidget
    from peekrating import PeekRatingWidget
    from statusmark import StatusMarkWidget
    from sloshgauge import SloshGaugeWidget
    from wakeslider import WakeSliderWidget
    from swipetoast import SwipeToastWidget
    from tearticket import TearTicketWidget
    from codeslots import CodeSlotsWidget
    from cometdial import CometDialWidget
    from promptbar import PromptBarWidget
    from voicepill import VoicePillWidget
    from callchip import CallChipWidget
    from flipcard import FlipCardWidget
    from shredder import ShredderWidget
    from swiperow import SwipeRowWidget

__all__ = [
    'BellToggleWidget',
    'BranchedMenuWidget',
    'CallChipWidget',
    'CodeSlotsWidget',
    'CometDialWidget',
    'DodgeFieldWidget',
    'FlipCardWidget',
    'FolderFloatWidget',
    'FuseButtonWidget',
    'GlideSelectWidget',
    'HoldButtonWidget',
    'JellyRadioWidget',
    'LatticeLoaderWidget',
    'PaperCrumpleWidget',
    'PeekRatingWidget',
    'PromptBarWidget',
    'PulseHeartWidget',
    'RefineFrameWidget',
    'RubberSegmentWidget',
    'ScrubFieldWidget',
    'ShredderWidget',
    'SlideCommitWidget',
    'SlingButtonWidget',
    'SloshGaugeWidget',
    'SpringCheckWidget',
    'SquishSwitchWidget',
    'StatusMarkWidget',
    'SwipeRowWidget',
    'SwipeToastWidget',
    'TearTicketWidget',
    'ThoughtLineWidget',
    'VoicePillWidget',
    'WakeSliderWidget',
    'WarmTooltipWidget',
    'warmTooltip',
]  # type: list[str]
