# -*- coding: utf-8 -*-
# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: im\StateBroadcaster.pyo
# Compiled at: 2026-04-09 03:06:21
from imvu.task import task, TaskOwner, Sleep, RunUntilComplete
import logging
import time as _time
logger = logging.getLogger('imvu.' + __name__)


def _t5de_instance_of(sessionWindow):
    """The room instance this session window belongs to (two windows -> two rooms)."""
    try:
        session = sessionWindow.getSession()
        if session is not None and hasattr(session, 'getRoomInstanceId'):
            return session.getRoomInstanceId()
    except Exception:
        logger.exception('t5de: could not read room instance id')
    return None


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
            if not hasattr(pv, 'get'):
                continue
            try:
                uid = int(pv.get('userId'))
            except Exception:
                continue
            try:
                seat = int(pv.get('seat_number') or 0)
            except Exception:
                seat = 0
            roster.append({'seat': seat, 'userId': uid})
            try:
                furni = int(pv.get('seat_furni_id') or 0)
            except Exception:
                furni = 0
            seats[uid] = (seat, furni)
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
                        pids = [int(x) for x in parsed.split() if x.strip().isdigit()]
                    elif isinstance(parsed, dict):
                        pids = parsed.get('pids')
                    if pids is None:
                        candidate = [int(x) for x in raw.split() if x.strip().isdigit()]
                        pids = candidate or None
                elif isinstance(raw, dict):
                    pids = raw.get('pids')
            except Exception:
                pids = None
            if isinstance(pids, list) and pids:
                looks[uid] = pids
            else:
                logger.info('t5de: %r has no usable look_products (raw=%r)', uid, str(raw)[:140])
        if roster:
            set_scene_participants(instanceId, roster, looks, seats)
            logger.info('t5de: ROSTER%r', roster)
            # counts, not the pid lists: a full look is ~30 ids per person and used to push
            # the interesting part of the line past the log's 512-character cut
            logger.info('t5de: LOOKS %r', dict((uid, len(pids)) for uid, pids in looks.items()))
            logger.info('t5de: SEATS%r', seats)
    except Exception:
        logger.exception('t5de: scene cache failed')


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
    key = (str(instanceId), str(sender), str(text))
    now = _time.time()
    previous = _T5DE_RECENT_CHAT.get(key)
    _T5DE_RECENT_CHAT[key] = now
    if len(_T5DE_RECENT_CHAT) > 256:
        for stale in [k for k, t in _T5DE_RECENT_CHAT.items() if now - t > windowSeconds]:
            _T5DE_RECENT_CHAT.pop(stale, None)
    return previous is not None and (now - previous) < windowSeconds


def _t5de_handle_chat(message, sessionWindow=None, instanceId=None):
    """Feed a live-room chat line into the local session as an ImMessage."""
    try:
        import time as _time
        import json as _json
        import im.common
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
        audienceQueue, audienceMount = None, None
        try:
            from imvu.gateway.ChatGateway import get_audience_channel
            audienceQueue, audienceMount = get_audience_channel(instanceId)
        except Exception:
            pass
        # The scene, hangout and audience experiences share one queue and differ only by
        # mount ("scene_message_mount" vs "audience_message_mount"), so accept any of them:
        # the audience mount is where Desktop publishes live-room chat and whispers.
        accepted = [m for m in (messageMount, audienceMount) if m]
        if mount and mount not in accepted:
            logger.info('t5de: message on unexpected mount %r for %r ignored', mount, instanceId)
            return
        payload = getattr(message, 'message', None)
        if payload is None:
            payload = getattr(message, 'payload', None)
        if not payload:
            return
        logger.info('t5de: CHATRAW user=%r %r', getattr(message, 'user_id', None), str(payload)[:240])
        try:
            data = _json.loads(payload)
        except Exception:
            logger.info('t5de: chat payload not JSON: %r', str(payload)[:160])
            return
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
        # Whispers ride the same channel as an addressed protocol line:
        #   *t5de:whisper {"to": <cid>, "text": "..."}
        # Only the addressee renders it; everybody else (including clients without this
        # patch, which ignore *-prefixed lines) drops it.
        try:
            from imvu.gateway.ChatGateway import parse_whisper, my_cid, note_whisper
            whisper = parse_whisper(text)
        except Exception:
            whisper = None
        if whisper is not None:
            toCid, body = whisper
            try:
                senderInt = int(sender)
            except Exception:
                senderInt = 0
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
            # toId = my own id: the chat tool renders "X whispers: …" (with the whisper
            # colouring) whenever info.to equals the local user, so a real whisper row is
            # produced instead of a "(whisper)" prefix in a normal chat line.
            msg = im.common.ImMessage(message=body, timestamp=_time.time(),
                                      fromId=senderInt, toId=toCid, isMacroExpansionMsg=False)
            dispatcher.notifyNewMessage(msg)
            logger.info('t5de: WHISPER from %r (room %r): %r', senderInt, instanceId, body[:100])
            return
        # The experience message mount is shared with the client's own protocol
        # commands, not just chat: other presenters publish things like
        #   {"message": "*imvu:trigger o22", ...}
        # Re-dispatching those makes the client *execute* them, and commands such as
        # *imvu:trigger call pyAvFromMessage(), which asserts that the sender already
        # has an avatar in this session window - that assertion killed the client.
        # Chat we can render; protocol commands we must not run.
        if isinstance(text, basestring) and text.lstrip().startswith('*'):
            logger.info('t5de: dropping protocol command from %r: %r', sender, text[:120])
            return
        # A whisper on the audience channel is an ordinary message with a recipient, exactly
        # like a normal room. Only the addressee renders it.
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
            try:
                senderInt = int(sender)
            except Exception:
                senderInt = 0
            if targetInt != me:
                logger.info('t5de: whisper for %r from %r hidden', targetInt, senderInt)
                return
            note_whisper(instanceId, senderInt)
            dispatcher = get_live_dispatcher(instanceId)
            if dispatcher is None:
                return
            msg = im.common.ImMessage(message=text, timestamp=_time.time(),
                                      fromId=senderInt, toId=me, isMacroExpansionMsg=False)
            dispatcher.notifyNewMessage(msg)
            logger.info('t5de: WHISPER from %r (room %r): %r', senderInt, instanceId,
                        str(text)[:100])
            return
        try:
            sender = int(sender)
        except Exception:
            logger.info('t5de: chat without a usable sender, dropping: %r', text[:120])
            return
        dispatcher = get_live_dispatcher(instanceId)
        if dispatcher is None:
            logger.info('t5de: no dispatcher registered yet for %r, dropping chat from %r', instanceId, sender)
            return
        msg = im.common.ImMessage(message=text, timestamp=_time.time(), fromId=sender,
                                  toId=0, isMacroExpansionMsg=False)
        # Only relevant while the (now disabled) mirror is on: it published each public line
        # on two mounts, so the second copy had to be dropped. With the mirror off, two
        # identical lines are genuinely two messages and must both appear.
        if _t5de_mirroring():
            if _t5de_is_duplicate(instanceId, str(sender), text):
                logger.info('t5de: duplicate chat from %r dropped (mirrored line)', str(sender))
                return
        dispatcher.notifyNewMessage(msg)
        logger.info('t5de: CHAT from %r (room %r): %r', sender, instanceId, text[:100])
    except Exception:
        logger.exception('t5de: chat dispatch failed')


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
            # userId -> the pid tuple that avatar is currently wearing. A plain "already
            # dressed" set was wrong: it dressed every avatar once, when it appeared, and
            # then ignored the outfit changes the scene mount keeps publishing, so someone
            # who changed clothes after joining kept the outfit they arrived in.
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
                if not wanted or seated.get(userId) == wanted:
                    continue
                pyAv = None
                try:
                    pyAv = window.pyAvForUserId(userId=userId)
                except Exception:
                    pyAv = None
                if pyAv is None:
                    continue
                try:
                    model = getattr(pyAv, 'avatarModel', None)
                    if model is not None:
                        model.setSeat(wanted)
                        seated[userId] = wanted
                        logger.info('t5de: seated %r at %r', userId, wanted)
                except Exception:
                    logger.exception('t5de: setSeat failed for %r', userId)
            for userId in list(looks.keys()):
                pids = tuple(looks.get(userId) or ())
                if not pids:
                    # never record "dressed in nothing": the look may arrive on a later poll
                    continue
                if applied.get(userId) == pids:
                    continue
                pyAv = None
                try:
                    pyAv = window.pyAvForUserId(userId=userId)
                except Exception:
                    pyAv = None
                if pyAv is None:
                    if userId not in missingAvatars:
                        missingAvatars.add(userId)
                        logger.info('t5de: no avatar yet for %r in %r - outfit deferred',
                                    userId, instance)
                    continue
                missingAvatars.discard(userId)
                try:
                    window.applyOutfit(pyAv, ' '.join([str(p) for p in pids]), isOutfit=True)
                    applied[userId] = pids
                    logger.info('t5de: applied outfit for %r: %d products%s', userId, len(pids),
                                (' ' + str(list(pids[:8])) + '...') if len(pids) > 8 else ' ' + str(list(pids)))
                except Exception:
                    logger.exception('t5de: applyOutfit failed for %r', userId)
        except Exception:
            logger.exception('t5de: apply state failed')

    def __t5de_pollHangout(self):
        instance = _t5de_instance_of(self.__sessionWindow)
        # Live-room chat/whispers arrive on the audience channel; subscribe to it as well.
        try:
            from imvu.gateway.ChatGateway import consume_pending_audience
            audienceQueue, audienceState, audienceMsg = consume_pending_audience(instance)
        except Exception:
            audienceQueue, audienceState, audienceMsg = (None, None, None)
        if audienceQueue and audienceQueue not in self.__t5de_subscribed:
            try:
                from imvu.imq.MQManager import MQListener
                sessionWindow = self.__sessionWindow

                class _T5deAudienceListener(MQListener):
                    def __repr__(self):
                        return '<t5de audience %r for %r>' % (audienceQueue, instance)

                    def onImqMessage(self, message):
                        try:
                            if getattr(message, 'mount', None) == audienceMsg:
                                _t5de_handle_chat(message, sessionWindow, instance)
                        except Exception:
                            logger.exception('t5de: audience message failed')

                self.__serviceProvider.mqManager.subscribe(audienceQueue,
                                                           _T5deAudienceListener())
                self.__t5de_subscribed.add(audienceQueue)
                logger.info('t5de: audience subscribe ok for %r (%r/%r)', instance,
                            audienceQueue, audienceMsg)
            except Exception:
                logger.exception('t5de: audience subscribe failed for %r', audienceQueue)
        try:
            from imvu.gateway.ChatGateway import consume_pending_hangout
            queue, stateMount, messageMount = consume_pending_hangout(instance)
        except Exception:
            return
        if not queue or queue in self.__t5de_subscribed:
            return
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
                        if delta is not None:
                            logger.info('t5de: HOOK[%s] %s delta=%r', queue, kind, str(delta)[:220])
                    except Exception:
                        logger.exception('t5de: hook dump failed')

                def onCreateMount(self, message, state):
                    self.__t5de_dump('create', message, state)

                def onStateChange(self, message, state, delta):
                    self.__t5de_dump('state', message, state, delta)

                def onImqMessage(self, message):
                    try:
                        mount = getattr(message, 'mount', None)
                        payload = getattr(message, 'payload', None)
                        logger.info('t5de: IMQ mount=%r payload=%r', mount, str(payload)[:220])
                        _t5de_handle_chat(message, sessionWindow, instance)
                    except Exception:
                        logger.exception('t5de: hook imq failed')

            listener = _HangoutListener()
            self.__t5de_listeners.append(listener)
            self.__serviceProvider.mqManager.subscribe(queue, listener)
            subscribed.add(queue)
            logger.info('t5de: MAIN-THREAD subscribe ok for %r (state=%r message=%r) room=%r', queue, stateMount, messageMount, instance)
        except Exception:
            logger.exception('t5de: main-thread subscribe failed for %r', queue)

    def __handleBroadcastEvent(self, event):
        self.attachTask(self.broadcast(event.info['reason']))

    @task
    def broadcast(self, reason):
        state = yield self.__sessionWindow.myState()
        try:
            lines = list(state or [])
        except Exception:
            lines = []
        # The periodic/event-driven broadcast used to re-send "*use <37 products>" and
        # "*msg SeatAssignment ..." over and over: every *use made the client re-apply the
        # whole outfit locally (asset churn, 3D budget exhaustion) and every *msg became a
        # REST setSeat write. Publish only the lines that actually changed, and only new
        # ones (a seat change must not drag the whole outfit along with it).
        reasonText = str(reason)
        periodic = 'periodic' in reasonText.lower()
        previous = getattr(self, '_t5de_lastLines', None)
        if not periodic:
            # "Other avatar joined chat" is the client telling us a newcomer needs our state:
            # the whole look/seat announcement must be re-sent, even when nothing changed.
            # Suppressing it (the dedupe below) left late joiners with no `*use` line, so they
            # could not render our avatar at all. Rate-limit instead of dropping: a burst of
            # joins must not produce a burst of full re-announcements.
            now = _time.time()
            lastFull = getattr(self, '_t5de_lastFullSend', 0)
            if now - lastFull < 3.0:
                logger.info('t5de: broadcast skipped (%s): full send rate-limited', reason)
                return
            self._t5de_lastFullSend = now
            self._t5de_lastLines = set(lines)
            to_send = lines
            logger.info('t5de: full state re-announced (%s): %d line(s)', reason, len(to_send))
        else:
            if previous is not None and previous == set(lines):
                logger.info('t5de: broadcast skipped (%s): state unchanged', reason)
                return
            to_send = lines if previous is None else [line for line in lines if line not in previous]
            self._t5de_lastLines = set(lines)
        if not to_send:
            logger.info('t5de: broadcast skipped (%s): no changed lines', reason)
            return
        logger.info('StateBroadcaster.broadcast(): sending %r reason: %r', to_send, reason)
        for line in to_send:
            self.__sessionWindow.getSession().sendImMessage(messageText=line)
