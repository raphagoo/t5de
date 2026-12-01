# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: imvu\imq\MQManager.pyo
# Compiled at: 2026-04-09 03:06:21
from google.protobuf import message
import logging, weakref, imvu
try:
    import imvu.imq.proto.gw_messages_pb25 as gw_messages_pb2
except ImportError as e:
    import imvu.imq.proto.gw_messages_pb2 as gw_messages_pb2

from imvu.imq.imqconnection import IMQConnection, IMQError
from imvu.task import CompletedFuture, Future, task, Return
from imvu.weaklist import WeakList
logger = logging.getLogger('imvu.' + __name__)

class QueueSubscription(object):

    def __init__(self, callback):

        def ref(pair):
            return TaggedWeakRef(pair, callback)

        self.__listeners = WeakList(ref)
        self.__future = Future()

    def addListener(self, listener, properties):
        self.__listeners.append((listener, properties))

    @property
    def listeners(self):
        return self.__listeners

    @property
    def future(self):
        return self.__future

    def reset(self):
        self.__future = Future()


class MQManager(object):
    IMQ_CONNECTED_EVENT = 'IMQ connected'
    IMQ_DISCONNECTED_EVENT = 'IMQ disconnected'
    IMQ_STATE_CHANGE_EVENT = 'IMQ state change'

    def __init__(self, serviceProvider):
        self.__serviceProvider = serviceProvider
        self.__userAccount = None
        self.__subscriptions = {}
        self.__successFutures = {}
        self.__stateData = {}
        self.__initialized = Future()
        self.__connection = None
        return

    def initialize(self, userAccount, sslHost=None):
        logger.info('MQManager.initialize()')
        self.__userAccount = userAccount
        if self.enabled():
            self.__connection = IMQConnection(self.__serviceProvider, self)
            self.__connection.connect(userAccount, sslHost=sslHost)
        self.__initialized.complete(None)
        return self.__connectFuture()

    def isConnected(self):
        if self.__connection is not None:
            return self.__connection.connected()
        else:
            return False

    def reconnect(self):
        if self.__connection is not None:
            return self.__connection.reconnect()
        else:
            return

    def state(self):
        if self.__connection is not None:
            return self.__connection.state()
        else:
            return

    def nextReconnect(self):
        if self.__connection is not None:
            return self.__connection.nextReconnect()
        else:
            return

    def isDisabled(self):
        return False

    def enabled(self, feature=None):
        if self.__userAccount is None:
            raise IMQError('Cannot call MQManager.enabled() before MQManager is initialized')
        if feature is not None:
            return self.__userAccount.getImvuConfigBool('client.%s' % feature)
        else:
            return True

    def sendMessage(self, payload, queue, mount):
        if not queue:
            try:
                from imvu.gateway.ChatGateway import get_live_queue
                liveQueue, liveMount = get_live_queue()
            except Exception:
                liveQueue, liveMount = (None, None)
            if liveQueue and liveMount:
                queue = liveQueue
                mount = liveMount
                logger.info('t5de: routing outgoing message to %r/%r', queue, mount)
            else:
                logger.info('t5de: sendMessage suppressed - no queue (no live channel yet)')
                return CompletedFuture(False)
        try:
            from imvu.gateway.ChatGateway import post_set_seat, instance_for_queue
            import sys as _sys
            import imvu.gateway.ChatGateway  # noqa: F401 - make sure the module is loaded
            # `from imvu.gateway import ChatGateway` gives the *class* of that name (the
            # package re-exports it), which has none of the module-level helpers used below.
            _cg = _sys.modules.get('imvu.gateway.ChatGateway')
            if _cg is None:
                raise ImportError('imvu.gateway.ChatGateway module not found')
            instance = instance_for_queue(queue)
            if instance:
                # only live-room channels translate seat assignments into REST writes
                import json as _json
                _d = _json.loads(payload)
                _text = (_d or {}).get('message') or ''
                if _text.startswith('*msg SeatAssignment'):
                    _parts = _text.split()
                    if len(_parts) >= 6:
                        post_set_seat(_parts[-2], _parts[-1], instance)
                elif _text.lower().startswith('/invite'):
                    # "/invite <cid>" invites someone into this live room (Desktop protocol:
                    # POST audience_experience {action:{type:'sendInvite'}}). Swallowed so it
                    # never appears as chat, and it must not reach the server as text.
                    parts = _text.split()
                    if len(parts) < 2 or not parts[1].isdigit():
                        logger.info('t5de: /invite needs a numeric user id (e.g. /invite 123456)')
                        return CompletedFuture(False)
                    logger.info('t5de: /invite %s into %r', parts[1], instance)
                    _cg.invite_to_live_room(parts[1], instance)
                    return CompletedFuture(True)
                else:
                    # Whispers: our "/w <cid|name> <text>", "/whisper ...", "/r <text>", and
                    # the classic chat tool's own whisper UI (which sends {'to': <cid>,
                    # 'message': ...}). A live room has no chat server, so both are rewritten
                    # into the addressed envelope on this room's channel; only the addressee's
                    # client renders it.
                    #
                    # "/wm <target> <text>" is different on purpose: it goes out over IMVU's
                    # conversations API as a real IM, so Desktop and mobile users receive it.
                    if str(_text).strip().startswith('*uid'):
                        # the chat tool announces a whisper target with this line; the room
                        # channel has no private mode and answers not_allowed_to_perform_operation
                        logger.info('t5de: swallowed whisper announcement in %r', instance)
                        return CompletedFuture(True)
                    if str(_text).strip().lower() in ('/roster', '/participantprobe'):
                        # diagnostic: which branch does getParticipants take for this room?
                        info = _cg.describe_participants(instance)
                        logger.info('t5de: /roster -> %r', info)
                        return CompletedFuture(True)
                    if str(_text).strip().lower() in ('/cache', '/cacheprobe'):
                        # diagnostic: prune the asset caches now and report the result
                        stats = _cg.maintain_cache_once()
                        logger.info('t5de: /cache -> %r', stats)
                        return CompletedFuture(True)
                    if str(_text).strip().lower() in ('/imrpc', '/rpcprobe'):
                        # diagnostic: which messaging methods does the XMLRPC service expose?
                        _cg.probe_message_rpc()
                        return CompletedFuture(True)
                    if str(_text).strip().lower() in ('/chatprobe', '/roomprobe'):
                        # diagnostic: does this live room expose a chat/IMQ queue?
                        _cg.probe_live_room_chat(instance)
                        return CompletedFuture(True)
                    if str(_text).strip().lower() in ('/wprobe', '/imdebug'):
                        # diagnostic: dump the shape of this account's conversations/messages
                        _cg.probe_conversations()
                        return CompletedFuture(True)
                    desktop = _cg.desktop_whisper_command(instance, _text)
                    if desktop is not None:
                        target, body = desktop
                        if not target:
                            logger.info('t5de: /wm target not found in %r: %r', instance,
                                        str(_text)[:80])
                            return CompletedFuture(False)
                        _cg.send_desktop_whisper(target, body)
                        return CompletedFuture(True)
                    action, extra = _cg.prepare_outgoing(instance, _d, _text)
                    if action == 'drop':
                        logger.info('t5de: whisper cannot be addressed in %r: %r', instance,
                                    str(_text)[:80])
                        return CompletedFuture(False)
                    if action == 'untouched' and _cg.is_audience_room(instance):
                        # Desktop/mobile read the live-room conversation from the *audience*
                        # mount, not from the scene mount this client publishes on. Mirror the
                        # public line there so those users see our chat too; receive-side
                        # duplicate suppression drops the copy for patched classic clients.
                        plainText = _text if isinstance(_text, basestring) else ''
                        if plainText.strip() and not plainText.lstrip().startswith('*'):
                            _cg.mirror_chat_to_audience(
                                instance, plainText,
                                send=lambda payload, q, m: self.__connection.sendMessage(payload, q, m),
                                dumps=_json.dumps)
                    if action == 'whisper':
                        # A normal room whispers on its chat queue; a live room has none, but
                        # its audience experience does (/exp/<id>/subexperiences with
                        # audience_message_mount). That is the channel Desktop listens on, so
                        # an addressed message there arrives as a whisper for Desktop/mobile.
                        target, body = extra
                        audienceQueue, audienceMount = _cg.get_audience_channel(instance)
                        if audienceQueue and not _cg.audience_joined(instance):
                            # IMQ refuses publishes from non-members of the audience experience
                            logger.info('t5de: joining the audience channel of %r before whispering',
                                        instance)
                            _cg.join_audience(instance)
                        if not audienceQueue or not audienceMount:
                            logger.info('t5de: no audience channel for %r yet, whispering as IM',
                                        instance)
                            _cg.send_desktop_whisper(target, body)
                            return CompletedFuture(True)
                        _d['to'] = int(target)
                        _d['message'] = body
                        bodyJson = _json.dumps(_d)
                        logger.info('t5de: whisper -> %r on %r/%r: %r', target, audienceQueue,
                                    audienceMount, str(body)[:80])
                        opId = self.__connection.sendMessage(bodyJson, audienceQueue, audienceMount)
                        future = self.__successFutures[opId] = Future()
                        return future
        except Exception:
            logger.exception('t5de: seat/invite intercept failed')
        if not self.__connection.connected():
            return CompletedFuture(None, IMQError('IMQ is not connected'))
        else:
            opId = self.__connection.sendMessage(payload, queue, mount)
            future = self.__successFutures[opId] = Future()
            return future

    def sendStateChange(self, payload, queue, mount):
        if not queue:
            logger.info('t5de: sendStateChange suppressed - no queue')
            return CompletedFuture(False)
        if not self.__connection.connected():
            return CompletedFuture(None, IMQError('IMQ is not connected'))
        else:
            opId = self.__connection.sendStateChange(payload, queue, mount)
            future = self.__successFutures[opId] = Future()
            return future

    def subscribe(self, queue, listener, properties=None):
        if self.__register(queue, listener, properties):
            self.__subscribe((queue,))
        return self.waitForSubscription(queue)

    def subUnsub(self, subscriptions, unsubscriptions):
        if unsubscriptions:
            actualUnsubs = []
            for unsub in unsubscriptions:
                if self.__unregister(unsub['queue'], unsub['listener']):
                    actualUnsubs.append(unsub['queue'])

            if len(actualUnsubs) > 0:
                self.__unsubscribe(actualUnsubs)
        futures = []
        if subscriptions:
            actualSubs = []
            for sub in subscriptions:
                if self.__register(sub['queue'], sub['listener'], sub.get('properties')):
                    actualSubs.append(sub['queue'])

            if len(actualSubs) > 0:
                self.__subscribe(actualSubs)
            for sub in subscriptions:
                futures.append(self.__subscriptions[sub['queue']].future)

        return futures

    def unsubscribe(self, queue, listener):
        if self.__unregister(queue, listener):
            self.__unsubscribe((queue,))

    @task
    def waitForConnection(self):
        if not self.enabled():
            yield Return(False)
        yield self.__connectFuture()
        yield Return(self.__connection is not None)
        return

    def waitForInitialization(self):
        return self.__initialized

    def waitForSubscription(self, queue):
        try:
            return self.__subscriptions[queue].future
        except (KeyError, TypeError):
            logger.info('t5de: waitForSubscription(%r) has no subscription - returning completed future', queue)
            return CompletedFuture(False)

    def getMyUserQueueName(self):
        return self.getUserQueueName(self.__userAccount.getUserId())

    def getUserQueueName(self, cid):
        return '/user/%s' % str(cid)

    def getWebMessageMountName(self):
        return 'web_msg'

    def __connectFuture(self):
        if self.__connection is not None:
            return self.__connection.connectFuture()
        else:
            return CompletedFuture(None)

    def __inboundTrafficTimedOut(self):
        return self.__lastReadableTime + MQManager.CONN_TIMEOUT < self.__serviceProvider.timeProvider()

    def __handleStateChange(self, message):
        delta = {}
        state = self.__stateData.setdefault((message.queue, message.mount), {})
        for p in message.properties:
            delta[p.key] = p.value
            if p.value == '':
                if state.has_key(p.key):
                    del state[p.key]
                else:
                    logger.info('Failed to delete value from queue state. Key not found')
            else:
                state[p.key] = p.value

        listeners = self.__getListeners(message.queue)
        if listeners:
            for listener, properties in listeners:
                listener.onStateChange(message, state, delta)

    def __handleCreateMount(self, message):
        state = dict((p.key, p.value) for p in message.properties)
        self.__stateData[(message.queue, message.mount)] = state
        listeners = self.__getListeners(message.queue)
        if listeners:
            for listener, properties in listeners:
                listener.onCreateMount(message, state)

    def __handleJoinedQueue(self, queueName):
        logger.info('MQManager: joined queue %r', queueName)

    def __handleLeftQueue(self, message):
        queue = message.queue
        listeners = self.__getListeners(queue)
        if listeners:
            for listener, properties in listeners:
                listener.onLeave(message)

    def __getListeners(self, queue):
        subscription = self.__subscriptions.get(queue, None)
        if subscription:
            return subscription.listeners
        else:
            return

    def __subscribe(self, queues):
        if self.__connection.connected():
            opIds = self.__connection.sendSubscribe(queues)
            for opId, queue in zip(opIds, queues):
                self.__successFutures[opId] = self.__subscriptions[queue].future

    def __register(self, queue, listener, properties=None):
        first = False

        def callback(_):
            if not self.__getListeners(queue):
                if self.__connection.connected():
                    self.__connection.sendUnsubscribe([queue])
                del self.__subscriptions[queue]

        if not self.__getListeners(queue):
            self.__subscriptions[queue] = QueueSubscription(callback)
            first = True
        self.__subscriptions[queue].addListener(listener, properties)
        return first

    def __unsubscribe(self, queues):
        if self.__connection.connected():
            self.__connection.sendUnsubscribe(queues)

    def __unregister(self, queue, listener):
        last = False
        if queue in self.__subscriptions:
            self.__subscriptions[queue].listeners.filterfalse(lambda elem: elem[0] == listener)
            if not self.__subscriptions[queue].listeners:
                del self.__subscriptions[queue]
                last = True
        else:
            logger.info('Failed to remove listener: %r. Listener is not registered.', listener)
        return last

    def onCleanup(self):
        for future in self.__successFutures.itervalues():
            future.complete(None, IMQError('Socket closed before completion'))

        self.__successFutures = {}
        for subscription in self.__subscriptions.itervalues():
            future = subscription.future
            subscription.reset()
            if not future.isComplete():
                future.complete(None, IMQError('Socket closed before completion'))

        return

    def onConnected(self):
        self.__serviceProvider.eventBus.fire(self, MQManager.IMQ_CONNECTED_EVENT, {})

    def onDisconnected(self):
        self.__serviceProvider.eventBus.fire(self, MQManager.IMQ_DISCONNECTED_EVENT, {})

    def onConnectionStateChange(self, state):
        self.__serviceProvider.eventBus.fire(self, MQManager.IMQ_STATE_CHANGE_EVENT, {'state': state})

    def onAuthenticated(self):
        return self.__subscriptions.keys()

    def onOpenFloodgates(self, queueOpIds):
        for queue, opId in queueOpIds:
            self.__successFutures[opId] = self.__subscriptions[queue].future

    def onIncomingMessage(self, message):
        if isinstance(message, gw_messages_pb2.MsgG2cResult):
            if message.op_id in self.__successFutures:
                if message.status == 0:
                    self.__successFutures[message.op_id].complete(None, None)
                else:
                    try:
                        error = IMQError(message.error_message)
                        raise error
                    except IMQError as e:
                        self.__successFutures[message.op_id].complete(None, error)

                del self.__successFutures[message.op_id]
            else:
                logger.info('MQManager:  attempted to handle result packet with op_id=%d that was never sent from here', message.op_id)
        elif isinstance(message, gw_messages_pb2.MsgG2cLeftQueue):
            self.__handleLeftQueue(message)
        elif isinstance(message, gw_messages_pb2.MsgG2cConnectionClosed):
            self.__connection.forceNewLogin('IMQ user has been kicked off message queue. Probably another login with same cid has occurred')
        elif isinstance(message, gw_messages_pb2.MsgG2cSendMessage):
            listeners = self.__getListeners(message.queue)
            if listeners:
                myself = str(self.__userAccount.getUserId()) == message.user_id
                message_consumed = False
                for listener, properties in listeners:
                    if not myself or myself and properties and properties.get('listen_to_self'):
                        message_consumed = True
                        listener.onImqMessage(message)

                if not message_consumed and myself:
                    logger.debug('MQManager: IMQ from myself: %r/%r/%r', message.queue, message.mount, message.message)
        elif isinstance(message, gw_messages_pb2.MsgG2cStateChange):
            self.__handleStateChange(message)
        elif isinstance(message, gw_messages_pb2.MsgG2cCreateMount):
            self.__handleCreateMount(message)
        elif isinstance(message, gw_messages_pb2.MsgG2cJoinedQueue):
            self.__handleJoinedQueue(message.queue)
        return

    def _sentSincePing(self):
        return self.__connection._sentSincePing()

    def _activityOnSocket(self):
        return self.__connection._activityOnSocket()

    def _getChallengeResponse(self, challenge, imq_auth_token):
        return self.__connection._getChallengeResponse(challenge, imq_auth_token)

    def _isConnected(self):
        return self.__connection.connected()

    def _hasOutstandingReconnectAttempt(self):
        return self.__connection._hasOutstandingReconnectAttempt()

    def _isWaitingForReauth(self):
        return self.__connection._isWaitingForReauth()

    def _listenerExists(self, q):
        return self.__getListeners(q)

    def _sendSuicide(self):
        logger.info('Sending Suicide')
        self.__connection.sendSuicide()

    def _close(self):
        logger.info('closing socket')
        self.__connection._closeSocket()

    def _getSockName(self):
        if self.isConnected():
            return self.__connection._getSockName()

    def _packInBinary(self, messageType, message):
        return self.__connection._packInBinary(messageType, message)


class TaggedWeakRef(object):

    def __init__(self, pair, callback):
        self.ref = weakref.ref(pair[0], callback)
        self.tag = pair[1]

    def __call__(self):
        ref = self.ref()
        if ref:
            return (ref, self.tag)
        else:
            return


class MQListener(object):

    def onCreateMount(self, message, state):
        pass

    def onImqMessage(self, message):
        pass

    def onStateChange(self, message, state, delta):
        pass

    def onLeave(self, message):
        pass