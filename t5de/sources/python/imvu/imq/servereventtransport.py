# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\imvu\imq\servereventtransport.py
# Compiled at: 2026-12-07 21:13:05
"""T5DE: instrument the server-event transport so live-room invitations are visible.

Original behaviour (decompiled, 554.8): every message on the user queue's web mount is
`'<Token> <json payload>'`; the transport fires `ServerEvent.<Token>` on the event bus.
Anything without a listener - which is exactly what a live-room invitation is - is dropped
silently.

This version logs every event and hands invite-shaped ones to ChatGateway.note_server_event,
which can turn them into a notification center entry. Everything else is unchanged.
"""
import logging
from imvu.task import TaskOwner, task, Return
from imvu.imq.MQManager import MQListener
from imvu.imq.imqconnection import IMQError
import imvu.event, json
logger = logging.getLogger('imvu.' + __name__)

def _t5de_note_event(token, payload):
    """Hand one event to the live-room code; never let a bug here break the transport.

    `imvu.gateway` re-exports the *class* named ChatGateway, so `from imvu.gateway import
    ChatGateway` gives the class, not the module the live-room helpers live in - go through
    sys.modules instead.
    """
    try:
        import sys, imvu.gateway.ChatGateway
        module = sys.modules.get('imvu.gateway.ChatGateway')
        if module is None:
            import importlib
            module = importlib.import_module('imvu.gateway.ChatGateway')
        module.note_server_event(token, payload)
    except Exception:
        logger.exception('t5de: server event hook failed for %r', token)

    return


class ServerEventTransport(TaskOwner, MQListener):

    def __init__(self, serviceProvider):
        TaskOwner.__init__(self, serviceProvider.taskScheduler)
        self.__serviceProvider = serviceProvider
        self.__connectFuture = None
        logger.info('ServerEventTransport initialized')

        @task
        def initialize():
            logger.debug('waiting for mqmanager initialization')
            yield serviceProvider.mqManager.waitForInitialization()
            q = serviceProvider.mqManager.getMyUserQueueName()
            while True:
                try:
                    logger.debug('mqmanager initialized, waiting to be subscribed to user queue: %s', q)
                    yield serviceProvider.mqManager.subscribe(q, self)
                    logger.info('ServerEventTransport connected')
                    break
                except IMQError as e:
                    logger.info('failed to subscribe to user queue: %r', e)
                    if serviceProvider.mqManager.isConnected():
                        break

        self.__connectFuture = self.attachTask(initialize())
        return

    @task
    def waitForConnection(self):
        yield self.__connectFuture

    def onImqMessage(self, message):
        if message.mount == self.__serviceProvider.mqManager.getWebMessageMountName():
            splitMessage = message.message.split(' ', 1)
            if len(splitMessage) == 2:
                messageToken = 'ServerEvent.' + splitMessage[0]
                try:
                    messagePayload = json.loads(splitMessage[1])
                except ValueError as e:
                    logger.error('ServerEventTransport.__processMessage: "%s" %r' % (splitMessage[1], e))
                    return

                if messagePayload == []:
                    messagePayload = dict()
                if not imvu.event.isValidEventInfo(messagePayload):
                    logger.warning('Got invalid ServerEvent %r', message.message)
                else:
                    logger.info('t5de: server event %r payload=%r', splitMessage[0], str(messagePayload)[:800])
                    _t5de_note_event(splitMessage[0], messagePayload)
                    self.__serviceProvider.eventBus.fire(self, messageToken, messagePayload)
            else:
                logger.error('ServerEventTransport.__processMessage: "%s" not in "token payload" format' % message)