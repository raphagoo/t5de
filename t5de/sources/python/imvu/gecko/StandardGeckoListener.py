# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\imvu\gecko\StandardGeckoListener.py
# Compiled at: 2026-12-07 21:13:05
import sys, weakref, imvu.config, imvu.language, imvu.network, imvu.program, imvu.service
from imvu import libzero
from .handlerlist import HandlerList
from imvu.event import filterObjects
from imvu.version import __version__
from imvu.data.uieventmanager import UIEvent
import logging
logger = logging.getLogger('imvu.' + __name__)

class StandardGeckoListener(object):
    imvuCallHandlers = HandlerList()

    def __init__(self, serviceProvider, senderMap={}):
        self.__serviceProvider = serviceProvider
        self.__eventBus = serviceProvider.eventBus
        self.__eventBusCallbacks = {}
        self.__senderMap = senderMap

    @imvuCallHandlers.register
    def __isFirefox(self, context):
        return False

    @imvuCallHandlers.register
    def __isRunningFromSource(self, context):
        return imvu.program.isRunningFromSource()

    @imvuCallHandlers.register
    def __getCopyrightDate(self, context):
        return imvu.version.__build_date__[0]

    @imvuCallHandlers.register
    def __getRestDomain(self, context):
        return imvu.network.getRestDomain()

    @imvuCallHandlers.register
    def __getServiceDomain(self, context):
        return imvu.network.getServiceDomain()

    @imvuCallHandlers.register
    def __eventBusFire(self, context, eventName, eventData):
        if not eventData:
            eventData = {}
        self.__eventBus.fire(context, eventName, eventData)
        return True

    def __senderFromSenderName(self, senderName, eventName):
        sender = self.__serviceProvider.eventBus.ALL_SENDERS
        if senderName != self.__serviceProvider.eventBus.ALL_SENDERS:
            if senderName not in self.__senderMap:
                raise Exception("StandardGeckoListener registering event ('%s') failed: unknown fromSender %r, senderMap %r" % (eventName, senderName, self.__senderMap))
            else:
                sender = self.__senderMap.get(senderName, None)
        if isinstance(sender, weakref.ref):
            sender = sender()
        return sender

    @imvuCallHandlers.register
    def __eventBusRegister(self, context, fromSender, eventName, cbKey):

        def cb(event):
            eventSender = event.sender
            eventName = event.name
            info = event.info
            try:
                info = filterObjects(info)
                if not context.disposed:
                    context.callFunction('(function(cbKey, eventName, info) { if (IMVU.Client.EventBus) { IMVU.Client.EventBus.incomingEvent(cbKey, eventName, info)}})', cbKey, eventName, info)
            except libzero.GeckoEvalError as e:
                if imvu.program.isSourceReloadInProgress():
                    logger.debug("StandardGeckoListener incomingEvent('%s') skipped (ModeManager F5 reload, gecko not ready): %r", eventName, e)
                else:
                    raise
            except Exception as e:
                logger.exception("StandardGeckoListener sending incomingEvent('%s',%r) failed: %r", eventName, info, e.args)
                raise

        self.__eventBusCallbacks.setdefault(cbKey, []).append((fromSender, eventName, cb))
        fromSender = self.__senderFromSenderName(fromSender, eventName)
        if not fromSender:
            return False
        else:
            self.__eventBus.register(fromSender, eventName, cb)
            return True

    @imvuCallHandlers.register
    def __eventBusUnregister(self, context, cbKey):
        l = self.__eventBusCallbacks[cbKey]
        for senderName, eventName, cb in l:
            fromSender = self.__senderFromSenderName(senderName, eventName)
            self.__eventBus.unregister(fromSender, eventName, cb)

        del self.__eventBusCallbacks[cbKey]

    @imvuCallHandlers.register
    def __showWebProfile(self, context, cid):
        self.__serviceProvider.browser.launchUserProfile(cid)

    @imvuCallHandlers.register
    def __showAlertDialog(self, context, title, text, buttons, checkboxConfig=None):
        logger.info('handle_showAlertDialog(): %r %r %r %r', title, text, buttons, checkboxConfig)
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, imvu.dialog.AlertDialog(title, text, buttons, checkboxConfig=checkboxConfig))

    @imvuCallHandlers.register
    def __showConfirmationDialog(self, context, title, text, acceptText=None, cancelText=None):
        logger.info('handle_showConfirmationDialog(): %r %r', title, text)
        if acceptText is not None and cancelText is not None:
            buttons = [{'name': cancelText, 'value': False, 'grey': True}, {'name': acceptText, 'value': True}]
            confirmationDialog = imvu.dialog.ConfirmationDialog(title, text, buttons)
        else:
            confirmationDialog = imvu.dialog.ConfirmationDialog(title, text)
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, confirmationDialog)

    @imvuCallHandlers.register
    def __showYesNoDialog(self, context, title, text):
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, imvu.dialog.OkCancelDialog(title, text))

    @imvuCallHandlers.register
    def __showMaybeMaybeNotDialog(self, context, title, text, buttons):
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, imvu.dialog.AlertDialog(title, text, buttons))

    @imvuCallHandlers.register
    def __showBrowserDialog(self, context, uri, title, w, h):
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, imvu.client.browserDialog.BrowserDialog(self.__serviceProvider, uri, title, w, h))

    @imvuCallHandlers.register
    def __showPulseSpamDialog(self, context):
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, imvu.dialog.PulseSpamDialog())

    @imvuCallHandlers.register
    def __log(self, context, *args):
        argStr = (', ').join(map(unicode, args))
        if not imvu.program.isRunningFromSource():
            argStr = argStr[:500]
        logger.info('(%s) ~ %s', context.uri, argStr)

    @imvuCallHandlers.register
    def __logToStderr(self, context, *args):
        argStr = (', ').join(map(unicode, args))
        print >> sys.stderr, argStr

    @imvuCallHandlers.register
    def __launchNamedUrl(self, context, url, params={}):
        logger.info('launchNamedUrl %r', url)
        self.__serviceProvider.browser.launchNamedUrl(url, params)

    @imvuCallHandlers.register
    def __launchUrl(self, context, url):
        self.__serviceProvider.browser.launchUrl(url)

    @imvuCallHandlers.register
    def __triggerImvuUrl(self, context, url):
        self.__serviceProvider.urlHandler.handleUrl(url)

    @imvuCallHandlers.register
    def __getVersion(self, context):
        return __version__

    @imvuCallHandlers.register
    def __setTranslationLanguage(self, context, language):
        logger.info('Language set to %s.', language)
        self.__serviceProvider.translationTable.setLanguage(language)
        self.__serviceProvider.prefService.setPref('translationLanguage', language)

    @imvuCallHandlers.register
    def __getPref(self, context, name):
        return self.__serviceProvider.prefService.getPref(name)

    @imvuCallHandlers.register
    def __setPref(self, context, name, value):
        return self.__serviceProvider.prefService.setPref(name, value)

    @imvuCallHandlers.register
    def __getLocalStoreValue(self, context, name, default):
        return self.__serviceProvider.localStore.get(name, default)

    @imvuCallHandlers.register
    def __setLocalStoreValue(self, context, name, value):
        self.__serviceProvider.localStore.set(name, value)

    @imvuCallHandlers.register
    def __translate(self, context, text):
        return self.__serviceProvider.translationTable.LS('%s' % (text,))

    @imvuCallHandlers.register
    def __getSupportedLanguages(self, context):
        return imvu.language.getSupportedLanguages(self.__serviceProvider)

    @imvuCallHandlers.register
    def __sendUIEvent(self, context, eventContext, action, params):
        uiEvent = UIEvent(context=eventContext, action=action, params=params)
        self.__eventBus.fire(self, 'RecordUIEvent', {'event': uiEvent})

    @imvuCallHandlers.register
    def __isWindowHidden(self, context):
        return not context.visible or not context.isActive

    @imvuCallHandlers.register
    def __t5deTakeLiveInvite(self, context):
        """Pop a pending live-room invitation.

        Gecko call handlers run on the main thread, which is why the popup is triggered from
        the page instead of from the IMQ callback that receives the invite: creating a gecko
        window off the main thread trips `assertOnMainThread`.
        """
        try:
            module = sys.modules.get('imvu.gateway.ChatGateway')
            if module is None:
                import imvu.gateway.ChatGateway
                module = sys.modules.get('imvu.gateway.ChatGateway')
            if module is None:
                return False
            return module.pop_pending_live_invite()
        except Exception:
            logger.exception('t5de: could not pop the pending live-room invite')
            return False

        return

    def __repr__(self):
        return '<StandardGeckoListener>'