# coding=utf-8
"""Exercise the Micro controls without a display or audio device."""
from os import environ
from os.path import dirname, join
from pytest import fixture
import sys

environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from ManyQt.QtCore import Qt, QEvent, QPoint, QTimer  # noqa: E402
from ManyQt.QtGui import QImage  # noqa: E402
from ManyQt.QtTest import QTest  # noqa: E402
from ManyQt.QtWidgets import QApplication, QLineEdit, QPlainTextEdit  # noqa: E402
import QBitsMicro as micro  # noqa: E402
from QBitsMicro.gallery import COMPONENTS  # noqa: E402


@fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@fixture(autouse=True)
def check_callbacks(app, monkeypatch):
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, error, tb: errors.append(error))
    monkeypatch.setenv('PREFER_REDUCED_MOTION', '1')
    yield
    app.processEvents()
    assert not errors, errors


def test_gallery_icons():
    for pkg, name, category, summary in COMPONENTS:
        path = join(dirname(micro.__file__), pkg, 'logo.png')
        assert not QImage(path).isNull(), pkg


def test_activity_readout():
    changes = []
    rows = [dict(label='A', value=3), dict(label='B', value=5)]
    widget = micro.ActivityRibbonWidget(data=rows, onIndexChange=lambda *args: changes.append(args))
    assert widget.getIndex() == 1
    QTest.keyClick(widget, Qt.Key_Home)
    assert changes == [(0, rows[0])]
    widget.setData([])
    widget.grab()
    QTest.keyClick(widget, Qt.Key_End)
    assert len(changes) == 1


def test_gate_decision_and_undo():
    decisions = []
    widget = micro.AgentGateWidget(onDecision=lambda *args: decisions.append(args))
    QTest.keyClick(widget, Qt.Key_Right)
    widget.respond('allow')
    widget.respond('deny')
    widget.respond(None)
    widget.setShowScope(False)
    widget.respond('deny')
    assert decisions == [('allow', 'session'), (None, 'session'), ('deny', 'once')]


def test_agent_skip_disabled():
    rows = [dict(id=i, name=str(i), disabled=i == 1) for i in range(3)]
    changes = []
    widget = micro.AgentRelayWidget(agents=rows, onChange=changes.append)
    QTest.keyClick(widget, Qt.Key_Down)
    QTest.keyClick(widget, Qt.Key_Down)
    assert changes == [2, 0]
    widget.setAgents([])
    widget.grab()
    assert widget.getValue() is None


def test_chapter_boundaries():
    commits = []
    widget = micro.ChapterRailWidget(chapters=[dict(title='Two', start=30)] * 2, defaultValue=0,
                                     duration=60, onCommit=commits.append)
    QTest.keyClick(widget, Qt.Key_PageUp)
    QTest.keyClick(widget, Qt.Key_End)
    QTest.keyClick(widget, Qt.Key_PageDown)
    assert commits == [30, 60, 0]
    widget.resize(widget.sizeHint())
    QTest.mouseClick(widget, Qt.LeftButton, pos=QPoint(widget.width() // 2 + 3, widget.height() - 24))
    assert commits[-1] == 30


def test_context_selection_clears_on_close():
    selected = []
    widget = micro.ContextMeterWidget(onSelect=selected.append)
    widget.toggle()
    QTest.keyClick(widget, Qt.Key_Down)
    QTest.keyClick(widget, Qt.Key_Return)
    widget.toggle()
    assert selected == [widget.getItems()[0], None]
    widget.setItems([])
    widget.setLimit(0)
    widget.grab()
    assert widget.getLimit() == 1


def test_flying_button_reduced_motion():
    events = []
    button = micro.FlyingButtonWidget(onClick=lambda: events.append(True), trigger='click')
    QTest.keyClick(button, Qt.Key_Space)
    assert events == [True]
    assert not any(timer.isActive() for timer in button.findChildren(QTimer))


def test_lens_normalized_pin():
    changes = []
    image = QImage(20, 20, QImage.Format_RGB32)
    image.fill(Qt.red)
    lens = micro.FocusLensWidget(src=image, onPinChange=changes.append)
    QTest.keyClick(lens, Qt.Key_Space)
    QTest.keyClick(lens, Qt.Key_Right)
    lens.grab()
    QTest.keyClick(lens, Qt.Key_Escape)
    assert changes == [dict(x=0.5, y=0.5), dict(x=0.54, y=0.5), None]


def test_fold_wait_retry_and_completion():
    results = []
    widget = micro.FoldSendWidget(resetDelay=5000, onSuccess=lambda: results.append('ok'), onError=results.append)
    widget.sendRequested.connect(lambda: results.append('started'))
    widget.send()
    widget.send()
    QTest.qWait(70)
    assert widget.getStage() == 'wait'
    widget.rejectSend('failed')
    QTest.qWait(70)
    assert widget.getStage() == 'error'
    widget.send()
    widget.resolveSend()
    QTest.qWait(100)
    assert widget.getStage() == 'done'
    assert results == ['started', 'failed', 'started', 'ok']


def test_ghost_word_completion_undo_and_send():
    sent = []
    widget = micro.GhostCompleteWidget(defaultValue='Good', suggestions=['Good morning everyone'], onSend=sent.append)
    editor = widget.findChild(QPlainTextEdit)
    QTest.keyClick(editor, Qt.Key_Right)
    assert widget.getValue() == 'Good morning'
    QTest.keyClick(editor, Qt.Key_Tab)
    assert widget.getValue() == 'Good morning everyone'
    QTest.keyClick(editor, Qt.Key_Z, Qt.ControlModifier)
    assert widget.getValue() == 'Good'
    QTest.keyClick(editor, Qt.Key_Return, Qt.ControlModifier)
    assert sent == ['Good']
    assert widget.getValue() == ''


def test_ghost_provider_debounce():
    requests = []

    def suggest(query):
        requests.append(query)
        return query + ' more'

    widget = micro.GhostCompleteWidget(suggest=suggest, delay=10)
    widget.setValue('A')
    widget.setValue('B')
    QTest.qWait(80)
    assert requests == ['B']
    assert widget.getSuffix() == ' more'


def test_key_hold_toggle_and_focus_loss(app):
    widget = micro.KeyRevealWidget()
    QTest.keyPress(widget, Qt.Key_Space)
    assert widget.isRevealed()
    QTest.keyRelease(widget, Qt.Key_Space)
    assert not widget.isRevealed()
    widget.setMode('toggle')
    QTest.keyClick(widget, Qt.Key_Space)
    assert widget.isRevealed()
    app.sendEvent(widget, QEvent(QEvent.WindowDeactivate))
    assert not widget.isRevealed()
    widget.reveal()
    widget.setValue('replacement')
    assert not widget.isRevealed()
    widget.setDisabled(True)
    widget.reveal()
    assert not widget.isRevealed()


def test_mention_search_and_removal():
    changes = []
    widget = micro.MentionDeckWidget(onChange=lambda ids, items: changes.append(ids), maxItems=1)
    widget.show()
    edit = widget.findChild(QLineEdit)
    QTest.keyClicks(edit, '@mira')
    QTest.keyClick(edit, Qt.Key_Return)
    assert edit.isReadOnly()
    QTest.keyClick(edit, Qt.Key_Backspace)
    assert changes == [['mira'], []]
    assert not edit.isReadOnly()
    widget.close()


def test_pin_paging_and_selection():
    changes = []
    widget = micro.PinClusterWidget(pins=[dict(id=i, title=str(i)) for i in range(10)], onChange=changes.append)
    for key in (Qt.Key_Return, Qt.Key_PageDown, Qt.Key_End, Qt.Key_Return, Qt.Key_Escape):
        QTest.keyClick(widget, key)
    assert changes == [9]
    assert not widget.isOpen()


def test_rewrite_history_and_reset():
    complete = []
    widget = micro.RewriteDiffWidget(onComplete=complete.append)
    widget.decide(True)
    widget.decide(False)
    assert complete == ['We can meet on Thursday to review the design.']
    widget.undo()
    assert widget.getRemaining() == 1
    widget.decide(True)
    assert complete[-1] == widget.getSuggestion()
    widget.setOriginal(widget.getSuggestion())
    assert not widget.getRemaining()
    widget.setSuggestion('')
    widget.decide(True)
    assert widget.getText() == ''


def test_paused_orb(monkeypatch):
    monkeypatch.setenv('PREFER_REDUCED_MOTION', '0')
    widget = micro.SignalOrbWidget()
    widget.show()
    QTest.qWait(40)
    timer = widget.findChild(QTimer)
    assert timer.isActive()
    widget.setPaused(True)
    assert not timer.isActive()
    widget.setPaused(False)
    widget.hide()
    assert not timer.isActive()


def test_sources_clamp_and_wrap():
    selected = []
    widget = micro.SourceStackWidget(defaultOpen=True, defaultIndex=50, onSourceChange=lambda i, row: selected.append(i))
    assert widget.getIndex() == 2
    QTest.keyClick(widget, Qt.Key_Right)
    assert selected == [0]
    widget.setSources([])
    assert not widget.isOpen()
    widget.grab()


def test_time_wheel_rounding_and_period():
    changes = []
    widget = micro.TimeWheelWidget(defaultValue='23:59', minuteStep=15, onChange=changes.append)
    assert widget.getValue() == '23:45'
    for key in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Right, Qt.Key_Up):
        QTest.keyClick(widget, key)
    assert changes == ['23:00', '11:00']
    widget.setTimeFormat('24h')
    widget.setValue('invalid')
    assert widget.getValue() == '00:00'


def test_trim_bounds_and_range_motion():
    commits = []
    widget = micro.TrimRangeWidget(defaultValue=[1, 4], step=0.25, minLength=1, duration=10,
                                   samples=[0, -1, 0.2], onCommit=commits.append)
    QTest.keyClick(widget, Qt.Key_End)
    QTest.keyClick(widget, Qt.Key_End, Qt.ShiftModifier)
    QTest.keyClick(widget, Qt.Key_Left)
    assert commits == [[3, 4], [9, 10], [8.75, 10]]
    widget.setAudioBuffer(dict(sampleRate=8000, samples=[0] * 8000))
    assert widget.getDuration() == 1
    assert widget.getValue() == [0, 1]
    widget.grab()
