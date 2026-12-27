# -*- coding: utf-8 -*-
"""Tests for client features that do not need a running client (Python 2.7).

    python scripts/test_client_features.py [path to an extracted/installed library.zip]

Functions are sliced out of the ChatGateway source, so nothing of the client is imported.
check_build.py runs this, so a failure fails the build. The title-bar test needs Windows.
"""
from __future__ import print_function
import ast
import os
import re
import sys
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, 't5de', 'sources', 'python', 'imvu', 'gateway', 'ChatGateway.py')
WANTED = ('_t5de_hidden', 'live_state', 'post_join', '_do_join', '_room_full', '_room_full_answer', '_is_open',
          '_wait_for_seat', '_may_retry_join', 'keep_error_bodies', '_t5de_http_error_info', 'request_dialog',
          'show_pending_dialogs', 'pop_pending_live_invite', '_pop_pending_live_invite', 'address_space',
          'memory_title', 'memory_warning_due', '_main_window_title', '_memory_loop')


class Log(object):
    def __init__(self):
        self.lines = []

    def info(self, message, *args):
        self.lines.append(message % args if args else message)
    warning = info

    def exception(self, message, *args):
        import traceback
        self.lines.append('EXCEPTION ' + (message % args if args else message) + traceback.format_exc())


def load():
    tree = ast.parse(open(SOURCE).read())
    body = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in WANTED:
            body.append(node)
        elif isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '').startswith(('ROOM_FULL_', 'MEMORY_')):
            body.append(node)
    found = set(node.name for node in body if isinstance(node, ast.FunctionDef))
    assert found == set(WANTED), 'missing: %r' % sorted(set(WANTED) - found)
    ns = {'_LIVE': {'rooms': {}}, 'logger': Log(), 're': re, 'mark_visited': lambda i: None,
          'fetch_room_occupants': lambda i: None, 'fetch_live_rooms': lambda: None,
          'play_invite_sound': lambda sp: ns['sounds'].append(1), 'sounds': []}
    exec(compile(ast.Module(body), SOURCE, 'exec'), ns)
    return ns


class Dialogs(object):
    def __init__(self, answer):
        self.answer, self.shown = answer, []

    def showModal(self, window, dialog):
        self.shown.append(dialog)
        return {'result': self.answer, 'is_checked': False, 'checkbox_text': ''}


class Services(object):
    """The notification center page: hears the event, calls back like gecko does."""
    applicationWindow = None

    def __init__(self, ns, answer):
        self.dialogManager = Dialogs(answer)
        self.eventBus = self
        self.ns = ns

    def fire(self, sender, name):
        assert name == 't5de.liveInvitePending'
        self.ns['pop_pending_live_invite']()


def wait(condition, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_room_full():
    import BaseHTTPServer
    import urllib2

    full = '{"status":"failure","error":"SCENE-EXPERIENCE-006","message":"Cannot join experience when its participant list is full"}'
    server_state = {'full': True, 'hits': 0}

    class Handler(BaseHTTPServer.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            server_state['hits'] += 1
            self.send_response(400 if server_state['full'] else 200)
            self.end_headers()
            self.wfile.write(full if server_state['full'] else '{"status":"success"}')

        def log_message(self, *args):
            pass

    server = BaseHTTPServer.HTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    thread.start()
    url = 'http://127.0.0.1:%d/' % server.server_port

    # the stock handler: it consumes the body of a 400
    class IMVUPOWRequirementHandler(urllib2.HTTPDefaultErrorHandler):
        def http_error_default(self, req, fp, code, msg, hdrs):
            if code == 400:
                fp.read()
            return urllib2.HTTPDefaultErrorHandler.http_error_default(self, req, fp, code, msg, hdrs)

    package, module, dialog = types.ModuleType('imvu'), types.ModuleType('imvu.network'), types.ModuleType('imvu.dialog')
    package.__path__ = []
    module.IMVUPOWRequirementHandler = IMVUPOWRequirementHandler
    package.network, package.dialog = module, dialog
    dialog.AlertDialog = lambda title, text, buttons: (title, text, buttons)
    saved = dict((name, sys.modules.get(name)) for name in ('imvu', 'imvu.network', 'imvu.dialog'))
    sys.modules.update({'imvu': package, 'imvu.network': module, 'imvu.dialog': dialog})

    class Network(object):
        def _generateRestRequest(self, target, auth, body):
            return urllib2.Request(target, body), {}

        def _downloadUrl(self, req, headers):
            opener = urllib2.OpenerDirector()
            for handler in (urllib2.HTTPHandler, IMVUPOWRequirementHandler, urllib2.HTTPErrorProcessor):
                opener.add_handler(handler())
            handle = opener.open(req)
            return handle.read(), handle.info(), handle.getcode()

    def room(answer):
        ns = load()
        ns['ROOM_FULL_POLL'], ns['ROOM_FULL_EVENT_GAP'] = 0.05, 0.0
        sp = Services(ns, answer)
        ns['_LIVE'].update({'auth': (1, 'k', 's'), 'network': Network(), 'serviceProvider': sp})
        ns['keep_error_bodies']()
        ns['keep_error_bodies']()   # a second login must not wrap twice
        state = ns['live_state']('7-1')
        state['experienceUrl'] = url
        return ns, sp, state

    try:
        # wait: asked once, joins by itself when a seat opens, with a sound
        ns, sp, state = room('WAIT')
        ns['post_join']('7-1')
        assert wait(lambda: server_state['hits'] >= 4), ns['logger'].lines
        assert not state['joined'] and len(sp.dialogManager.shown) == 1
        assert sp.dialogManager.shown[0][0] == u'Room full'
        server_state['full'] = False
        assert wait(lambda: state['joined']), ns['logger'].lines
        assert wait(lambda: ns['sounds'] == [1])
        hits = server_state['hits']
        time.sleep(0.3)
        assert server_state['hits'] == hits, 'still joining after success'
        assert not [line for line in ns['logger'].lines if line.startswith('EXCEPTION')], ns['logger'].lines

        # not now: no further attempts, even when the scene changes
        server_state.update(full=True, hits=0)
        ns, sp, state = room('NO')
        ns['post_join']('7-1')
        assert wait(lambda: state.get('waitForSeat') is False)
        for _ in range(5):
            ns['post_join']('7-1')
        time.sleep(0.3)
        assert server_state['hits'] == 1, server_state

        # leaving stops the wait and does not bring the room state back
        server_state.update(full=True, hits=0)
        ns, sp, state = room('WAIT')
        ns['post_join']('7-1')
        assert wait(lambda: server_state['hits'] >= 2)
        ns['_LIVE']['rooms'].clear()
        time.sleep(0.3)
        hits = server_state['hits']
        time.sleep(0.3)
        assert server_state['hits'] == hits and not ns['_LIVE']['rooms']

        # a free room still joins straight away, without a dialog
        server_state.update(full=False, hits=0)
        ns, sp, state = room('WAIT')
        ns['post_join']('7-1')
        assert wait(lambda: state['joined']) and not sp.dialogManager.shown and not ns['sounds']
    finally:
        server.shutdown()
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


def test_memory_text():
    ns = load()
    GB = 1 << 30
    title = ns['memory_title'](u'caf\xe9 - IMVU', int(1.94 * GB), 4 * GB, True)
    assert title == u'caf\xe9 - IMVU  |  Memory 1.9 / 4.0 GB', title
    assert ns['memory_title'](title, 2 * GB, 4 * GB, True) == u'caf\xe9 - IMVU  |  Memory 2.0 / 4.0 GB'
    assert ns['memory_title'](title, 2 * GB, 4 * GB, False) == u'caf\xe9 - IMVU'
    assert ns['memory_title'](u'x - IMVU', 0, 0, True) == u'x - IMVU'
    due, warned, seen = ns['memory_warning_due'], False, []
    for used in (1.0, 3.3, 3.5, 3.6, 3.3, 3.5, 2.9, 3.5):
        now, warned = due(used, 4.0, warned)
        seen.append(now)
    assert seen == [False, False, True, False, False, False, False, True], seen


def test_title_bar():
    """A real window: the readout follows title changes and disappears when switched off."""
    import ctypes
    ns = load()
    used, total = ns['address_space']()
    assert 0 < used < total, (used, total)
    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = ctypes.c_void_p
    show = [True]
    prefs = type('Prefs', (), {'getPref': lambda self, name: show[0]})()
    ns['_LIVE']['serviceProvider'] = type('SP', (), {'prefService': prefs, 'eventBus': None})()
    ns['address_space'] = lambda: (2 << 30, 4 << 30)
    ns['MEMORY_INTERVAL'] = 0.1
    hwnd = user32.CreateWindowExW(0, u'STATIC', u'caf\xe9 - IMVU', 0x10CF0000, 0, 0, 300, 100, None, None, None, None)
    assert hwnd, 'no window'
    handle = ctypes.c_void_p(hwnd)
    message = ctypes.create_string_buffer(64)

    def shows(expected):
        buf = ctypes.create_unicode_buffer(512)
        end = time.time() + 10
        while time.time() < end:
            while user32.PeekMessageW(message, None, 0, 0, 1):
                user32.DispatchMessageW(message)
            user32.InternalGetWindowText(handle, buf, 512)
            if buf.value == expected:
                return True
            time.sleep(0.02)
        print('title is %r; log: %r' % (buf.value, ns['logger'].lines[-3:]))
        return False

    worker = threading.Thread(target=ns['_memory_loop'])
    worker.daemon = True
    worker.start()
    try:
        assert shows(u'caf\xe9 - IMVU  |  Memory 2.0 / 4.0 GB')
        user32.SetWindowTextW(handle, u'other - IMVU')
        assert shows(u'other - IMVU  |  Memory 2.0 / 4.0 GB')
        show[0] = False
        assert shows(u'other - IMVU')
    finally:
        def fail():
            raise RuntimeError('stop')
        ns['address_space'] = fail   # five failures end the loop
        worker.join(5)
        user32.DestroyWindow(handle)
    assert not worker.is_alive()


def test_no_message_text_in_logs():
    """T5DE's own log calls must not print chat, whisper or IM text."""
    bad = re.compile(r'(CHAT from|CHATRAW|WHISPER from|whisper ->|shown as whisper|mirrored chat|IM signal).*%r[\'"]?, .*(body|text|payload)\b')
    for folder, _, names in os.walk(os.path.join(ROOT, 't5de', 'sources', 'python')):
        for name in names:
            if name.endswith('.py'):
                for number, line in enumerate(open(os.path.join(folder, name)), 1):
                    if 'logger.' in line and bad.search(line) and '_t5de_hidden' not in line:
                        raise AssertionError('%s:%d logs message text' % (name, number))


def main():
    tests = [test_memory_text, test_room_full, test_no_message_text_in_logs]
    if sys.platform == 'win32':
        tests.append(test_title_bar)
    for test in tests:
        test()
        print('ok   %s' % test.__name__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
