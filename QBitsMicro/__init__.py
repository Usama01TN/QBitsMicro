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
    from .activityribbon import ActivityRibbonWidget
    from .ghostcomplete import GhostCompleteWidget
    from .contextmeter import ContextMeterWidget
    from .flyingbutton import FlyingButtonWidget
    from .chapterrail import ChapterRailWidget
    from .mentiondeck import MentionDeckWidget
    from .rewritediff import RewriteDiffWidget
    from .sourcestack import SourceStackWidget
    from .agentrelay import AgentRelayWidget
    from .pincluster import PinClusterWidget
    from .agentgate import AgentGateWidget
    from .focuslens import FocusLensWidget
    from .keyreveal import KeyRevealWidget
    from .signalorb import SignalOrbWidget
    from .timewheel import TimeWheelWidget
    from .trimrange import TrimRangeWidget
    from .foldsend import FoldSendWidget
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
    from activityribbon import ActivityRibbonWidget
    from ghostcomplete import GhostCompleteWidget
    from contextmeter import ContextMeterWidget
    from flyingbutton import FlyingButtonWidget
    from chapterrail import ChapterRailWidget
    from mentiondeck import MentionDeckWidget
    from rewritediff import RewriteDiffWidget
    from sourcestack import SourceStackWidget
    from agentrelay import AgentRelayWidget
    from pincluster import PinClusterWidget
    from agentgate import AgentGateWidget
    from focuslens import FocusLensWidget
    from keyreveal import KeyRevealWidget
    from signalorb import SignalOrbWidget
    from timewheel import TimeWheelWidget
    from trimrange import TrimRangeWidget
    from foldsend import FoldSendWidget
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
    'ActivityRibbonWidget',
    'AgentGateWidget',
    'AgentRelayWidget',
    'BellToggleWidget',
    'BranchedMenuWidget',
    'CallChipWidget',
    'ChapterRailWidget',
    'CodeSlotsWidget',
    'CometDialWidget',
    'ContextMeterWidget',
    'DodgeFieldWidget',
    'FlipCardWidget',
    'FlyingButtonWidget',
    'FocusLensWidget',
    'FoldSendWidget',
    'FolderFloatWidget',
    'FuseButtonWidget',
    'GhostCompleteWidget',
    'GlideSelectWidget',
    'HoldButtonWidget',
    'JellyRadioWidget',
    'KeyRevealWidget',
    'LatticeLoaderWidget',
    'MentionDeckWidget',
    'PaperCrumpleWidget',
    'PeekRatingWidget',
    'PinClusterWidget',
    'PromptBarWidget',
    'PulseHeartWidget',
    'RefineFrameWidget',
    'RewriteDiffWidget',
    'RubberSegmentWidget',
    'ScrubFieldWidget',
    'ShredderWidget',
    'SignalOrbWidget',
    'SlideCommitWidget',
    'SlingButtonWidget',
    'SloshGaugeWidget',
    'SourceStackWidget',
    'SpringCheckWidget',
    'SquishSwitchWidget',
    'StatusMarkWidget',
    'SwipeRowWidget',
    'SwipeToastWidget',
    'TearTicketWidget',
    'ThoughtLineWidget',
    'TimeWheelWidget',
    'TrimRangeWidget',
    'VoicePillWidget',
    'WakeSliderWidget',
    'WarmTooltipWidget',
    'warmTooltip',
]  # type: list[str]
