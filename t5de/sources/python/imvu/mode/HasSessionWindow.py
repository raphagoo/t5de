# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\imvu\mode\HasSessionWindow.py
# Compiled at: 2026-12-07 21:13:05
import logging
logger = logging.getLogger('imvu.' + __name__)
from .Mode import Mode
from imvu.task import task, Return
import im.meet, imvu, imvu.opsys, imvu.client, imvu.dialog
from imvu.util import assertInRelease
from imvu.widget.roomwidget import RoomWidget
from imvu.widget.camerawidget import CameraWidget
from main import abuse_report
from imvu.client.avatarmenu import AvatarMenu
from imvu.event import EventSink
from imvu.task.TaskScheduler import Sleep
from imvu.client.hintmanager import HintManager, TwoPartyHint
from imvu.widget.photowidget import PhotoWidget
from imvu.client.htmloverlay import HtmlOverlay
from imvu.task import task, HasTaskConstructor, TaskOwner, activemethod

def abstractProperty():
    return property(fget=lambda self: assertInRelease('Abstract property called'))


class ShopTogetherButtonOverlay(TaskOwner, HasTaskConstructor):

    @task
    def __task_init__(self, serviceProvider, sessionWindow, url):
        TaskOwner.__init__(self, serviceProvider.taskScheduler)
        self.__serviceProvider = serviceProvider
        self.__sessionWindow = sessionWindow
        self.__overlay = yield self.__serviceProvider.create(HtmlOverlay, chromeUrl=url, initialPosX=0, initialPosY=0, sizeX=207, sizeY=70)
        self.__overlay.view.setOverlayAnchorPoint(imvu.gecko.AnchorPoint.MIN, imvu.gecko.AnchorPoint.MAX)
        self.__overlay.view.setWindowAnchorPoint(imvu.gecko.AnchorPoint.MIN, imvu.gecko.AnchorPoint.MAX)
        self.__overlay.view.setOffset(0, -2)

    @property
    def overlay(self):
        return self.__overlay

    def getGeckoContext(self):
        return self.__overlay.gecko

    def getSessionWindow(self):
        return self.__sessionWindow


class HasSessionWindow(EventSink):

    class SessionWindowGeckoListener(object):
        imvuCallHandlers = imvu.gecko.HandlerList()

        def __init__(self, sessionWindow):
            self.sessionWindow = sessionWindow

        @imvuCallHandlers.register
        def __setFocus3DWindow(self, context):
            self.sessionWindow.setFocus3DWindow()

        @imvuCallHandlers.register
        def __isSideView(self, geckoContext):
            return self.isRightSideWindow()

        @imvuCallHandlers.register
        def __getMyAvatarSize(self, geckoContext):
            return self.sessionWindow.getAvatarDownloadSize(self.sessionWindow.myAvatar)

    def __init__(self, serviceProvider, modeManager, userAccount):
        EventSink.__init__(self, serviceProvider.eventBus)
        self.__serviceProvider = serviceProvider
        self.__modeManager = modeManager
        self.__userAccount = userAccount
        self.__cameraWidget = None
        self.__shopTogetherButtonOverlay = None
        self.__shopTogetherInviteButtonOverlay = None
        self.__roomWidget = None
        self.__sceneWindows = []
        self.__hintManager = None
        self.__hint = None
        self.__avatarWindowBindId = None
        self.__avatarWindowBindSession = None
        return

    sessionWindow = abstractProperty()
    session = abstractProperty()

    def isChatMode(self):
        return not self.session.isLocalChat() and (self.session.isRoomSession() or self.session.numParticipants() > 1)

    def _createSessionWindow(self, **kw):
        imvu.memory.log('Before SceneWindow')
        sw = self.__serviceProvider.invoke(imvu.client.scenewindow.SceneWindow, parentHwnd=self.__serviceProvider.containerWindowFactory(None, 'temp'))
        if not self.__sceneWindows:
            self.__serviceProvider.register(sceneWindow=sw)
        self.__sceneWindows.append(sw)
        imvu.memory.log('After SceneWindow')
        return self.__serviceProvider.create(imvu.client.sessionwindow.SessionWindow, sceneWindow=sw, **kw)

    def _registerStandardEventListeners(self, sessionWindow):
        self.__serviceProvider.eventBus.register(sessionWindow, 'SessionWindow.TryProduct', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow, 'SessionWindow.RecommendProduct', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow, 'SessionWindow.PurchaseProduct', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow, 'SessionWindow.GiftProduct', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow, 'SessionWindow.ReceivedMessage', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow.getSession(), 'ParticipantJoined', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow.getSession(), 'ParticipantLeft', self.startTabFlashing)
        self.__serviceProvider.eventBus.register(sessionWindow, 'Closed', self.__handleWindowClosed)
        self.__serviceProvider.eventBus.register(sessionWindow.getSession().innerSession, 'ChatConnectFailed', self.__handleChatConnectFailed)

    def __handleChatConnectFailed(self, event):
        self.attachTask(self.__handleChatConnectFailedTask())

    def _handleProductUseFailed(self, event):
        self.sessionWindow.showUnusableProductMessage(event)

    @task
    def __handleChatConnectFailedTask(self):
        try:
            from imvu.gateway.ChatGateway import is_audience_room
            session = self.sessionWindow.getSession()
            instanceId = session.getRoomInstanceId() if hasattr(session, 'getRoomInstanceId') else None
            if is_audience_room(instanceId):
                logger.info('t5de: audience room %r has no chat - suppressing teardown', instanceId)
                yield Return(None)
        except Exception:
            logger.exception('t5de: audience-room check failed')

        self.__serviceProvider.dialogManager.showModal(self.window, imvu.dialog.AlertDialog(self.__serviceProvider.translationTable.LS('Sorry!'), self.__serviceProvider.translationTable.LS('We are experiencing problems at this time getting you into the room. Please wait a few minutes and try again. Thank you for your patience.')))
        self.__modeManager.closeMode(self.modeId)
        return

    def __handleWindowClosed(self, event):
        self.__modeManager.closeMode(self.modeId)

    __avatarMenu = None
    __avatarMenuFuture = None

    def enableHintManager(self):
        if self.__userAccount.getImvuConfigClientString('client.RENEW_Coop') == 'active':
            self.__hint = TwoPartyHint(self)
            self.__hintManager = HintManager({None: [self.__hint]}, 15, self.__serviceProvider, self.__modeManager, self.__userAccount)
            self.registerEventListener(self.sessionWindow, 'DoNotShow', self.__onDoNotShowHintEvent)
            self.registerEventListener(self.sessionWindow, 'PlayedCoopAction', self.__onPlayedTwoPartyAction)
        return

    @property
    def hintManager(self):
        return self.__hintManager

    @property
    def serviceProvider(self):
        return self.__serviceProvider

    def __onDoNotShowHintEvent(self, event):
        val = 1 if event.info['checked'] else 0
        self.serviceProvider.localStore.setForUser(self.__userAccount.getUserId(), 'hide_coop_animation_hint', val)

    def __onPlayedTwoPartyAction(self, event):
        pitcherId = event.info['pitcher']
        catcherId = event.info['catcher']
        actionInfo = event.info['action']
        if 'name' in actionInfo and self.__userAccount.isNewUser() and catcherId == self.__userAccount.getUserId() and self.__serviceProvider.localStore.getForUser(self.__userAccount.getUserId(), 'hide_coop_animation_hint', 0) == 0:
            pyPitcher = self.sessionWindow.pyAvForUserId(userId=pitcherId)
            args = {'pitcher': pyPitcher, 'action': actionInfo}
            self.__hintManager.showNow(TwoPartyHint, args=args)

    def getAvatarMenu(self):
        return self.__avatarMenu

    def enableAvatarMenu(self, avatarMenuFactory=AvatarMenu):
        self.__avatarMenuFactory = avatarMenuFactory
        self.__serviceProvider.eventBus.register(self.sessionWindow, 'ClickedOnAvatar', self.__onAvatarClick)
        self.__serviceProvider.eventBus.register(self.sessionWindow.sceneViewer, 'LeftClickOnBackground', self.__hideAvatarMenu)
        self.__serviceProvider.eventBus.register(self.sessionWindow, 'DraggedCamera', self.__hideAvatarMenu)
        self.__serviceProvider.eventBus.register(self.sessionWindow, 'AvatarClothingChanged', self.__updateAvatarMenuTriggers)

    def __onAvatarClick(self, event):
        logger.info('onAvatarClick event: %r', event)
        pos = event.info['pos']
        userId = event.info['userId']
        sessionWindow = self.sessionWindow

        @task
        def createAvatarMenu():
            self.__avatarMenu = yield self.__serviceProvider.create(self.__avatarMenuFactory)
            self.registerEventListener(self.__avatarMenu, 'TriggeredSoloAction', self.__onTriggerSoloAction)
            self.registerEventListener(self.__avatarMenu, 'TriggeredCoopAction', self.__onTriggerTwoPartyAction)
            self.registerEventListener(self.__avatarMenu, 'TriggeredActionWord', self.__onTriggerActionWord)

        if self.__avatarMenuFuture is None:
            self.__avatarMenuFuture = self.attachTask(createAvatarMenu())
        if self.__userAccount.getImvuConfigClientString('client.RENEW_Coop') == 'active':
            pyAv = sessionWindow.pyAvForUserId(userId)
            if pyAv:
                if not pyAv.avatarModel.hasTwoPartyPref(self.__userAccount.getUserId()):
                    self.sessionWindow.retrieveTwoPartyActionPrefs(pyAv)

        @task
        def showMenu():
            yield self.__avatarMenuFuture
            pyAv = sessionWindow.pyAvForUserId(userId)
            if not pyAv:
                return
            showBoot = self.session.isRoomSession() and self.session.canBoot(self.__userAccount.getUserId(), userId)
            prefs = pyAv.avatarModel.getTwoPartyPref(self.__userAccount.getUserId())
            self.__avatarMenu.show(pos, userId, pyAv.nameTagColor, pyAv.stateAsProducts(), self.session.isRoomSession() and self.session.isOwner(userId), self.session.isRoomSession() and self.session.isLieutenant(userId), showBoot, prefs)

        self.attachTask(showMenu())
        return

    def __hideAvatarMenu(self, event):
        if self.__avatarMenu:
            self.__avatarMenu.hideIfNotDocked()

    def __triggeredActionPermitted(self, actionInfo):
        if actionInfo.get('targetUserId') and not self.sessionWindow.pyAvForUserId(int(actionInfo['targetUserId'])):
            return False
        if actionInfo.get('requiresFriend') and not self.__userAccount.getBuddyState().isUserFriend(int(actionInfo['targetUserId'])):
            self.sessionWindow.sceneViewer.newFireAndForgetMessage('Avatar must add you as a friend for this action.', 150)
            return False
        if actionInfo.get('requiresAP'):
            if not self.__userAccount.hasAccessPass():
                self.__serviceProvider.browser.launchNamedUrl('accesspass')
                return False
            if actionInfo.get('targetUserId') and not self.sessionWindow.pyAvForUserId(int(actionInfo['targetUserId'])).hasAccessPass():
                self.sessionWindow.sceneViewer.newFireAndForgetMessage('Other avatar must also have an Access Pass for this action.', 150)
                return False
        elif actionInfo.get('requiresVIP') and not self.__userAccount.hasVIPPass():
            result = self.__serviceProvider.dialogManager.showModal(self.window, imvu.dialog.VipActionUpsellDialog())
            if result:
                self.__serviceProvider.browser.launchNamedUrl('vippass')
            return False
        return True

    @property
    def __pilotUserId(self):
        return self.__userAccount.getUserId()

    def __onTriggerSoloAction(self, event):
        eventInfo = event.info
        if self.__triggeredActionPermitted(event.info):
            if eventInfo.get('pitcherActionUrl'):
                message = '*msg PersonalGestureAction:%s 2 %s 2 %s' % (
                 eventInfo['pitcherAction'],
                 self.__pilotUserId,
                 self.__pilotUserId)
                self.sendImMessage(message)
            else:
                self.sendImMessage(eventInfo['pitcherAction'])
                if eventInfo.get('oldAction'):
                    self.__fireSoloAnimationEvent(eventInfo['oldAction'])

    def __fireSoloAnimationEvent(self, action):
        self.__serviceProvider.eventBus.fire(self, 'SessionWindow.SoloAnimation', {'action': action})
        self.__userAccount.recordFact('Solo Animation', {'action': action})

    def __onTriggerTwoPartyAction(self, event):
        eventInfo = event.info
        if self.__triggeredActionPermitted(eventInfo):
            message = '*msg TwoPartyAction:%s 2 %s 2 %s' % (
             eventInfo['pitcherAction'],
             self.__pilotUserId,
             int(eventInfo['targetUserId']))
            self.sendImMessage(message)

    def __onTriggerActionWord(self, event):
        self.sessionWindow.notifyChatMessage('*imvu:trigger %s' % (event.info['actionName'],))

    def __updateAvatarMenuTriggers(self, event):
        if self.__avatarMenu:
            self.__avatarMenu.updateTriggers(event.info['userId'], event.info['products'])

    def addChatTool(self, container):
        self.addTool(self.__serviceProvider.create(imvu.tool.ChatTool, parentWindow=container, parentInputEventHandler=self))

    def createRoomWidget(self, title, widgetNames=[], roomInstanceId='', roomInfo={}, activateTab=None, show=True):
        logger.info('HasSessionWindow.createRoomWidget(): %r' % (widgetNames,))

        @task
        def __createRoomWidget():
            self.__roomWidget = yield self.__serviceProvider.create(RoomWidget, title=title, roomInstanceId=roomInstanceId, roomInfo=roomInfo, tabState={'widget_names': list(widgetNames), 'activate_tab': activateTab, 
               'show': show})
            self.sessionWindow.addHtmlOverlay(self.__roomWidget)
            self.showRoomWidget(show)

        self.attachTask(__createRoomWidget())

    def createShopTogetherButtonOverlay(self):

        @task
        def __createShopTogetherButtonOverlay():
            self.__shopTogetherButtonOverlay = yield self.__serviceProvider.create(ShopTogetherButtonOverlay, sessionWindow=self, url='chrome://imvu/content/shop_together_html_overlay/index.html')
            self.sessionWindow.addHtmlOverlay(self.__shopTogetherButtonOverlay)

        self.attachTask(__createShopTogetherButtonOverlay())

    def createShopTogetherInviteButtonOverlay(self):

        @task
        def __createShopTogetherInviteButtonOverlay():
            self.__shopTogetherInviteButtonOverlay = yield self.__serviceProvider.create(ShopTogetherButtonOverlay, sessionWindow=self, url='chrome://imvu/content/shop_together_invite_html_overlay/index.html')
            self.sessionWindow.addHtmlOverlay(self.__shopTogetherInviteButtonOverlay)

        logger.info('qqq attaching task')
        self.attachTask(__createShopTogetherInviteButtonOverlay())

    def getRoomWidget(self):
        return self.__roomWidget

    def showRoomWidget(self, show):
        if self.__roomWidget:
            self.__roomWidget.show(show)

    def reload(self):
        if self.__roomWidget:
            self.attachTask(self.__reload())

    @task
    def __reload(self):
        yield self.__roomWidget.reload()

    @task
    def __createCameraWidget(self):
        self.__cameraWidget = yield self.__serviceProvider.create(CameraWidget)
        self.sessionWindow.addHtmlOverlay(self.__cameraWidget)
        yield Return(self.__cameraWidget)

    def createCameraWidget(self, event={}):
        self.attachTask(self.__createCameraWidget())

    def getCameraWidget(self):
        return self.__cameraWidget

    def getShopTogetherButtonOverlay(self):
        return self.__shopTogetherButtonOverlay

    def getShopTogetherInviteButtonOverlay(self):
        return self.__shopTogetherInviteButtonOverlay

    def getDelegateInputHandlers(self):
        result = [
         self.sessionWindow]
        if self.activeTool:
            result.insert(0, self.activeTool)
        return result

    @property
    def nameBarHeight(self):
        showingAvatarLabel = self.sessionWindow.showingAvatarNameLabels
        if not showingAvatarLabel:
            return self.NAME_BAR_HEIGHT
        return 0

    def showWindowMessage(self, messageText, sess=None, timeout=10, callback=None):
        return self.sessionWindow.messageShow(messageText, 30 * timeout)

    def hideWindowMessage(self, id):
        return self.sessionWindow.messageClose(id)

    def isTakingPhoto(self):
        return self.sessionWindow.isTakingPhoto()

    @property
    def modeManager(self):
        return self.__modeManager

    @property
    def defaultPhotoViewport(self):
        return 'Portrait'

    def bindAvatarWindow(self, id, sessionWindow):
        self.__avatarWindowBindId = id
        self.__avatarWindowBindSession = sessionWindow
        sessionWindow.sceneViewer.setFocusHandler(imvu.gecko.FocusHandler())
        self.getGeckoWindow().callFunction('IMVU.Client.bindAvatarWindow', id, sessionWindow.sceneViewer.getRenderedWindow().view, self.getGeckoWindow().getWindow().hwnd)

    def rebindAvatarWindow(self):
        if self.__avatarWindowBindId is not None and self.__avatarWindowBindSession is not None:
            self.bindAvatarWindow(self.__avatarWindowBindId, self.__avatarWindowBindSession)
        return

    def checkSessionAndReportAbuse(self, cid):
        logger.info('check session and report abuse on user %r', cid)
        self.__userAccount.recordFact('Report Abuse', {})
        self.attachTask(self.__serviceProvider.invoke(abuse_report.checkSessionAndReportAbuse, otherId=cid, postAbuseReportFn=self.__serviceProvider.network.post_multipart, parentWindow=self.window))

    @task
    def allowsAccessPassPlus(self):
        allowsApp = yield self.sessionWindow.allowsAccessPassPlus()
        yield Return(allowsApp)

    @property
    def sceneWindow(self):
        return self.sessionWindow.sceneWindow

    def urlShowMode(self, queryDict):
        if 'tool' in queryDict:
            if queryDict['tool'][0] == 'photo':
                self.sessionWindow.takePhoto(self.defaultPhotoViewport, photoWidgetFactory=PhotoWidget, mode=self, photoReviewFactory=imvu.dialog.PhotoUploadDialog)