# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: imvu\mode\ChatRoomsMode.pyo
# Compiled at: 2026-04-09 03:06:21
from imvu.task import task, Return, ActiveObject, activemethod
from .ModeWithAd import ModeWithAd
from imvu.imq.MQManager import MQListener
from imvu.translation import LString
import logging, imvu.gecko
from imvu.gecko.handlerlist import HandlerList
from imvu.event import EventBus
from imvu.client.hintmanager import HintManager, GeckoHint
from imvu.util import dpi
logger = logging.getLogger('imvu.' + __name__)

T5DE_HANDLER_FAILURES = {}


def t5de_safe_handler(default=None, disableAfter=5):
    """Keep a patch handler from taking the client down.

    These handlers run as imvu.call callbacks, and Python exceptions there have already
    killed the app twice (a NameError inside our own code). A failure is logged and answered
    with a neutral value; after `disableAfter` failures the handler short-circuits so a broken
    feature cannot spam the log or the event loop.
    """

    def decorate(fn):
        def handler(self, context, *args, **kwargs):
            name = fn.__name__
            if T5DE_HANDLER_FAILURES.get(name, 0) >= disableAfter:
                return default
            try:
                return fn(self, context, *args, **kwargs)
            except Exception:
                T5DE_HANDLER_FAILURES[name] = T5DE_HANDLER_FAILURES.get(name, 0) + 1
                logger.exception('t5de: handler %r failed (%d time(s))', name,
                                 T5DE_HANDLER_FAILURES[name])
                if T5DE_HANDLER_FAILURES[name] >= disableAfter:
                    logger.error('t5de: handler %r disabled after %d failures', name,
                                 T5DE_HANDLER_FAILURES[name])
                return default

        handler.__name__ = fn.__name__
        return handler

    return decorate


def room_occupancy_queue_name(roomId):
    return 'room_occupancy/%s' % str(roomId)


def room_occupancy_mount_name():
    return 'occupants'


class ChatRoomsMode(ModeWithAd, ActiveObject):
    SHOW_TIME_INTERVAL_SEC = 0

    @property
    def modeId(self):
        return ChatRoomsMode.modeIdStatic()

    @staticmethod
    def modeIdStatic(**kwargs):
        return 'chatRooms'

    modeInterstitialName = 'chatrooms'

    @property
    def title(self):
        return self.__serviceProvider.translationTable.LS('Chat Rooms')

    @property
    def toolTip(self):
        return self.__serviceProvider.translationTable.LS('Chat Rooms')

    @property
    def serviceProvider(self):
        return self.__serviceProvider

    @property
    def hints(self):
        return self.__hints

    @property
    def hintManager(self):
        return self.__hintManager

    @task
    def __task_init__(self, serviceProvider, userAccount, modeManager, parentWindow):
        ActiveObject.__init__(self, serviceProvider.taskScheduler)
        self.__serviceProvider = serviceProvider
        self.__userAccount = userAccount
        self.__modeManager = modeManager
        self.__parentWindow = parentWindow
        self.url = self.getIndexPage()
        self.__listeners = {}
        self.__tileCounts = {}
        self.__hintInitialDesiredPositionX = 0.0
        self.__hintInitialDesiredPositionY = 0.0
        yield serviceProvider.invoke(super(ChatRoomsMode, self).__task_init__, parentWindow=parentWindow, url=self.url, adReloadEventName='ChatRoomsMode.ReloadAd', adSpaceName='chatrooms', newContentHandler=self.__allowDocumentLoad, extraGeckoListeners=[
         self.__serviceProvider.create(imvu.client.hintmanager.HintGeckoListener)])
        self.__hints = [
         FeaturedRoomProductHint(self)]
        self.__hintManager = HintManager({self.modeId: self.hints}, ChatRoomsMode.SHOW_TIME_INTERVAL_SEC, self.__serviceProvider, self.__modeManager, self.__userAccount)
        serviceProvider.eventBus.register(EventBus.ALL_SENDERS, 'TabBar.TabActivated', self.__onTabActivated)
        try:
            import thread
            from imvu.gateway.ChatGateway import fetch_live_rooms
            thread.start_new_thread(fetch_live_rooms, ())
            logger.info('t5de: prefetching live rooms for the room list')
        except Exception:
            logger.exception('t5de: live room prefetch failed')

    def getIndexPage(self):
        return 'chrome://imvu/content/chat_rooms/index.html'

    @property
    def hintInitialPositionX(self):
        return self.__hintInitialDesiredPositionX

    @property
    def hintInitialPositionY(self):
        return self.__hintInitialDesiredPositionY

    @property
    def subscribedRooms(self):
        return self.__listeners.keys()

    def shouldShowAd(self, userAccount):
        return userAccount.showClientAds()

    def __allowDocumentLoad(self, uri):
        if uri == 'http://vip_pass/':
            self.__serviceProvider.dialogFactory.showVipInfo(self.__serviceProvider, self.__parentWindow)
        else:
            self.__serviceProvider.browser.launchUrl(uri)
        return False

    def __updateParticipantCount(self, state, roomId):
        if not self.getGeckoWindow().disposed:
            num_occupants = len(state)
            messageToken = 'IMQEvent.RoomOccupancyUpdateEvent'
            self.getGeckoWindow().getWindow().callFunction('(function(x, y) updateRoomOccupancy(x, y))', (roomId, num_occupants))

    def __updateLiveRoomCount(self, roomId, count, capacity=None):
        """Push the hangout scene occupancy for one live-room tile."""
        try:
            if self.getGeckoWindow().disposed:
                return
            key = str(roomId)
            if self.__tileCounts.get(key) == (count, capacity):
                return
            self.__tileCounts[key] = (count, capacity)
            window = self.getGeckoWindow().getWindow()
            if capacity:
                # the page's global updateRoomOccupancy takes exactly two arguments, so the
                # maximum is pushed through the helper first and the count repaints after it
                window.callFunction('(function(x, z) { if (window.t5deSetTileCapacity) '
                                    't5deSetTileCapacity(x, z); })', (roomId, capacity))
            window.callFunction('(function(x, y) updateRoomOccupancy(x, y))', (roomId, count))
            logger.info('t5de: tile occupancy %r -> %r (capacity=%r)', roomId, count, capacity)
        except Exception:
            logger.exception('t5de: tile occupancy update failed for %r', roomId)

    def __subUnsubToIMQOccupancy(self, subs, unsubs):
        from imvu.gateway.ChatGateway import get_live_room_hangout
        subscriptions = []
        for roomId in subs:
            live = get_live_room_hangout(roomId)
            if live:
                # live rooms have no chat: their counters live on the hangout state mount
                listener = LiveRoomOccupancyListener(roomId, live.get('stateMount'), self.__updateLiveRoomCount)
                q = live['queue']
            else:
                listener = RoomOccupancyListener(roomId, self.__updateParticipantCount)
                q = room_occupancy_queue_name(roomId)
            self.__listeners[roomId] = (listener, q)
            subscriptions.append({'listener': listener, 'queue': q})

        unsubscriptions = []
        for roomId in unsubs:
            entry = self.__listeners.get(roomId)
            if not entry:
                continue
            listener, q = entry
            unsubscriptions.append({'listener': listener, 'queue': q})
            del self.__listeners[roomId]
            self.__tileCounts.pop(str(roomId), None)

        self.__serviceProvider.mqManager.subUnsub(subscriptions, unsubscriptions)

    def setIsActiveMode(self, active):
        super(ChatRoomsMode, self).setIsActiveMode(active)
        if active:
            self.getGeckoWindow().getWindow().callFunction('(function() modeActivate())', ())
            self.__serviceProvider.eventBus.fire(self, 'onActivateChatMode')
            # Leaving and reopening the tab must not resurrect the rosters cached earlier in
            # the session: mark them stale so the next room card walks the room again.
            try:
                from imvu.gateway.ChatGateway import mark_room_occupants_stale
                stale = mark_room_occupants_stale()
                logger.info('t5de: %d cached room roster(s) marked stale on tab activation', stale)
            except Exception:
                logger.exception('t5de: could not mark room rosters stale')
        else:
            self.__subUnsubToIMQOccupancy([], set(self.__listeners.keys()))

    @task
    def close(self):
        self.__subUnsubToIMQOccupancy([], set(self.__listeners.keys()))
        yield Return((yield super(ChatRoomsMode, self).close()))

    imvuCallHandlers = imvu.gecko.HandlerList()

    @imvuCallHandlers.register
    @t5de_safe_handler(default=None)
    def handle_t5deRoomOccupants(self, context, instanceId=None):
        """Roster for one live room: answer from the cache, refresh in the background."""
        from imvu.gateway.ChatGateway import (get_fresh_room_occupants,
                                              get_room_occupants_cached,
                                              refresh_room_occupants_async,
                                              )
        if not instanceId:
            return []
        fresh = get_fresh_room_occupants(instanceId)
        if fresh is not None:
            return fresh
        refresh_room_occupants_async(instanceId)
        # A stale roster beats a blank one; None means "never walked, ask again after the refresh"
        return get_room_occupants_cached(instanceId)

    @imvuCallHandlers.register
    @t5de_safe_handler(default=0)
    def handle_t5deReloadLiveExtras(self, context, instanceIds=None):
        """Drop the cached presenter documents for these rooms before a fresh render.

        The interface calls this when the user explicitly reloads the list: tiles must show the
        presenters' *current* pictures, not the ones cached when the tile first appeared.
        """
        from imvu.gateway.ChatGateway import refresh_user_docs
        if not isinstance(instanceIds, (list, tuple)):
            return 0
        return refresh_user_docs(list(instanceIds)[:40])

    @t5de_safe_handler(default={})
    def handle_t5deLiveRoomDetails(self, context, instanceIds=None):
        """Presenter faces, friend counts and favourite state for the live tiles."""
        from imvu.gateway.ChatGateway import live_room_details
        if not isinstance(instanceIds, (list, tuple)):
            return {}
        return live_room_details(list(instanceIds)[:40])

    @imvuCallHandlers.register
    @t5de_safe_handler(default=None)
    def handle_t5deToggleFavorite(self, context, instanceId=None):
        from imvu.gateway.ChatGateway import toggle_favorite
        if not instanceId:
            return None
        return toggle_favorite(instanceId)

    @imvuCallHandlers.register
    @t5de_safe_handler(default={})
    def handle_t5deLiveRooms(self, context, listName='explore', roomType='live', filters=None):
        from imvu.gateway.ChatGateway import get_room_list_cached, fetch_room_list, is_visited, is_favorite
        if not hasattr(filters, 'get'):
            filters = {}
        cached = get_room_list_cached(listName, roomType, filters)
        if cached is None:
            # never block the UI thread: kick off a fetch and tell the UI we are loading
            try:
                import thread
                logger.info('t5de: live rooms fetch for %r/%r filters=%r', listName, roomType, filters)
                thread.start_new_thread(fetch_room_list, (listName, roomType, filters))
            except Exception:
                logger.exception('t5de: could not start room_list fetch')
            return None
        rooms = cached
        out = []
        for entry in rooms:
            d = entry.get('data') or {}
            # normal rooms already come from IMVU's legacy list; only add the live ones
            if not d.get('supports_audience'):
                continue
            cid = d.get('customers_id')
            rid = d.get('customers_room_id')
            inst = d.get('room_instance_id') or ('%s-%s' % (cid, rid))
            out.append({'id': inst,
                        'instanceId': inst,
                        'room_instance_id': inst,
                        'name': d.get('name') or '',
                        'image_url': d.get('image_url'),
                        'customers_id': cid,
                        'customers_room_id': rid,
                        'customers_name': d.get('customers_name') or '',
                        'owner': d.get('customers_name') or '',
                        'num_participants': d.get('num_participants') or 0,
                        'max_users': d.get('capacity') or d.get('max_users') or 10,
                        'description': d.get('description') or '',
                        'language': d.get('language') or 'en',
                        'rating': d.get('rating') or 0,
                        'is_ap': d.get('is_ap') or 0,
                        'is_vip': d.get('is_vip') or 0,
                        'is_age_verified_only': d.get('is_age_verified') or 0,
                        'is_visited': is_visited(inst),
                        'is_favorite': 1 if is_favorite(inst) else 0,
                        'supports_audience': d.get('supports_audience'),
                        'live': True})
        logger.info('t5de: returning %d live rooms for list %r/%r', len(out), listName, roomType)
        return out

    @activemethod
    def __replaceSubscriptions(self, subs):
        current = set(self.__listeners.keys())
        desired = set(subs)
        newSubs = desired - current
        unsubs = current - desired
        self.__subUnsubToIMQOccupancy(newSubs, unsubs)
        yield Return(None)
        return

    @imvuCallHandlers.register
    def __setInitialDesiredPositionOffset(self, context, x, y):
        self.__hintInitialDesiredPositionX = x
        self.__hintInitialDesiredPositionY = y

    @imvuCallHandlers.register
    def handle_clobberRoomOccupancySubscriptions(self, context, subs):
        self.__replaceSubscriptions(subs)

    def handle_showManageRoomCard(self, context, dialoginfo={}):
        return self.__serviceProvider.dialogManager.showModal(context.parentWindow, ManageRoomCard(self.__serviceProvider, self.__userAccount, self.__modeManager, dialoginfo))

    def handle_shouldShowNewChatModeRevertToaster(self, context):
        if not self.__userAccount.shouldShowNewChatModeRevertToaster():
            return False
        else:
            dismissed = self.__serviceProvider.localStore.get('new_chat_mode_revert_toaster_dismissed', 0)
            if dismissed == 0:
                return True
            return False

    def handle_dismissNewChatModeRevertToaster(self, context):
        self.__serviceProvider.localStore.set('new_chat_mode_revert_toaster_dismissed', 1)

    def handle_isMarried(self, context):
        return self.__userAccount.isMarried()

    def handle_isVip(self, context):
        return self.__userAccount.hasVIPPass()

    def handle_isAdmin(self, context):
        return self.__userAccount.isAdmin()

    def isFeaturedRoomsMode(self):
        return False

    def shouldRepositionHint(self):
        isVip = self.__userAccount.hasVIPPass()
        isApNotTeen = self.__userAccount.hasAccessPass() and not self.__userAccount.isTeen()
        if isVip or isApNotTeen:
            return True
        return False

    @imvuCallHandlers.register
    def __isFeaturedRoomsMode(self, context):
        return self.isFeaturedRoomsMode()

    @imvuCallHandlers.register
    def __getChatRoomsModeAdSpaceUrl(self, context):
        return (
         'http://www.imvu.com/ad-space.php?cid=%r&adspace=chatrooms' % self.__userAccount.getUserId(),)

    @imvuCallHandlers.register
    def __getSharedRooms(self, context):
        return self.__userAccount.sharedRoomDataSource().getEnterableRooms()

    @imvuCallHandlers.register
    def __gotoSharedRoomsPage(self, context):
        self.__serviceProvider.browser.launchNamedUrl('shared_rooms')

    @imvuCallHandlers.register
    def __getThemedRoomsUri(self, context):
        return self.__userAccount.getThemedRoomsUri()

    @imvuCallHandlers.register
    def __getThemedRoomsViewUri(self, context):
        return self.__userAccount.getThemedRoomsViewUri()

    @imvuCallHandlers.register
    def __toggleHint(self, context, show):
        if show:
            return self.__hintManager.showNow(FeaturedRoomProductHint)
        else:
            return self.__hintManager.hideCurrentHint(True)

    def handle_shouldRefreshRoomOccupanyOnEveryHover(self, context):
        return self.__userAccount.shouldRefreshRoomOccupanyOnEveryHover()

    def __onTabActivated(self, event):
        if not event.info['active']:
            return
        if event.info['id'] == self.modeId:
            self.__hintManager.showNow(FeaturedRoomProductHint)


class RoomOccupancyListener(MQListener):

    def __init__(self, roomId, callback):
        self.__callback = callback
        self.__roomId = roomId

    def onStateChange(self, message, state, delta):
        if message.mount == 'occupants':
            self.__callback(state, self.__roomId)

    def onCreateMount(self, message, state):
        if message.mount == 'occupants':
            self.__callback(state, self.__roomId)


def t5de_live_occupancy(state):
    """(count, capacity) for a live room, from its hangout state mount.

    A live room publishes two counters - the stage (`scene.*`) and the audience
    (`audience.*`). The tile shows the room as a whole: using the scene count alone made a
    full room look half empty. Either side may be missing; bad values are ignored.
    """
    if not hasattr(state, 'get'):
        return (None, None)

    def value(key):
        try:
            raw = state.get(key)
            return int(raw) if raw not in (None, '') else None
        except (TypeError, ValueError):
            return None

    scene = value('scene.occupancy')
    audience = value('audience.occupancy')
    sceneCap = value('scene.capacity')
    audienceCap = value('audience.capacity')
    # The room's fill level is the audience side: capacity bounds the viewers while the
    # stage is counted separately (7 on stage + 6 viewers = a room showing 6/10). Summing
    # them produced '13/10' for exactly that room.
    if audience is not None:
        return (audience, audienceCap if audienceCap is not None else sceneCap)
    if scene is not None:
        return (scene, sceneCap)
    return (None, None)


class LiveRoomOccupancyListener(MQListener):
    """Live rooms publish scene/audience counters on the hangout state mount.

    The classic room_occupancy/<instance> queue is chat-based and stays silent for a
    room that has no chat, which is why live tiles used to read "0 occupants" even
    though the room card (a REST roster) showed people. The hangout state mount
    carries {"scene.occupancy": "4", "scene.capacity": "10", ...}.
    """

    def __init__(self, roomId, stateMount, callback):
        self.__roomId = roomId
        self.__stateMount = stateMount or 'hangout_state_mount'
        self.__callback = callback
        self.__logged = False

    def __repr__(self):
        return '<t5de live occupancy %r>' % (self.__roomId,)

    def __handleMount(self, message, state):
        try:
            mount = getattr(message, 'mount', None)
            if mount != self.__stateMount:
                return
            if not hasattr(state, 'get'):
                return
            # stage + audience, and the capacity that goes with them
            count, capacity = t5de_live_occupancy(state)
            if count is None:
                return
            if not self.__logged:
                self.__logged = True
                logger.info('t5de: live occupancy mount %r scene=%r/%r audience=%r/%r -> shown %r/%r',
                            mount, state.get('scene.occupancy'), state.get('scene.capacity'),
                            state.get('audience.occupancy'), state.get('audience.capacity'),
                            count, capacity)
            self.__callback(self.__roomId, count, capacity)
        except Exception:
            logger.exception('t5de: live occupancy parse failed for %r', self.__roomId)

    def onCreateMount(self, message, state):
        self.__handleMount(message, state)

    def onStateChange(self, message, state, delta):
        self.__handleMount(message, state)


class ManageRoomCard(object):
    imvuCallHandlers = HandlerList()
    uri = 'chrome://imvu/content/dialogs/manage_room_card/index.html'
    title = LString('Manage Room Card - IMVU')
    defaultResult = False
    geckoListeners = []

    def __init__(self, serviceProvider, userAccount, modeManager, dialoginfo={}):
        _, windowHeight = modeManager.topLevelWindow.containerWindow.getClientSize()
        self.size = (608, min(706, windowHeight))
        self.dialogInfo = dialoginfo
        self.__userAccount = userAccount
        self.geckoListeners = [imvu.gecko.UserGeckoListener(serviceProvider, userAccount), self]
        self.serviceProvider = serviceProvider

    @imvuCallHandlers.register
    def __getSharedRooms(self, context):
        return self.__userAccount.sharedRoomDataSource().getEnterableRooms()

    @imvuCallHandlers.register
    def __getDpiScaleFactor(self, context):
        return dpi.dpiScaleFactor(self.serviceProvider)

    @imvuCallHandlers.register
    def shouldShowRoomBundleLink(self, context):
        return self.__userAccount.isCreator() and self.__userAccount.shouldShowRoomBundleLink()


class FeaturedRoomProductHint(GeckoHint):
    name = 'ChatRooms:FeaturedRoomLink'

    def __init__(self, progression):
        super(FeaturedRoomProductHint, self).__init__(progression)
        self.progression = progression
        self.__geckoWindow = progression.getGeckoWindow()
        self.serviceProvider.eventBus.fire(self, 'ChatRoomSearch.initialNumOnFilter')

    def getHintPositionListener(self, hintName):
        if hintName == FeaturedRoomProductHint.name:
            return self.desiredPosition()

    def showId(self):
        return 1

    def canShow(self, tool=None):
        return not self.hintManager.wasHintExplicitlyDismissed(self)

    def desiredPosition(self):
        if self.progression.shouldRepositionHint():
            posY = 338 + self.progression.hintInitialPositionY
            return (
             True, 210, posY)
        posY = 278 + self.progression.hintInitialPositionY
        return (
         True, 210, posY)

    @task
    def show(self):
        if not self.canShow():
            yield Return(False)
        showed = self.showInGecko(self.progression.getGeckoWindow(), self.serviceProvider.translationTable.LS('Meet people, chat & make friends in these specially selected rooms'), 'left', 'top', 'chatRooms')
        if showed:
            self.hintManager.setHintShown(self)
            yield Return(True)
        else:
            yield Return(False)
