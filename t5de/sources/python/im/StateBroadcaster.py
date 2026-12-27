# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\im\StateBroadcaster.py
# Compiled at: 2026-12-07 21:13:05
from imvu.task import task, TaskOwner, Sleep, RunUntilComplete
import logging, time as _time
logger = logging.getLogger('imvu.' + __name__)

def _t5de_hidden(text):
    """What a log line may say about a private message: its length, never its text."""
    try:
        return '<%d chars hidden>' % len(text)
    except Exception:
        return '<hidden>'


def _t5de_instance_of(sessionWindow):
    """The room instance this session window belongs to (two windows -> two rooms)."""
    try:
        session = sessionWindow.getSession()
        if session is not None and hasattr(session, 'getRoomInstanceId'):
            return session.getRoomInstanceId()
    except Exception:
        logger.exception('t5de: could not read room instance id')

    return


def _t5de_cache_scene(sessionWindow, state):
    """Turn a scene_state_mount payload into the roster shape the session expects."""
    try:
        import json as _json
        from imvu.gateway.ChatGateway import set_scene_participants
        if not hasattr(state, 'items'):
            return
        instanceId = _t5de_instance_of(sessionWindow)
        roster = []
        looks = {}
        seats = {}
        for key, value in state.items():
            if not str(key).startswith('participant.'):
                continue
            try:
                pv = _json.loads(value) if isinstance(value, basestring) else value
            except Exception:
                continue
            else:
                if not hasattr(pv, 'get'):
                    continue
                try:
                    uid = int(pv.get('userId'))
                except Exception:
                    continue
                else:
                    try:
                        seat = int(pv.get('seat_number') or 0)
                    except Exception:
                        seat = 0
                    else:
                        roster.append({'seat': seat, 'userId': uid})
                        try:
                            furni = int(pv.get('seat_furni_id') or 0)
                        except Exception:
                            furni = 0
                        else:
                            seats[uid] = (
                             seat, furni)
                            raw = pv.get('look_products')
                            pids = None
                            try:
                                if isinstance(raw, list):
                                    pids = raw
                                elif isinstance(raw, basestring) and raw.strip():
                                    try:
                                        parsed = _json.loads(raw)
                                    except Exception:
                                        parsed = None

                                    if isinstance(parsed, list):
                                        pids = parsed
                                    elif isinstance(parsed, basestring):
                                        pids = [ int(x) for x in parsed.split() if x.strip().isdigit() ]
                                    elif isinstance(parsed, dict):
                                        pids = parsed.get('pids')
                                    if pids is None:
                                        candidate = [ int(x) for x in raw.split() if x.strip().isdigit() ]
                                        pids = candidate or None
                                elif isinstance(raw, dict):
                                    pids = raw.get('pids')
                            except Exception:
                                pids = None
                            else:
                                if isinstance(pids, list) and pids:
                                    looks[uid] = pids
                                else:
                                    logger.info('t5de: %r has no usable look_products (raw=%r)', uid, str(raw)[:140])

        if roster:
            set_scene_participants(instanceId, roster, looks, seats)
            logger.info('t5de: ROSTER%r', roster)
            logger.info('t5de: LOOKS %r', dict((uid, len(pids)) for uid, pids in looks.items()))
            logger.info('t5de: SEATS%r', seats)
    except Exception:
        logger.exception('t5de: scene cache failed')


def _t5de_cache_audience(sessionWindow, state):
    """Record who is in the audience state mount - the viewers watching a live room.

    The scene mount only carries the presenters (they are the avatars this client renders);
    the audience experience has its own `audience_state_mount` with one `participant.<cid>`
    entry per person in the audience. Viewers are the audience minus the on-stage roster.
    """
    try:
        import json as _json
        from imvu.gateway.ChatGateway import set_audience_participants
        if not hasattr(state, 'items'):
            return
        instanceId = _t5de_instance_of(sessionWindow)
        audience = []
        seen = set()
        for key, value in state.items():
            if not str(key).startswith('participant.'):
                continue
            try:
                pv = _json.loads(value) if isinstance(value, basestring) else value
            except Exception:
                continue
            if not hasattr(pv, 'get'):
                continue
            uid = pv.get('userId')
            if uid is None:
                try:
                    uid = key.split('.', 1)[1]
                except Exception:
                    uid = None
            try:
                uid = int(uid)
            except Exception:
                continue
            if uid in seen:
                continue
            seen.add(uid)
            name = pv.get('display_name') or pv.get('avatarname') or pv.get('username') or ''
            # `avatarname` is the name the classic chat shows ("GGM275 joined the chat");
            # `display_name` is free text and may be a lone emoji
            audience.append({'userId': uid, 'name': name, 'avatarname': pv.get('avatarname') or ''})
        set_audience_participants(instanceId, audience)
        logger.info('t5de: AUDIENCE %d participant(s) for %r', len(audience), instanceId)
    except Exception:
        logger.exception('t5de: audience cache failed')

    return


_T5DE_RECENT_CHAT = {}

def _t5de_mirroring():
    """True when public chat is mirrored onto the audience mount (off by default)."""
    try:
        from imvu.gateway.ChatGateway import mirroring_chat_to_audience
        return bool(mirroring_chat_to_audience())
    except Exception:
        return False


def _t5de_is_duplicate(instanceId, sender, text, windowSeconds=3.0):
    """True when this (room, sender, text) was already dispatched a moment ago.

    Used only because our public chat is published on two mounts (scene + audience); the
    audience copy would otherwise show up as a second identical line.
    """
    key = (
     str(instanceId), str(sender), str(text))
    now = _time.time()
    previous = _T5DE_RECENT_CHAT.get(key)
    _T5DE_RECENT_CHAT[key] = now
    if len(_T5DE_RECENT_CHAT) > 256:
        for stale in [ k for k, t in _T5DE_RECENT_CHAT.items() if now - t > windowSeconds ]:
            _T5DE_RECENT_CHAT.pop(stale, None)

    return previous is not None and now - previous < windowSeconds


def _t5de_has_avatar(sessionWindow, userId):
    """True when the session window already has an avatar controller for this user.

    `pyAvFromMessage()` asserts that it does, and that assertion kills the client, so a chat
    message must never go through the normal dispatcher for a sender the window has no avatar
    for: an audience member, or a presenter whose avatar is still loading.
    """
    if sessionWindow is None:
        return True
    try:
        return sessionWindow.pyAvForUserId(userId) is not None
    except Exception:
        return False


def _t5de_known_name(sessionWindow, sender):
    """Name of a sender with no avatar controller yet, or '' while it is unknown.

    The room's audience list usually has it seconds before the first message; the user
    document is only fetched (in the background) when it does not.
    """
    try:
        from imvu.gateway.ChatGateway import audience_participants, fetch_user_doc
        for person in audience_participants(_t5de_instance_of(sessionWindow)):
            if str(person.get('userId')) == str(sender):
                name = person.get('avatarname') or person.get('name')
                if name:
                    return name
        info = fetch_user_doc(sender) or {}
        return (info.get('raw') or {}).get('username') or info.get('name') or ''
    except Exception:
        logger.exception('t5de: could not look up the name of %r', sender)
        return ''


def _t5de_sender_name(sessionWindow, sender):
    return _t5de_known_name(sessionWindow, sender) or 'User %s' % sender


NAME_WAIT = 4.0          # longest a message waits for its sender's name, in seconds
NAME_POLL = 0.1
_T5DE_HELD = {}          # (window id, sender) -> messages waiting for that name, in order


def _t5de_deliver(sessionWindow, sender, text, toCid, dispatcher, message):
    """Show a chat line; when the sender has neither avatar nor name yet, wait for one.

    Later lines of the same person queue behind the waiting one, so their order is kept.
    """
    def show():
        if getattr(sessionWindow, 'isDisposed', lambda: False)():
            return
        if _t5de_has_avatar(sessionWindow, sender):
            dispatcher.notifyNewMessage(message)
        else:
            _t5de_show_message_without_avatar(sessionWindow, sender, text, toCid)

    def ready():
        return _t5de_has_avatar(sessionWindow, sender) or bool(_t5de_known_name(sessionWindow, sender))

    key = (id(sessionWindow), sender)
    if key in _T5DE_HELD:
        _T5DE_HELD[key].append(show)
        return
    if sessionWindow is None or ready():
        show()
        return

    @task
    def showWhenNamed():
        try:
            waited = 0.0
            while waited < NAME_WAIT and not ready():
                yield Sleep(NAME_POLL)
                waited += NAME_POLL
        finally:
            for held in _T5DE_HELD.pop(key, []):
                try:
                    held()
                except Exception:
                    logger.exception('t5de: could not show a held message from %r', sender)

    _T5DE_HELD[key] = [show]
    logger.info('t5de: holding a message until the name of %r is known', sender)
    try:
        sessionWindow.attachTask(showWhenNamed())
    except Exception:
        logger.exception('t5de: could not wait for the name of %r', sender)
        _T5DE_HELD.pop(key, None)
        show()


def _t5de_show_message_without_avatar(sessionWindow, sender, text, toCid=0):
    """Deliver a message straight to the chat tool via SessionWindow.ReceivedMessage.

    That event is what ChatTool listens to; building the info dict here bypasses the
    avatar-dependent path (pyAvFromMessage) that would otherwise crash the client.
    """
    try:
        if sessionWindow is None:
            return False
        who = _t5de_sender_name(sessionWindow, sender)
        info = {'who': who, 'nameTagColor': [125, 210, 213], 'message': text,
                'userId': sender, 'to': toCid or 0, 'hasVIP': False,
                'index': 0, 'outgoingMessageId': None}
        if toCid:
            try:
                from imvu.gateway.ChatGateway import fetch_user_doc, my_cid
                own = fetch_user_doc(my_cid())
                if own and own.get('name'):
                    info['toName'] = own['name']
            except Exception:
                pass
        provider = getattr(sessionWindow, '_SessionWindow__serviceProvider', None)
        bus = getattr(provider, 'eventBus', None)
        if bus is None:
            bus = getattr(sessionWindow, 'eventBus', None)
        if bus is None or not hasattr(bus, 'fire'):
            logger.info('t5de: no event bus for %r - message from %r dropped',
                        sessionWindow, sender)
            return False
        try:
            history = sessionWindow.chatHistory()
            history.add(who, text)
            try:
                info['index'] = history.index()
            except Exception:
                pass
        except Exception:
            pass
        bus.fire(sessionWindow, 'SessionWindow.ReceivedMessage', info)
        return True
    except Exception:
        logger.exception('t5de: could not show a message from avatar-less %r', sender)
        return False


def _t5de_handle_chat(message, sessionWindow=None, instanceId=None):
    """Feed a live-room chat line into the local session as an ImMessage."""
    try:
        import time as _time, json as _json, im.common
        from imvu.gateway.ChatGateway import get_live_queue, get_live_dispatcher
        if sessionWindow is not None:
            try:
                if sessionWindow.isDisposed():
                    return
            except Exception:
                pass

        if instanceId is None and sessionWindow is not None:
            instanceId = _t5de_instance_of(sessionWindow)
        _queue, messageMount = get_live_queue(instanceId)
        mount = getattr(message, 'mount', None)
        audienceQueue, audienceMount = (None, None)
        try:
            from imvu.gateway.ChatGateway import get_audience_channel
            audienceQueue, audienceMount = get_audience_channel(instanceId)
        except Exception:
            pass
        else:
            accepted = [ m for m in (messageMount, audienceMount) if m ]
            if mount and mount not in accepted:
                logger.info('t5de: message on unexpected mount %r for %r ignored', mount, instanceId)
                return
            payload = getattr(message, 'message', None)
            if payload is None:
                payload = getattr(message, 'payload', None)
            if not payload:
                return
            logger.info('t5de: CHATRAW user=%r %s', getattr(message, 'user_id', None), _t5de_hidden(payload))
            try:
                data = _json.loads(payload)
            except Exception:
                logger.info('t5de: chat payload not JSON: %s', _t5de_hidden(payload))
                return
            else:
                if not hasattr(data, 'get'):
                    return
                text = data.get('message')
                if text is None:
                    text = data.get('text')
                sender = data.get('userId')
                if sender is None:
                    sender = getattr(message, 'user_id', None)
                if text is None:
                    return
                try:
                    from imvu.gateway.ChatGateway import parse_whisper, my_cid, note_whisper
                    whisper = parse_whisper(text)
                except Exception:
                    whisper = None
                else:
                    if whisper is not None:
                        toCid, body = whisper
                        try:
                            senderInt = int(sender)
                        except Exception:
                            senderInt = 0
                        else:
                            if not senderInt:
                                logger.info('t5de: whisper without a sender, dropping')
                                return
                            if toCid != my_cid():
                                logger.info('t5de: whisper for %r from %r ignored', toCid, senderInt)
                                return
                            note_whisper(instanceId, senderInt)
                            dispatcher = get_live_dispatcher(instanceId)
                            if dispatcher is None:
                                logger.info('t5de: no dispatcher for %r, whisper dropped', instanceId)
                                return

                        msg = im.common.ImMessage(message=body, timestamp=_time.time(), fromId=senderInt, toId=toCid, isMacroExpansionMsg=False)
                        _t5de_deliver(sessionWindow, senderInt, body, toCid, dispatcher, msg)
                        logger.info('t5de: WHISPER from %r (room %r): %s', senderInt, instanceId, _t5de_hidden(body))
                        return
                    if isinstance(text, basestring) and text.lstrip().startswith('*'):
                        logger.info('t5de: dropping protocol command from %r: %r', sender, text[:120])
                        return
                    target = data.get('to')
                    try:
                        targetInt = int(target) if target else 0
                    except (TypeError, ValueError):
                        targetInt = 0

                    if targetInt:
                        try:
                            from imvu.gateway.ChatGateway import my_cid, note_whisper
                            me = my_cid()
                        except Exception:
                            me = 0
                        else:
                            try:
                                senderInt = int(sender)
                            except Exception:
                                senderInt = 0
                            else:
                                if targetInt != me:
                                    logger.info('t5de: whisper for %r from %r hidden', targetInt, senderInt)
                                    return

                            note_whisper(instanceId, senderInt)
                            dispatcher = get_live_dispatcher(instanceId)
                            if dispatcher is None:
                                return

                        msg = im.common.ImMessage(message=text, timestamp=_time.time(), fromId=senderInt, toId=me, isMacroExpansionMsg=False)
                        _t5de_deliver(sessionWindow, senderInt, text, me, dispatcher, msg)
                        logger.info('t5de: WHISPER from %r (room %r): %s', senderInt, instanceId, _t5de_hidden(text))
                        return

                try:
                    sender = int(sender)
                except Exception:
                    logger.info('t5de: chat without a usable sender, dropping: %s', _t5de_hidden(text))
                    return

            dispatcher = get_live_dispatcher(instanceId)
            if dispatcher is None:
                logger.info('t5de: no dispatcher registered yet for %r, dropping chat from %r', instanceId, sender)
                return

        msg = im.common.ImMessage(message=text, timestamp=_time.time(), fromId=sender, toId=0, isMacroExpansionMsg=False)
        if _t5de_mirroring():
            if _t5de_is_duplicate(instanceId, str(sender), text):
                logger.info('t5de: duplicate chat from %r dropped (mirrored line)', str(sender))
                return
        _t5de_deliver(sessionWindow, sender, text, 0, dispatcher, msg)
        logger.info('t5de: CHAT from %r (room %r): %s', sender, instanceId, _t5de_hidden(text))
    except Exception:
        logger.exception('t5de: chat dispatch failed')

    return


T5DE_REPEAT_REASON = 'repeat for new arrivals'
T5DE_REPEAT_AFTER = 5.0


def _t5de_lines_to_send(memory, lines, reason, now):
    """(lines to send, note for the log, repeat in a few seconds).

    Periodic sends carry only what changed. Somebody who has just joined may not be
    listening yet when the full state is sent, and would then keep us in the default body
    for good: send it once more a few seconds later, and in full with the next periodic send.
    """
    previous = memory.get('lines')
    memory['lines'] = set(lines)
    if 'periodic' in reason.lower():
        if previous is None or memory.pop('full', False):
            return (lines, 'full state sent', False)
        changed = [ line for line in lines if line not in previous ]
        return (changed, 'changed state sent' if changed else 'nothing changed', False)
    if reason == T5DE_REPEAT_REASON:
        memory['repeating'] = False
        memory['time'] = now
        return (lines, 'full state repeated', False)
    memory['full'] = True
    again = not memory.get('repeating')
    memory['repeating'] = True
    if now - memory.get('time', 0) < 3.0:
        memory['lines'] = previous
        return ([], 'full send rate-limited, repeat follows', again)
    memory['time'] = now
    return (lines, 'full state re-announced', again)


class StateBroadcaster(TaskOwner):

    def __init__(self, sessionWindow, serviceProvider):
        TaskOwner.__init__(self, serviceProvider.taskScheduler)
        self.__sessionWindow = sessionWindow
        self.__serviceProvider = serviceProvider
        self.__t5de_listeners = []
        self.__t5de_subscribed = set()
        self.__serviceProvider.eventBus.register(self.__sessionWindow, 'BroadcastSessionState', self.__handleBroadcastEvent)
        self.attachTask(self.__periodicallyBroadcast())
        self.attachTask(self.__t5de_pollLoop())

    @task
    def __periodicallyBroadcast(self):
        cliffs = [15, 30, 60]
        cliffIndex = 0
        maxCliffIndex = len(cliffs) - 1
        while not self.__sessionWindow.isDisposed():
            yield Sleep(cliffs[cliffIndex])
            if not self.__sessionWindow.isDisposed() and self.__sessionWindow.isFullyLoaded() or cliffIndex == maxCliffIndex:
                yield self.broadcast('periodic state send')
            cliffIndex = min(cliffIndex + 1, maxCliffIndex)

    @task
    def __t5de_pollLoop(self):
        """Keep polling for the whole session: avatars can take minutes to appear."""
        while not self.__sessionWindow.isDisposed():
            yield Sleep(0.5)
            if self.__sessionWindow.isDisposed():
                return
            self.__t5de_pollHangout()
            self.__t5de_applyLooks()

    def __t5de_applyLooks(self):
        """Seat and dress already-created avatars from *this room's* scene mount.

        Each window owns its avatars (its own participant list), so this is per room by
        construction. It deliberately does NOT try to guess which room tab is focused:
        `getActiveMode().getSessionWindow()` does not reliably return the window the
        broadcaster holds, and a false negative left every live room in the default
        outfit (no looks applied at all).
        """
        try:
            from imvu.gateway.ChatGateway import current_scene_looks, current_scene_seats
            instance = _t5de_instance_of(self.__sessionWindow)
            looks = current_scene_looks(instance) or {}
            seats = current_scene_seats(instance) or {}
            if not looks and not seats:
                return
            window = self.__sessionWindow
            applied = getattr(self, '_t5de_applied', None)
            if not isinstance(applied, dict):
                applied = self._t5de_applied = {}
            seated = getattr(self, '_t5de_seated', None)
            if seated is None:
                seated = self._t5de_seated = {}
            missingAvatars = getattr(self, '_t5de_missing_avatars', None)
            if missingAvatars is None:
                missingAvatars = self._t5de_missing_avatars = set()
            for userId in list(seats.keys()):
                wanted = seats.get(userId)
                if not wanted:
                    continue
                pyAv = None
                try:
                    pyAv = window.pyAvForUserId(userId=userId)
                except Exception:
                    pyAv = None
                if pyAv is None:
                    continue
                # The avatar controller can be recreated (room re-entry, participant list
                # rebuild): a stored outcome belongs to the old object, not to this one.
                previous = seated.get(userId)
                if previous and previous[0] is pyAv and previous[1] == wanted:
                    continue
                try:
                    model = getattr(pyAv, 'avatarModel', None)
                    if model is not None:
                        model.setSeat(wanted)
                        seated[userId] = (pyAv, wanted)
                        logger.info('t5de: seated %r at %r', userId, wanted)
                except Exception:
                    logger.exception('t5de: setSeat failed for %r', userId)

            for userId in list(looks.keys()):
                pids = tuple(looks.get(userId) or ())
                if not pids:
                    continue
                pyAv = None
                try:
                    pyAv = window.pyAvForUserId(userId=userId)
                except Exception:
                    pyAv = None
                if pyAv is None:
                    if userId not in missingAvatars:
                        missingAvatars.add(userId)
                        logger.info('t5de: no avatar yet for %r in %r - outfit deferred', userId, instance)
                    continue
                missingAvatars.discard(userId)
                # Same reasoning as seats: re-key on the avatar object, otherwise a rebuilt
                # avatar keeps its default look (measured: Guest_LOGO22 created twice, the
                # 34-product outfit applied only to the first instance).
                previous = applied.get(userId)
                if previous and previous[0] is pyAv and previous[1] == pids:
                    continue
                try:
                    window.applyOutfit(pyAv, (' ').join([ str(p) for p in pids ]), isOutfit=True)
                    applied[userId] = (pyAv, pids)
                    logger.info('t5de: applied outfit for %r: %d products%s', userId, len(pids), ' ' + str(list(pids[:8])) + '...' if len(pids) > 8 else ' ' + str(list(pids)))
                except Exception:
                    logger.exception('t5de: applyOutfit failed for %r', userId)

        except Exception:
            logger.exception('t5de: apply state failed')

        return

    def __t5de_pollHangout(self):
        instance = _t5de_instance_of(self.__sessionWindow)
        try:
            from imvu.gateway.ChatGateway import consume_pending_audience
            audienceQueue, audienceState, audienceMsg = consume_pending_audience(instance)
        except Exception:
            audienceQueue, audienceState, audienceMsg = (None, None, None)
        else:
            if audienceQueue and audienceQueue not in self.__t5de_subscribed:
                try:
                    from imvu.imq.MQManager import MQListener
                    sessionWindow = self.__sessionWindow

                    class _T5deAudienceListener(MQListener):

                        def __repr__(self):
                            return '<t5de audience %r for %r>' % (audienceQueue, instance)

                        def __t5de_state(self, message, state):
                            try:
                                if getattr(message, 'mount', None) == audienceState:
                                    _t5de_cache_audience(sessionWindow, state)
                            except Exception:
                                logger.exception('t5de: audience state failed')

                        def onCreateMount(self, message, state):
                            self.__t5de_state(message, state)

                        def onStateChange(self, message, state, delta):
                            self.__t5de_state(message, state)

                        def onImqMessage(self, message):
                            try:
                                if getattr(message, 'mount', None) == audienceMsg:
                                    _t5de_handle_chat(message, sessionWindow, instance)
                            except Exception:
                                logger.exception('t5de: audience message failed')

                            return

                    self.__serviceProvider.mqManager.subscribe(audienceQueue, _T5deAudienceListener())
                    self.__t5de_subscribed.add(audienceQueue)
                    logger.info('t5de: audience subscribe ok for %r (%r/%r)', instance, audienceQueue, audienceMsg)
                except Exception:
                    logger.exception('t5de: audience subscribe failed for %r', audienceQueue)

            try:
                from imvu.gateway.ChatGateway import consume_pending_hangout
                queue, stateMount, messageMount = consume_pending_hangout(instance)
            except Exception:
                return

        if not queue or queue in self.__t5de_subscribed:
            return
        else:
            try:
                from imvu.imq.MQManager import MQListener
                subscribed = self.__t5de_subscribed
                sessionWindow = self.__sessionWindow

                class _HangoutListener(MQListener):

                    def __repr__(self):
                        return '<t5de hangout %r for %r>' % (queue, instance)

                    def __t5de_dump(self, kind, message, state, delta=None):
                        try:
                            mount = getattr(message, 'mount', None)
                            keys = sorted(state.keys()) if hasattr(state, 'keys') else type(state).__name__
                            length = len(state) if hasattr(state, '__len__') else -1
                            logger.info('t5de: HOOK[%s] %s mount=%r len=%r keys=%r', queue, kind, mount, length, keys)
                            if mount == 'scene_state_mount':
                                _t5de_cache_scene(sessionWindow, state)
                                try:
                                    from imvu.gateway.ChatGateway import post_join
                                    post_join(instance)
                                except Exception:
                                    logger.exception('t5de: post_join trigger failed')

                            if mount == 'audience_state_mount':
                                _t5de_cache_audience(sessionWindow, state)

                            if delta is not None:
                                logger.info('t5de: HOOK[%s] %s delta=%r', queue, kind, str(delta)[:220])
                        except Exception:
                            logger.exception('t5de: hook dump failed')

                        return

                    def onCreateMount(self, message, state):
                        self.__t5de_dump('create', message, state)

                    def onStateChange(self, message, state, delta):
                        self.__t5de_dump('state', message, state, delta)

                    def onImqMessage(self, message):
                        try:
                            mount = getattr(message, 'mount', None)
                            payload = getattr(message, 'payload', None)
                            logger.info('t5de: IMQ mount=%r payload=%s', mount, _t5de_hidden(payload))
                            _t5de_handle_chat(message, sessionWindow, instance)
                        except Exception:
                            logger.exception('t5de: hook imq failed')

                        return

                listener = _HangoutListener()
                self.__t5de_listeners.append(listener)
                self.__serviceProvider.mqManager.subscribe(queue, listener)
                subscribed.add(queue)
                logger.info('t5de: MAIN-THREAD subscribe ok for %r (state=%r message=%r) room=%r', queue, stateMount, messageMount, instance)
            except Exception:
                logger.exception('t5de: main-thread subscribe failed for %r', queue)

            return

    def __handleBroadcastEvent(self, event):
        self.attachTask(self.broadcast(event.info['reason']))

    @task
    def __t5de_repeatState(self):
        yield Sleep(T5DE_REPEAT_AFTER)
        if not self.__sessionWindow.isDisposed():
            yield self.broadcast(T5DE_REPEAT_REASON)

    @task
    def broadcast(self, reason):
        state = yield self.__sessionWindow.myState()
        try:
            lines = list(state or [])
        except Exception:
            lines = []
        memory = self.__dict__.setdefault('_t5de_sent', {})
        to_send, note, again = _t5de_lines_to_send(memory, lines, str(reason), _time.time())
        logger.info('t5de: %s (%s): %d line(s)', note, reason, len(to_send))
        if again:
            self.attachTask(self.__t5de_repeatState())
        if to_send:
            logger.info('StateBroadcaster.broadcast(): sending %r reason: %r', to_send, reason)
            for line in to_send:
                self.__sessionWindow.getSession().sendImMessage(messageText=line)

        return
