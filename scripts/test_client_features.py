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
          'memory_title', 'memory_warning_due', '_main_window_title', '_memory_loop',
          'memory_regions', 'memory_breakdown', 'object_breakdown', 'log_memory',
          'fix_texture_fallback', 'room_pictures', 'background_wanted', 'set_background', '_drawn_frame_ms',
          '_animation_parameters', '_animation_hook_code', '_animation_patch_sites', '_focus_loop')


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
        elif isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '').startswith(('ROOM_FULL_', 'ROOM_PICTURE_', 'MEMORY_', 'BACKGROUND_', 'ANIM_')):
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


def test_memory_log():
    ns = load()
    mb = 1 << 20
    line = ns['memory_breakdown']([
        (700 * mb, 0x10000, 0, 0), (300 * mb, 0x10000, 0, 0),           # free
        (50 * mb, 0x2000, 0x20000, 4), (200 * mb, 0x1000, 0x1000000, 0x80),
        (30 * mb, 0x1000, 0x40000, 4), (16 * mb, 0x1000, 0x20000, 0x404),
        (1 * mb, 0x1000, 0x20000, 4), (1 * mb, 0x1000, 0x20000, 4)])
    assert line.startswith('private 2, graphics 16, reserved 50, mapped 30, files 200, free 1000, largest free 700;'), line
    assert '32768: 16, 2048: 2' in line, line
    assert 'dict ' in ns['object_breakdown']()
    if sys.platform == 'win32':
        ns['log_memory'](20)
        lines = ns['logger'].lines
        assert len(lines) == 2 and lines[0].startswith('t5de: memory (MB): private '), lines
        print('     ' + lines[0])
        used = sum(size for size, state, _, _ in ns['memory_regions']() if state != 0x10000)
        assert abs(used - ns['address_space']()[0]) < 64 * mb, (used, ns['address_space']())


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


def test_room_pictures():
    pictures = load()['room_pictures']
    host = 'userimages-akm.imvu.com/a.jpg'
    assert pictures({'image_url': '//' + host}) == ['http://' + host]
    assert pictures({'image_url': 'https://' + host, 'rendered_image': '//' + host}) == ['http://' + host]
    assert pictures({'image_url': None, 'rendered_image': {'url': u'https://x.imvu.com/r.png'},
                     'themed_image_url': 'http://y/t.png'}) == [u'https://x.imvu.com/r.png', 'http://y/t.png']
    for empty in (None, {}, {'image_url': ''}, {'image_url': 'true', 'rendered_image': 1, 'themed_image_url': False}):
        assert pictures(empty) == [], empty


def test_texture_fallback():
    """Texture lookup across products: stock choice kept, failed candidates skipped."""
    class NotFound(Exception):
        pass

    class Return(object):
        def __init__(self, value):
            self.value = value

    def task(function):
        def run(*args, **kw):
            steps = function(*args, **kw)
            step = next(steps)
            while not isinstance(step, Return):
                try:
                    result = step()
                except NotFound as error:
                    step = steps.throw(error)
                else:
                    step = steps.send(result)
            return step.value
        return run

    class Product(object):
        """asset: None = not in this product, False = listed but cannot be loaded."""
        def __init__(self, pid, asset, overridable=True, kind='Clothing'):
            self.pid, self.asset, self.overridable, self.kind = pid, asset, overridable, kind

        def getProductId(self):
            return self.pid

        def getProductType(self):
            return self.kind

        def getMaterialSpecsForMeshId(self, mesh):
            return {0: {'Overridable': self.overridable}}

        def getMergedAsset(self, path, tag=None, ignoreInternal=True):
            if self.asset is None:
                raise NotFound(path)

            def load():
                if self.asset is False:
                    raise NotFound(path)
                return (self.asset, 'key%d' % self.pid)
            return load

    package, scene = types.ModuleType('imvu'), types.ModuleType('imvu.scene')
    builder = types.ModuleType('imvu.scene.modeldefinitionbuilder')
    package.__path__ = scene.__path__ = []
    package.scene, scene.modeldefinitionbuilder = scene, builder
    builder.ProductAssetNotFoundError, builder.Return, builder.task = NotFound, Return, task
    builder.getOverridable = lambda material: material.get('Overridable', False)
    names = {'imvu': package, 'imvu.scene': scene, 'imvu.scene.modeldefinitionbuilder': builder}
    saved = dict((name, sys.modules.get(name)) for name in names)
    sys.modules.update(names)
    try:
        ns = load()
        ns['fix_texture_fallback']()
        lookup = builder.getFileContentsEx
        ns['fix_texture_fallback']()
        assert builder.getFileContentsEx is lookup, 'patched twice'
        find = lambda *products: lookup(list(products), 'skin.tga', matIndex=0, meshIndex=0)
        body = Product(80, 'body', kind='Avatar')
        assert find(Product(1, None), body) == ('key80', 'body')
        # the last overridable product wins over the body, as before
        assert find(body, Product(1, 'one'), Product(2, 'two')) == ('key2', 'two')
        # a fixed material is used at once
        assert find(Product(1, 'one', overridable=False), Product(2, 'two')) == ('key1', 'one')
        # the bug: the first choice cannot be loaded, the next one can
        assert find(body, Product(1, 'one'), Product(2, False)) == ('key1', 'one')
        assert find(body, Product(1, False), Product(2, False)) == ('key80', 'body')
        assert lookup([Product(1, None), Product(2, 'two')], 'p.tga') == ('key2', 'two')
        for hopeless in ([Product(1, None)], [Product(1, False), Product(2, False)]):
            try:
                find(*hopeless)
            except NotFound:
                pass
            else:
                raise AssertionError('no error for a missing texture')
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


def test_names_of_new_arrivals():
    """Nobody shows up as "User 123" when their name is known or about to be."""
    path = os.path.join(ROOT, 't5de', 'sources', 'python', 'im', 'StateBroadcaster.py')
    wanted = ('_t5de_hidden', '_t5de_known_name', '_t5de_sender_name', '_t5de_deliver', '_t5de_has_avatar')
    body = [node for node in ast.parse(open(path).read()).body
            if (isinstance(node, ast.FunctionDef) and node.name in wanted)
            or (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') in ('NAME_WAIT', 'NAME_POLL', '_T5DE_HELD'))]
    assert len(body) == len(wanted) + 3
    audience, docs, shown, tasks = [], {}, [], []

    class Window(object):
        avatars = ()

        def pyAvForUserId(self, uid):
            return uid if uid in self.avatars else None

        def attachTask(self, steps):
            tasks.append(steps)

    class Dispatcher(object):
        def notifyNewMessage(self, message):
            shown.append(('avatar', message))

    gateway = types.ModuleType('imvu.gateway.ChatGateway')
    gateway.audience_participants = lambda instance: audience
    gateway.fetch_user_doc = lambda uid: docs.get(uid) or {'name': ''}
    names = {'imvu': types.ModuleType('imvu'), 'imvu.gateway': types.ModuleType('imvu.gateway'),
             'imvu.gateway.ChatGateway': gateway}
    names['imvu'].__path__ = names['imvu.gateway'].__path__ = []
    names['imvu'].gateway, names['imvu.gateway'].ChatGateway = names['imvu.gateway'], gateway
    saved = dict((name, sys.modules.get(name)) for name in names)
    sys.modules.update(names)
    ns = {'logger': Log(), 'task': lambda f: f, 'Sleep': lambda seconds: seconds, '_t5de_instance_of': lambda w: '7-1'}
    exec(compile(ast.Module(body), path, 'exec'), ns)
    ns['_t5de_show_message_without_avatar'] = lambda w, sender, text, to=0: shown.append((ns['_t5de_sender_name'](w, sender), text))
    window = Window()
    say = lambda uid, text: ns['_t5de_deliver'](window, uid, text, 0, Dispatcher(), text)
    try:
        # the reported case: in the audience list, avatar not loaded
        audience.append({'userId': 5, 'name': u'\U0001f573', 'avatarname': 'GGM275'})
        say(5, 'Goodmorning!')
        assert shown == [('GGM275', 'Goodmorning!')] and not tasks, shown
        # unknown: held, then shown in order once the name arrives
        del shown[:]
        say(6, 'one')
        say(6, 'two')
        assert not shown and len(tasks) == 1
        steps = tasks.pop()
        next(steps)
        docs[6] = {'name': 'Display', 'raw': {'username': 'Six'}}
        assert list(steps) == [] and shown == [('Six', 'one'), ('Six', 'two')], shown
        # the avatar loads first
        del shown[:]
        say(7, 'hi')
        steps = tasks.pop()
        next(steps)
        window.avatars = (7,)
        list(steps)
        say(7, 'again')
        assert shown == [('avatar', 'hi'), ('avatar', 'again')], shown
        # never named: still shown, after a bounded wait
        del shown[:]
        say(8, 'hello')
        assert sum(tasks.pop()) <= 4.2 and shown == [('User 8', 'hello')], shown
        # window closed while waiting: nothing is left behind
        say(9, 'bye')
        steps = tasks.pop()
        next(steps)
        steps.close()
        assert not ns['_T5DE_HELD']
        assert not [line for line in ns['logger'].lines if line.startswith('EXCEPTION')], ns['logger'].lines
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


def test_outfit_reaches_new_arrivals():
    path = os.path.join(ROOT, 't5de', 'sources', 'python', 'im', 'StateBroadcaster.py')
    body = [node for node in ast.parse(open(path).read()).body
            if getattr(node, 'name', '') == '_t5de_lines_to_send'
            or (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '').startswith('T5DE_REPEAT_'))]
    assert len(body) == 3
    ns = {}
    exec(compile(ast.Module(body), path, 'exec'), ns)
    memory, state = {}, ['*use 1 2', '*msg SeatAssignment 0 5 1 0']

    def send(reason, now, lines=state):
        to_send, _, again = ns['_t5de_lines_to_send'](memory, lines, reason, now)
        return (to_send, again)

    joined, periodic, repeat = 'Other avatar joined chat', 'periodic state send', ns['T5DE_REPEAT_REASON']
    assert send(periodic, 100) == (state, False)
    assert send(periodic, 130) == ([], False)
    assert send(joined, 140) == (state, True)       # may be too early for the new arrival
    assert send(joined, 141) == ([], False)         # a second one: covered by the repeat
    assert send(repeat, 145) == (state, False)
    assert send(periodic, 160) == (state, False)    # one full periodic send after a join
    assert send(periodic, 190) == ([], False)
    moved = ['*use 1 2', '*msg SeatAssignment 0 5 2 0']
    assert send(periodic, 220, moved) == (moved[1:], False)
    # rate-limited with a change in between: the change still goes out
    assert send(joined, 300, moved) == (moved, True)
    assert send(joined, 301, state) == ([], False)
    assert send(repeat, 305, state) == (state, False)


def test_live_rooms_for_everyone():
    """Entering a room must look for its live channel on every PC.

    Discovery used to run only when a file on the developer's disk existed, so live rooms
    connected for nobody else.
    """
    tree = ast.parse(open(SOURCE).read())
    method = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == 'getOrMakeChat'][0]
    method.decorator_list = []
    asked, sent = [], []

    class Chat(object):
        def getOrMakeChat(self, args):
            sent.append(args)
            return 'result'

    ns = {'__version__': '1.2', 'logger': Log(), 'basestring': basestring,
          '_t5de_resolve_chat_id': lambda gateway, instance: asked.append(instance)}
    holder = ast.parse('class ChatGateway(object):\n    pass')
    holder.body[0].body = [method]
    exec(compile(holder, SOURCE, 'exec'), ns)
    gateway = ns['ChatGateway']()
    gateway._ChatGateway__chatProxy = type('Proxy', (), {'chat': Chat()})()
    assert gateway.getOrMakeChat(5, 'publicroom-7-1', 0, publicRoom=True, private=False) == 'result'
    assert asked == ['7-1'], asked
    assert sent[0]['version'] == '1.2' and sent[0]['activity'] == 'publicroom-7-1', sent
    gateway.getOrMakeChat(5, 'publicroom-7-1', 99)
    gateway.getOrMakeChat(5, 'ChatNow')
    assert asked == ['7-1'], 'only public rooms without a chat need the lookup'


def test_nothing_personal():
    """Shipped sources must not depend on the developer's PC or account."""
    personal = re.compile(r"[A-Za-z]:(\\\\|/)+Users|room_list-\d{5,}|user-\d{6,}/")
    for part in ('python', 'interface', 'runtime'):
        for folder, _, names in os.walk(os.path.join(ROOT, 't5de', 'sources', part)):
            for name in names:
                if name.endswith(('.py', '.js', '.html')):
                    for number, line in enumerate(open(os.path.join(folder, name)), 1):
                        assert not personal.search(line), '%s:%d %s' % (name, number, line.strip()[:120])


def test_background_rate():
    ns = load()
    look = ns['background_wanted']
    state, seen = None, []
    for now, focused in ((0, True), (1, False), (1.5, False), (2.1, False), (2.2, True), (2.3, False), (2.4, True), (3, False), (4, False)):
        wanted, state = look(focused, state, now, True)
        seen.append(wanted)
    assert seen == [False, False, False, True, False, False, False, False, True], seen
    assert look(False, 0, 99, False) == (False, None), 'switched off in the settings'
    ms = ns['_drawn_frame_ms']
    assert ms(4) == 4
    assert ns['set_background'](True) is False      # hooks not installed: remembered, nothing written
    assert (ms(4), ms(33), ms(100)) == (66, 66, 100)
    import ctypes
    import struct
    block = ctypes.create_string_buffer(64)
    ns['_LIVE'].update(animationTimingBlock=ctypes.addressof(block), animationFps=(120, 8), animationTimingBytes=['x'])
    assert ns['set_background'](False) and struct.unpack('<I', block.raw[40:44]) == (8,)
    assert ns['set_background'](True) and struct.unpack('<I', block.raw[40:44]) == (66,)
    assert not ns['set_background'](True)
    # the main loop must not run ahead when the frame time goes up while it waits
    base, scene = 0x30000000, 0x10000000
    code = dict(ns['_animation_hook_code'](base, scene))[1024]
    assert code.startswith('\x8b\xf0\x2b\xc7\x79\x04\x8b\xfe\x33\xc0\x89\x44\x24\x14\xe9'), repr(code)
    assert (base + 1024 + len(code) + struct.unpack('<i', code[-4:])[0]) == scene + 0x98B5F
    # loops stop at their last authored frame, or held poses shake
    hold = dict(ns['_animation_hook_code'](base, scene))[1152]
    assert hold.startswith('\x3b\xf7\x76') and hold[-11:-5] == '\x8b\x53\x30\x8b\x4b\x2c', repr(hold)
    assert (base + 1152 + len(hold) + struct.unpack('<i', hold[-4:])[0]) == scene + 0x11BC7
    out = len(hold) - 11
    position = 0
    for size in (2, 3, 4, 6):          # every test jumps to the same exit
        assert position + size + 2 + ord(hold[position + size + 1]) == out
        position += size + 2
    # ramps follow the authored frames, or short effects that restart for ever shake
    ramp = dict(ns['_animation_hook_code'](base, scene))[1408]
    assert ramp[0x0b:0x12] == '\x75\x0a\x8b\x75\x08\xd9\xee', repr(ramp)
    for exit, target in ((0x12, 0x11CFB), (0xC6, 0x11DA6)):
        assert ramp[exit] == '\xe9'
        assert base + 1408 + exit + 5 + struct.unpack('<i', ramp[exit + 1:exit + 5])[0] == scene + target
    for call, target in ((0x2C, 0xCB), (0x41, 0xCB), (0x6F, 0xCB), (0x98, 0xE7), (0xA2, 0xE7)):
        assert ramp[call] == '\xe8' and call + 5 + struct.unpack('<i', ramp[call + 1:call + 5])[0] == target
    # the hooks share one block: none may reach into the next
    hooks = sorted(ns['_animation_hook_code'](base, scene))
    for (start, code), (following, _) in zip(hooks, hooks[1:] + [(4096, '')]):
        assert start + len(code) <= following, (start, len(code), following)
    for fps in (30, 60, 120, 240):
        site = [x for x in ns['_animation_patch_sites'](base, scene, fps) if x[0] == 0x98B57]
        assert len(site) == 1 and len(site[0][1]) == len(site[0][2]) == 8, site
        assert scene + 0x98B57 + 5 + struct.unpack('<i', site[0][2][1:5])[0] == base + 1024
    if sys.platform == 'win32':
        # a build machine's client is never in front: the loop must notice without errors
        ns['set_background'](False)
        ns['BACKGROUND_DELAY'] = 0.2
        ns['BACKGROUND_POLL'] = 0.05
        real = ctypes.windll.kernel32.GetCurrentProcessId
        worker = threading.Thread(target=ns['_focus_loop'])
        worker.daemon = True
        worker.start()
        time.sleep(1.0)
        assert not [line for line in ns['logger'].lines if line.startswith('EXCEPTION')], ns['logger'].lines
        print('     focus loop: background=%r pid=%r' % (ns['_LIVE'].get('inBackground'), real()))

        def fail(*args):
            raise RuntimeError('stop')
        ns['background_wanted'] = fail      # five failures end the loop
        worker.join(5)
        assert not worker.is_alive()        # a thread left behind can break the exit code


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
    tests = [test_memory_text, test_memory_log, test_room_full, test_no_message_text_in_logs,
             test_room_pictures, test_texture_fallback,
             test_live_rooms_for_everyone, test_nothing_personal,
             test_names_of_new_arrivals, test_outfit_reaches_new_arrivals,
             test_background_rate]
    if sys.platform == 'win32':
        tests.append(test_title_bar)
    for test in tests:
        test()
        print('ok   %s' % test.__name__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
