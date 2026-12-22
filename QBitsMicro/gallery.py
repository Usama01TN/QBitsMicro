# coding=utf-8
"""
Gallery of every component: pick one on the left to open its demo (with its control panel).
"""
from ManyQt.QtWidgets import QMainWindow, QWidget, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget, QLabel
from ManyQt.QtCore import Qt, pyqtSlot, QSize
from ManyQt.QtGui import QFont, QColor, QIcon
from importlib import import_module
from os.path import dirname, join
from sys import path

if dirname(__file__) not in path:
    path.append(dirname(__file__))

COMPONENTS = [
    ('agentgate', 'AgentGate', 'Buttons & toggles',
     'Permission card with a scope selector and reversible allow or deny decision.'),
    ('belltoggle', 'BellToggle', 'Buttons & toggles',
     'Notification pill: the bell rings, the label crossfades and the pill grows to fit it.'),
    ('foldsend', 'FoldSend', 'Buttons & toggles',
     'Send button that folds into a paper plane, waits for a result and takes flight.'),
    ('fusebutton', 'FuseButton', 'Buttons & toggles',
     'Destructive action with an undo window drawn as a burning fuse around the button.'),
    ('holdbutton', 'HoldButton', 'Buttons & toggles',
     'Press-and-hold confirm button: a wavy liquid fill rises while you hold.'),
    ('jellyradio', 'JellyRadio', 'Buttons & toggles',
     'Radio chips: the picked chip swells and shoves its neighbours aside with jelly springs.'),
    ('pulseheart', 'PulseHeart', 'Buttons & toggles',
     'Like button: the heart shrinks to a dot, swaps color and springs back; the count rolls.'),
    ('rubbersegment', 'RubberSegment', 'Buttons & toggles',
     'Segmented control whose thumb stretches like rubber between options; drag and flick it.'),
    ('slidecommit', 'SlideCommit', 'Buttons & toggles',
     'Slide-to-confirm: the grip stretches into a pill, spins while pending, settles on done or shakes.'),
    ('slingbutton', 'SlingButton', 'Buttons & toggles',
     'Send button you pull back like a slingshot; release past the arm distance to fire a dot burst.'),
    ('springcheck', 'SpringCheck', 'Buttons & toggles',
     'To-do checkbox: the box fills on a spring, the tick draws itself and the label is struck through.'),
    ('squishswitch', 'SquishSwitch', 'Buttons & toggles',
     'A switch whose thumb stretches with its speed, like a drop of jelly; drag or click it.'),
    ('chapterrail', 'ChapterRail', 'Inputs & sliders',
     'Segmented playback rail with chapter snapping and a floating preview.'),
    ('codeslots', 'CodeSlots', 'Inputs & sliders',
     'One-time-code input: springy digit slots, gliding caret, success wash and error drain.'),
    ('cometdial', 'CometDial', 'Inputs & sliders',
     'Circular dial: drag or flick the ring, a velocity comet trails the head, springs settle it.'),
    ('ghostcomplete', 'GhostComplete', 'Inputs & sliders',
     'Reply editor with inline suggestions, word-by-word acceptance and undo.'),
    ('glideselect', 'GlideSelect', 'Inputs & sliders',
     'Compact select whose highlight pill glides between options; press-and-scrub to pick.'),
    ('keyreveal', 'KeyReveal', 'Inputs & sliders',
     'Masked key with hold or toggle reveal, automatic hiding and clipboard feedback.'),
    ('mentiondeck', 'MentionDeck', 'Inputs & sliders',
     'Filter people, agents and documents, then add or remove mention chips.'),
    ('peekrating', 'PeekRating', 'Inputs & sliders',
     'Star rating whose glyphs rise to preview, with a label tip that glides above.'),
    ('promptbar', 'PromptBar', 'Inputs & sliders',
     'AI chat composer: @ sources, / commands, model and effort pickers, morphing send button.'),
    ('scrubfield', 'ScrubField', 'Inputs & sliders',
     'Numeric field you scrub by dragging its label, with rubber-banded limits and a delta ghost.'),
    ('sloshgauge', 'SloshGauge', 'Inputs & sliders',
     'A vertical level gauge whose liquid sloshes, tilts and splashes off the walls as it moves.'),
    ('timewheel', 'TimeWheel', 'Inputs & sliders',
     'Time picker with inertial hour, minute and period wheels and spring settling.'),
    ('trimrange', 'TrimRange', 'Inputs & sliders',
     'Waveform editor with draggable trim handles, a movable range and audio preview.'),
    ('voicepill', 'VoicePill', 'Inputs & sliders',
     'Dictation mic button that opens into a pill with a live waveform, timer and slide-to-cancel.'),
    ('wakeslider', 'WakeSlider', 'Inputs & sliders',
     'Bar-graph slider: moving it raises a travelling wave of bars, like the wake of a boat.'),
    ('agentrelay', 'AgentRelay', 'Navigation & menus',
     'Route work to an agent with a pulse travelling down the selected wire.'),
    ('branchedmenu', 'BranchedMenu', 'Navigation & menus',
     'Collapsible docs sidebar whose tree branches draw a line to the active item.'),
    ('folderfloat', 'FolderFloat', 'Navigation & menus',
     'A folder that opens on hover and floats its notes out as draggable, physics-driven pills.'),
    ('pincluster', 'PinCluster', 'Navigation & menus',
     'Map pins that spring out into a radial picker with a detail card.'),
    ('warmtooltip', 'WarmTooltip', 'Navigation & menus',
     'Tooltip group: after the first delay, moving to another trigger glides one tooltip across.'),
    ('activityribbon', 'ActivityRibbon', 'Status & feedback',
     'Scrubbable activity chart with a rolling readout, delta and time marker.'),
    ('callchip', 'CallChip', 'Status & feedback',
     'Agent tool-call chip: progress fill, live timer, rolling status glyph, error shake + retry.'),
    ('contextmeter', 'ContextMeter', 'Status & feedback',
     'Expandable token budget with a segmented meter and pinnable breakdown.'),
    ('latticeloader', 'LatticeLoader', 'Status & feedback',
     'Tiny dot-matrix "thinking" loader with ten patterns, a timer and done / error marks.'),
    ('refineframe', 'RefineFrame', 'Status & feedback',
     'Image-generation frame: the picture sharpens from coarse mosaic to full detail, stage by stage.'),
    ('signalorb', 'SignalOrb', 'Status & feedback',
     'Animated voice orb that responds to state, input level and the pointer.'),
    ('statusmark', 'StatusMark', 'Status & feedback',
     'Task status glyph: a dashed ring morphs into a spinner, a progress arc, a tick or a cross.'),
    ('thoughtline', 'ThoughtLine', 'Status & feedback',
     'AI "Thinking..." line with a breathing glyph, shimmering label, timer and a foldable trace.'),
    ('swiperow', 'SwipeRow', 'Lists & notifications',
     'iOS-style swipe-to-reveal list row; a full swipe stretches the primary action and folds the row.'),
    ('swipetoast', 'SwipeToast', 'Lists & notifications',
     'Toast that rises in, burns a fuse while it waits, and can be swiped down to dismiss.'),
    ('flipcard', 'FlipCard', 'Cards & surfaces',
     '3D card that flips on click or drag-flick, with pointer tilt, glare and a contact shadow.'),
    ('focuslens', 'FocusLens', 'Cards & surfaces',
     'A moving magnifier with a refractive rim that pins to a point in an image.'),
    ('rewritediff', 'RewriteDiff', 'Cards & surfaces',
     'Review suggested edits one at a time with inline additions, deletions and undo.'),
    ('sourcestack', 'SourceStack', 'Cards & surfaces',
     'Stacked source icons that expand into a browsable citation preview.'),
    ('tearticket', 'TearTicket', 'Cards & surfaces',
     'Perforated ticket: tear the stub off along the holes, paper fibres stretch and snap.'),
    ('dodgefield', 'DodgeField', 'Playful',
     'A button that flees the cursor, taunts you, and gives up after a few dodges.'),
    ('flyingbutton', 'FlyingButton', 'Playful',
     'Jet-powered button that takes off, hovers and lands with a trail of smoke.'),
    ('papercrumple', 'PaperCrumple', 'Playful',
     'Hold an image to crumple it into a paper ball, drag it around, release to smooth it out.'),
    ('shredder', 'Shredder', 'Playful',
     'A sortable list with a paper shredder: drag a row into the slit and it falls out as curling strips.'),
]  # type: list


def demoModule(pkg):
    """
    Import <pkg>.mainwindow, inside this package when installed, else as a loose script.
    :param pkg: str | unicode | QString
    :return: module
    """
    if __package__:
        return import_module('.{}.mainwindow'.format(pkg), __package__)
    return import_module('{}.mainwindow'.format(pkg))


class Gallery(QMainWindow):
    """
    Gallery class.
    """

    def __init__(self, *args, **kwargs):
        """
        :param args: any
        :param kwargs: any
        """
        super(Gallery, self).__init__(*args, **kwargs)
        self.setWindowTitle(self.tr('QBitsMicro - ManyQt gallery'))
        self.setWindowIcon(QIcon(join(dirname(__file__), 'logo.png')))
        self.resize(1320, 760)
        self.__m_list = QListWidget()  # type: QListWidget
        self.__m_list.setFixedWidth(230)
        self.__m_list.setIconSize(QSize(20, 20))
        self.__m_list.setStyleSheet(
            'QListWidget { background: #0f0f11; color: #d4d4d8; border: 0; padding: 8px; font-size: 13px; }'
            'QListWidget::item { padding: 6px 8px; border-radius: 6px; }'
            'QListWidget::item:selected { background: #27272a; color: #fafafa; }')
        self.__m_stack = QStackedWidget()  # type: QStackedWidget
        self.__m_pages = {}  # type: dict
        category = None
        for pkg, name, cat, summary in COMPONENTS:
            if cat != category:
                category = cat
                head = QListWidgetItem(cat.upper())  # type: QListWidgetItem
                head.setFlags(Qt.NoItemFlags)
                f = QFont(self.font())  # type: QFont
                f.setPointSizeF(f.pointSizeF() * 0.8)
                f.setBold(True)
                head.setFont(f)
                head.setForeground(QColor('#71717a'))
                self.__m_list.addItem(head)
            item = QListWidgetItem(name)  # type: QListWidgetItem
            item.setData(Qt.UserRole, pkg)
            item.setIcon(QIcon(join(dirname(__file__), pkg, 'logo.png')))
            item.setToolTip(summary)
            self.__m_list.addItem(item)
        self.__m_list.currentItemChanged.connect(self.onPick)
        wdg = QWidget()  # type: QWidget
        layout = QHBoxLayout(wdg)  # type: QHBoxLayout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.__m_list)
        layout.addWidget(self.__m_stack, 1)
        self.setCentralWidget(wdg)
        self.__m_list.setCurrentRow(1)

    @pyqtSlot(QListWidgetItem, QListWidgetItem)
    def onPick(self, item, previous):
        """
        Load the demo window of the picked package (lazily) and show it.
        :param item: QListWidgetItem
        :param previous: QListWidgetItem
        :return: None
        """
        if item is None or not item.data(Qt.UserRole):
            return
        pkg = item.data(Qt.UserRole)  # type: str
        page = self.__m_pages.get(pkg)
        if page is None:
            try:
                page = demoModule(pkg).MainWindow()
                page.setWindowFlags(Qt.Widget)
            except Exception as e:
                page = QLabel('Could not load {}: {}'.format(pkg, e))
            self.__m_pages[pkg] = page
            self.__m_stack.addWidget(page)
        self.__m_stack.setCurrentWidget(page)


def main():
    """
    Console / GUI entry point: open the gallery.
    :return: (int) exit code.
    """
    from ManyQt.QtWidgets import QApplication
    from sys import argv
    a = QApplication.instance() or QApplication(argv)  # type: QApplication
    w = Gallery()  # type: Gallery
    w.show()
    return a.exec_()
