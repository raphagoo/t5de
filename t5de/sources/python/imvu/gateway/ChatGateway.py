# uncompyle6 version 3.5.0
# Python bytecode 2.7 (62211)
# Decompiled from: Python 2.7.18 (v2.7.18:8d21aa21f2, Apr 20 2020, 13:25:05) [MSC v.1500 64 bit (AMD64)]
# Embedded file name: D:\a\t5de\t5de\library\imvu\gateway\ChatGateway.py
# Compiled at: 2026-12-07 21:13:05
from __future__ import absolute_import
import xmlrpclib, logging, os, pickle, re, time, time as _time
logger = logging.getLogger('imvu.' + __name__)
from imvu.version import __version__
from imvu.task import threadtask
import imvu.gateway
from . import XmlrpcGateway
from imvu.util import assertInRelease
from imvu.http import retryOnPow

_CHAT_ID_CACHE = {}
_AUDIENCE_ROOMS = set()
_LIVE = {'auth': None, 'network': None, 'rooms': {}, 'scene': {}, 'currentRoom': None, 
   'lists': None, 
   'fetching': None, 'roomDocs': {}, 'occupants': {}, 'liveRooms': None, 
   'store': None}

def _t5de_hidden(text):
    """What a log line may say about a private message: its length, never its text."""
    try:
        return '<%d chars hidden>' % len(text)
    except Exception:
        return '<hidden>'


def live_state(instanceId=None):
    """Per-room live state. No instance means 'the room entered last'."""
    instance = instanceId if instanceId is not None else _LIVE.get('currentRoom')
    key = str(instance) if instance is not None else ''
    rooms = _LIVE.get('rooms')
    if rooms is None:
        rooms = _LIVE['rooms'] = {}
    state = rooms.get(key)
    if state is None:
        state = rooms[key] = {'instance': instance, 'queue': None, 'messageMount': None, 'dispatcher': None, 'experienceUrl': None, 'joined': False, 'joining': False, 
           'leaveGeneration': 0}
    return state


def live_instances():
    return [ state.get('instance') for state in (_LIVE.get('rooms') or {}).values() ]


def instance_for_queue(queue):
    """Which room owns this IMQ queue (used to attribute outgoing live messages)."""
    if not queue:
        return
    else:
        for state in (_LIVE.get('rooms') or {}).values():
            if state.get('queue') == queue:
                return state.get('instance')

        for instance, info in _LIVE_ROOMS.items():
            if info and info.get('queue') == queue:
                return instance

        return


def _scene_state(instanceId=None):
    instance = instanceId if instanceId is not None else _LIVE.get('currentRoom')
    key = str(instance) if instance is not None else ''
    scenes = _LIVE.get('scene')
    if scenes is None:
        scenes = _LIVE['scene'] = {}
    state = scenes.get(key)
    if state is None:
        state = scenes[key] = {'instance': instance, 'list': None, 'looks': {}, 'seats': {}}
    return state


def set_scene_participants(instanceId, participants, looks=None, seats=None):
    """Cache one room's scene roster so that session's participant loop can consume it.

    Looks and seats are *merged* per user instead of replaced: the scene mount sends the
    whole participant list on every update but only carries `look_products` for the people
    whose state changed, so replacing the maps threw away everybody else's outfit and left
    them dressed as they joined.
    """
    state = _scene_state(instanceId)
    present = set((hasattr(p, 'get') and p).get('userId') for p in participants)
    previousLooks = state.get('looks') or {}
    mergedLooks = dict((uid in present and uid, pids) for uid, pids in previousLooks.items())
    for uid, pids in (looks or {}).items():
        if pids:
            mergedLooks[uid] = pids

    previousSeats = state.get('seats') or {}
    mergedSeats = dict((uid in present and uid, seat) for uid, seat in previousSeats.items())
    mergedSeats.update(seats or {})
    state['list'] = participants
    state['looks'] = mergedLooks
    state['seats'] = mergedSeats
    logger.info('t5de: scene roster cached for %r: %d participants, %d looks, %d seats', instanceId, len(participants), len(mergedLooks), len(mergedSeats))


def clear_scene_participants(reason=None, instanceId=None):
    """Forget one room's roster (left it). Other rooms keep theirs."""
    instance = instanceId if instanceId is not None else _LIVE.get('currentRoom')
    key = str(instance) if instance is not None else ''
    scenes = _LIVE.get('scene') or {}
    state = scenes.pop(key, None)
    if state and (state.get('list') or state.get('instance')):
        logger.info('t5de: cleared scene roster for %r (%s)', instance, reason or 'no reason')
    return


def set_audience_participants(instanceId, participants):
    """Record who is in the live room's audience (the `audience_state_mount` roster)."""
    state = live_state(instanceId)
    state['audience'] = list(participants or [])
    logger.info('t5de: audience cached for %r: %d participant(s)',
                state.get('instance'), len(state['audience']))
    return


def audience_participants(instanceId=None):
    """Everyone in the audience experience (stage presenters plus the viewers).

    The live audience state mount is authoritative while we are in the room; for a room card
    opened from the list the REST roster fetched by fetch_room_occupants is used instead.
    """
    cached = list(live_state(instanceId).get('audience') or [])
    if cached:
        return cached
    try:
        return list((_LIVE.get('audienceRosters') or {}).get(str(instanceId)) or [])
    except Exception:
        return []


def audience_viewers(instanceId=None):
    """The people watching from the audience side: audience minus the on-stage roster.

    Returned in the room-card occupant shape with `presenter: False`, which the card renders
    as "viewer" - the same list the card already uses for presenters.
    """
    onStage = set()
    try:
        source = current_scene_participants(instanceId)
        if source is None:
            # card opened for a room we have not joined: the REST roster is the only list
            source = get_room_occupants_cached(instanceId) or []
        for person in source:
            uuid = person.get('userId')
            if uuid is not None:
                onStage.add(int(uuid))
    except Exception:
        logger.exception('t5de: could not read the on-stage roster for %r', instanceId)
    viewers = []
    for person in audience_participants(instanceId):
        try:
            uid = int(person.get('userId'))
        except Exception:
            continue
        if uid in onStage:
            continue
        viewers.append({'userId': uid, 'name': person.get('name') or '', 'seat': None,
                        'presenter': False})
    return viewers


def note_room_entry(instanceId):
    """Remember which room was entered last; other rooms keep their own live state."""
    instance = str(instanceId) if instanceId else None
    _LIVE['currentRoom'] = instance
    if instance:
        live_state(instance)
    logger.info('t5de: entered %r (live rooms: %r)', instance, live_instances())
    return


def current_room_instance():
    return _LIVE.get('currentRoom')


def current_scene_seats(instanceId=None):
    return _scene_state(instanceId).get('seats') or {}


def current_scene_participants(roomInstanceId=None):
    """Synthetic chat.getParticipants payload for *that* room, or None.

    Rosters are per instance now, and a caller that cannot name its room gets nothing:
    every live session passes its own instance, so an unnamed caller can only be an
    ordinary chat session, which must never see a live roster.
    """
    if not roomInstanceId:
        return None
    else:
        state = _scene_state(roomInstanceId)
        if not state.get('list'):
            return None
        if str(state.get('instance')) not in _AUDIENCE_ROOMS:
            return None
        return list(state['list'])


def current_scene_look(userId, instanceId=None):
    return (_scene_state(instanceId).get('looks') or {}).get(userId)


def current_scene_looks(instanceId=None):
    return _scene_state(instanceId).get('looks') or {}


_LIVE_ROOMS = {}
LIVE_STATE_MOUNT = 'hangout_state_mount'

def _t5de_hangout_info(hangoutUrl, capacity=None, source=None):
    """https://api.imvu.com/experience/experience-14847020 -> queue/mount names."""
    if not hangoutUrl:
        return
    else:
        try:
            tail = str(hangoutUrl).rstrip('/').rsplit('/', 1)[(-1)]
            number = int(tail.rsplit('-', 1)[(-1)])
        except Exception:
            logger.info('t5de: cannot derive hangout queue from %r', hangoutUrl)
            return

        return {'hangout': hangoutUrl, 'queue': '/exp/%d/hangout' % number, 
           'stateMount': LIVE_STATE_MOUNT, 
           'capacity': capacity, 
           'source': source}


def remember_live_room(instanceId, hangoutUrl, capacity=None, source=None):
    if not instanceId:
        return None
    else:
        existing = _LIVE_ROOMS.get(str(instanceId))
        if existing and existing.get('source') == 'experience':
            return existing
        info = _t5de_hangout_info(hangoutUrl, capacity, source)
        if not info:
            return None
        _LIVE_ROOMS[str(instanceId)] = info
        logger.info('t5de: live room %r queue=%r mount=%r (source=%r)', str(instanceId), info['queue'], info['stateMount'], source)
        return info


def remember_live_room_queue(instanceId, queue, stateMount, hangoutUrl=None):
    """Authoritative values straight from the hangout experience document."""
    if not instanceId or not queue:
        return
    info = {'hangout': hangoutUrl, 'queue': queue, 'stateMount': stateMount or LIVE_STATE_MOUNT, 
       'capacity': None, 
       'source': 'experience'}
    _LIVE_ROOMS[str(instanceId)] = info
    logger.info('t5de: live room %r queue=%r mount=%r (source=experience)', str(instanceId), queue, info['stateMount'])
    return info


def get_live_room_hangout(instanceId):
    return _LIVE_ROOMS.get(str(instanceId))


def forget_live_rooms():
    _LIVE_ROOMS.clear()


def set_live_queue(queue, messageMount, experienceUrl=None, instanceId=None):
    """Record the experience channel of one room (two rooms have two channels)."""
    state = live_state(instanceId)
    state['queue'] = queue
    state['messageMount'] = messageMount
    if experienceUrl:
        state['experienceUrl'] = experienceUrl
    logger.info('t5de: live channel for %r set to %r / %r (exp=%r)', state.get('instance'), queue, messageMount, state.get('experienceUrl'))


def get_live_queue(instanceId=None):
    state = live_state(instanceId)
    return (
     state.get('queue'), state.get('messageMount'))


def set_live_dispatcher(dispatcher, instanceId=None):
    state = live_state(instanceId)
    state['dispatcher'] = dispatcher
    logger.info('t5de: live dispatcher registered for %r: %r', state.get('instance'), dispatcher)


def get_live_dispatcher(instanceId=None):
    return live_state(instanceId).get('dispatcher')


def set_live_rest_context(auth, network, serviceProvider=None):
    _LIVE['auth'] = auth
    _LIVE['network'] = network
    if serviceProvider is not None:
        _LIVE['serviceProvider'] = serviceProvider
    try:
        keep_error_bodies()
    except Exception:
        logger.exception('t5de: could not keep http error bodies')
    try:
        fix_texture_fallback()
    except Exception:
        logger.exception('t5de: could not fix the texture lookup')
    return


def fix_texture_fallback():
    """Try every product that has a texture, not only the first one.

    A texture is looked up in several products (clothes, then body, ...). The stock
    getFileContentsEx returns after its first candidate even when that one could not be
    loaded, so the caller unpacks None and the material stays untextured. It also logs an
    ERROR for each product that merely does not contain the file, which is the normal case:
    ~950 lines in a session where two textures really failed.
    """
    import imvu.scene.modeldefinitionbuilder as builder
    if getattr(builder, 't5de_texture_fallback', False):
        return
    NotFound = builder.ProductAssetNotFoundError
    Return = builder.Return

    @builder.task
    def getFileContentsEx(assetSearchProducts, path, tag=None, ignoreInternal=True, matIndex=None, meshIndex=None, particleIndex=None):
        candidates = []
        for p in assetSearchProducts:
            try:
                asset = p.getMergedAsset(path, tag=tag, ignoreInternal=ignoreInternal)
                pos = 0 if p.getProductType() == 'Avatar' else len(candidates)
                candidates.insert(pos, asset)
                if meshIndex is not None:
                    material = p.getMaterialSpecsForMeshId(meshIndex).get(matIndex, {})
                    if builder.getOverridable(material) or p.getProductType() == 'Avatar':
                        continue
                elif particleIndex is not None:
                    p.getMaterialSpecsForParticle(p.getParticle(particleIndex))
                data, key = yield candidates.pop(pos)
                yield Return((key, data))
            except NotFound:
                pass

        while candidates:
            try:
                data, key = yield candidates.pop()
            except NotFound:
                continue
            yield Return((key, data))

        raise NotFound('Asset failed to load. path=%r pids=%r' % (path, [p.getProductId() for p in assetSearchProducts]))

    builder.getFileContentsEx = getFileContentsEx
    builder.t5de_texture_fallback = True
    logger.info('t5de: texture lookup tries every product')


ROOM_PICTURE_FIELDS = ('image_url', 'rendered_image', 'themed_image_url')


def room_pictures(data):
    """Picture URLs of a room document, best first, in a form the old browser engine loads.

    `image_url` is the picture the owner chose; `rendered_image` and `themed_image_url` are
    the fallbacks. Values may be missing, protocol-relative (//host/..., which resolves to
    nothing inside a chrome:// page) or wrapped in an object.
    """
    urls = []

    def add(value):
        if isinstance(value, dict):
            for key in ('url', 'image_url', 'src'):
                add(value.get(key))
            return
        if not isinstance(value, basestring):
            return
        value = value.strip()
        if value.startswith('//'):
            value = 'http:' + value
        elif value.startswith('https://userimages'):
            value = 'http://' + value[8:]
        if re.match('https?://[^/]+/.', value) and value not in urls:
            urls.append(value)

    for field in ROOM_PICTURE_FIELDS:
        add((data or {}).get(field))
    return urls


def keep_error_bodies():
    """Attach the JSON body of an HTTP 400 to the exception as `t5de_body`.

    imvu.network's IMVUPOWRequirementHandler reads the body to log it, so by the time a
    caller sees the HTTPError its stream is empty and refusals such as
    SCENE-EXPERIENCE-006 (room full) or -017 (seat taken) cannot be told apart.
    """
    import StringIO, urllib2, imvu.network
    handler = imvu.network.IMVUPOWRequirementHandler
    original = handler.http_error_default.im_func
    if getattr(original, 't5de_wrapped', False):
        return

    def http_error_default(self, req, fp, code, msg, hdrs):
        if code != 400:
            return original(self, req, fp, code, msg, hdrs)
        body = fp.read()
        try:
            return original(self, req, StringIO.StringIO(body), code, msg, hdrs)
        except urllib2.HTTPError as e:
            e.t5de_body = body
            raise

    http_error_default.t5de_wrapped = True
    handler.http_error_default = http_error_default


ROOM_FULL_ERROR = 'SCENE-EXPERIENCE-006'
ROOM_FULL_EVENT_GAP = 5.0     # seconds between joins triggered by scene updates
ROOM_FULL_POLL = 15.0         # seconds between joins while waiting for a seat
ROOM_FULL_GIVE_UP = 1800.0    # stop waiting after 30 minutes


def _room_full(state):
    """The stage has no free seat: ask once whether to wait for one."""
    import time as _time
    instance = state.get('instance')
    state['fullSince'] = _time.time()
    logger.info('t5de: %r is full (choice so far: %r)', instance, state.get('waitForSeat'))
    if state.get('fullAsked'):
        return
    state['fullAsked'] = True
    request_dialog({'title': u'Room full',
       'text': u'Every seat in this room is taken, so you are not in the scene yet.<br><br>Join automatically when a seat opens?',
       'buttons': [{'name': u'Not now', 'value': 'NO', 'grey': 1, 'tabindex': 2}, {'name': u'Wait for a seat', 'value': 'WAIT', 'tabindex': 1}]},
                   lambda choice: _room_full_answer(state, choice))


def _room_full_answer(state, choice):
    if not _is_open(state) or state.get('joined'):
        return
    state['waitForSeat'] = choice == 'WAIT'
    logger.info('t5de: room full - wait for a seat in %r: %r', state.get('instance'), state['waitForSeat'])
    if state['waitForSeat']:
        import thread
        thread.start_new_thread(_wait_for_seat, (state,))


def _is_open(state):
    """False once the room was left (its state is dropped, or replaced on re-entry)."""
    key = str(state.get('instance')) if state.get('instance') is not None else ''
    return (_LIVE.get('rooms') or {}).get(key) is state


def _wait_for_seat(state):
    import time as _time
    instance = state.get('instance')
    deadline = _time.time() + ROOM_FULL_GIVE_UP
    try:
        while _time.time() < deadline:
            _time.sleep(ROOM_FULL_POLL)
            if not _is_open(state) or state.get('joined') or not state.get('waitForSeat'):
                return
            _do_join(instance)
        state['waitForSeat'] = False
        logger.info('t5de: gave up waiting for a seat in %r', instance)
    except Exception:
        logger.exception('t5de: waiting for a seat in %r failed', instance)


def _may_retry_join(state):
    """After 'room full', scene updates may retry the join, but not after a 'Not now'."""
    import time as _time
    if not state.get('fullSince'):
        return True
    if state.get('waitForSeat') is False:
        return False
    return _time.time() - state['fullSince'] >= ROOM_FULL_EVENT_GAP


def post_join(instanceId=None):
    """Enter that room, but only once our subscriptions are live, so we miss nothing."""
    state = live_state(instanceId)
    instance = state.get('instance')
    if not state.get('experienceUrl'):
        logger.info('t5de: post_join skipped for %r (no experience url yet)', instance)
        return
    if state.get('joined'):
        logger.info('t5de: already joined %r, not joining again', instance)
        return
    if state.get('joining'):
        logger.info('t5de: join already in flight for %r', instance)
        return
    if not _may_retry_join(state):
        return
    try:
        import thread
        thread.start_new_thread(_do_join, (instance,))
    except Exception:
        logger.exception('t5de: could not start join thread')


def _do_join(instanceId=None):
    state = live_state(instanceId)
    instance = state.get('instance')
    url = state.get('experienceUrl')
    auth = _LIVE.get('auth')
    network = _LIVE.get('network')
    if state.get('joining'):
        return
    state['joining'] = True
    generation = state.get('leaveGeneration', 0)
    try:
        try:
            if not url or not auth or not network:
                logger.info('t5de: join skipped for %r (no live context)', instance)
                return
            import json as _json
            body = _json.dumps({'action': {'type': 'join'}})
            req, headers = network._generateRestRequest(url, auth, body)
            data, _info, status = network._downloadUrl(req, headers)
            logger.info('t5de: JOIN %r (%s) -> %r %r', instance, url, status, str(data)[:200])
            if state.get('leaveGeneration', 0) != generation:
                logger.info('t5de: left %r while joining it - undoing that join', instance)
                _t5de_leave(url, instance)
                return
            state['joined'] = True
            if state.get('waitForSeat'):
                logger.info('t5de: a seat opened in %r - joined', instance)
                play_invite_sound(_LIVE.get('serviceProvider'))
            try:
                mark_visited(instance)
            except Exception:
                logger.exception('t5de: could not record visited room')
            else:
                try:
                    import thread
                    thread.start_new_thread(fetch_room_occupants, (instance,))
                except Exception:
                    logger.exception('t5de: could not start occupants probe')

                try:
                    import thread
                    thread.start_new_thread(fetch_live_rooms, ())
                except Exception:
                    logger.exception('t5de: could not start live room fetch')

        finally:
            state['joining'] = False

    except Exception as e:
        code, reason = _t5de_http_error_info(e)
        if code == 400 and ROOM_FULL_ERROR in (reason or ''):
            if state.get('leaveGeneration', 0) == generation:
                _room_full(state)
            return
        logger.exception('t5de: join failed for %r', instance)


def _t5de_leave(url, instanceId=None):
    """POST the leave action; never raises. Returns True when the request went out."""
    try:
        auth = _LIVE.get('auth')
        network = _LIVE.get('network')
        if not url or not auth or not network:
            logger.info('t5de: leave request skipped (no url/context) for %r', instanceId)
            return False
        import json as _json
        body = _json.dumps({'action': {'type': 'leave'}})
        req, headers = network._generateRestRequest(url, auth, body)
        data, _info, status = network._downloadUrl(req, headers)
        logger.info('t5de: LEAVE %r (%s) -> %r %r', instanceId, url, status, str(data)[:160])
        return True
    except Exception:
        logger.exception('t5de: LEAVE %r failed', instanceId)
        return False


def _t5de_auth_headers(auth, extra=''):
    """Classic signing is md5(userId + key + body); try variants for query-signed services."""
    import hashlib, urllib2 as _u2
    userId, key, clientSessionId = auth
    ob = hashlib.md5()
    ob.update(str(userId))
    ob.update(str(key))
    if extra:
        ob.update(str(extra))
    headers = {'X-imvu-auth': ob.hexdigest(), 'X-imvu-userid': str(userId), 'X-imvu-csid': str(clientSessionId)}
    return headers


LIVE_ROOM_QUERY = 'hashtags=&keywords=&rating=all&room_type=live&scene_occupancy_max=10&scene_occupancy_min=0&total_occupancy_max=250&total_occupancy_min=0'

def _t5de_live_rooms_url(auth):
    return 'https://api.imvu.com/room_list/room_list-%s-explore/rooms?%s' % (
     str(auth[0]), LIVE_ROOM_QUERY)


def get_live_rooms():
    """Cached live-room entries for the interface (JSON-friendly)."""
    return _LIVE.get('liveRooms') or []


_STORE_PATH = None

def _store_path():
    global _STORE_PATH
    if _STORE_PATH is None:
        try:
            import imvu.fs, os
            _STORE_PATH = os.path.join(imvu.fs.getUserDirectory(), 't5de_live_rooms.json')
        except Exception:
            _STORE_PATH = ''

    return _STORE_PATH


def _load_store():
    store = _LIVE.get('store')
    if store is not None:
        return store
    else:
        store = {'visited': [], 'favorite': []}
        try:
            import json, os
            path = _store_path()
            if path and os.path.isfile(path):
                f = open(path)
                try:
                    data = json.load(f)
                finally:
                    f.close()

                if isinstance(data, dict):
                    store['visited'] = list(data.get('visited') or [])
                    store['favorite'] = list(data.get('favorite') or [])
        except Exception:
            logger.exception('t5de: could not load live room store')

        _LIVE['store'] = store
        return store


def _save_store():
    try:
        import json
        path = _store_path()
        if not path:
            return
        store = _load_store()
        f = open(path, 'w')
        try:
            json.dump(store, f)
        finally:
            f.close()

        logger.info('t5de: live room store saved (visited=%d favorite=%d)', len(store['visited']), len(store['favorite']))
    except Exception:
        logger.exception('t5de: could not save live room store')


def mark_visited(instanceId):
    if not instanceId:
        return
    store = _load_store()
    if instanceId not in store['visited']:
        store['visited'].append(instanceId)
        _save_store()


def mark_favorite(instanceId, value=True):
    if not instanceId:
        return
    store = _load_store()
    if value and instanceId not in store['favorite']:
        store['favorite'].append(instanceId)
        _save_store()
    elif not value and instanceId in store['favorite']:
        store['favorite'].remove(instanceId)
        _save_store()


def is_visited(instanceId):
    return instanceId in _load_store()['visited']


def is_favorite(instanceId):
    return instanceId in _load_store()['favorite']


def get_participants_for_probe(instanceId):
    """Same decision tree as ChatGateway.getParticipants, without needing a gateway instance."""
    roster = current_scene_participants(instanceId)
    if roster is not None:
        return {'branch': 'scene-roster', 'count': len(roster)}
    else:
        if not is_audience_room(instanceId):
            return {'branch': 'ordinary-room (chat proxy would be asked)'}
        queue = get_live_queue(instanceId)[0]
        return {'branch': 'audience-room', 'queue': queue, 'note': 'chat proxy is asked when a chatId is known'}


def describe_participants(instanceId=None):
    """Explain what getParticipants would answer for a room, for the /roster diagnostic."""
    instance = instanceId or current_room_instance()
    roster = current_scene_participants(instance)
    info = {'instance': instance, 
       'audience': is_audience_room(instance), 
       'cachedRoster': None if roster is None else len(roster), 
       'liveQueue': get_live_queue(instance)[0], 
       'audienceQueue': get_audience_channel(instance)[0], 
       'participants': None}
    try:
        info['participants'] = get_participants_for_probe(instance)
    except Exception:
        logger.exception('t5de: participant probe failed for %r', instance)

    return info


MIRROR_CHAT_TO_AUDIENCE = False

def mirroring_chat_to_audience():
    return bool(MIRROR_CHAT_TO_AUDIENCE)


def mirror_chat_to_audience(instanceId, text, send=None, dumps=None):
    """Publish a public live-room line on the audience channel as well.

    Desktop and mobile render the live-room conversation from
    `/exp/<id>/subexperiences` + `audience_message_mount`; this client publishes on the scene
    mount, so without the mirror they never see what we say (while we do see them, because the
    receive side accepts the audience mount). Best effort: a failure here must not stop the
    normal send.
    """
    try:
        if not MIRROR_CHAT_TO_AUDIENCE:
            return False
        else:
            queue, mount = get_audience_channel(instanceId)
            if not queue or not mount or send is None:
                return False
            if not audience_joined(instanceId):
                join_audience(instanceId)
            payload = {'message': text, 'userId': my_cid(), 'to': 0}
            body = dumps(payload) if dumps else None
            if body is None:
                import json as _json
                body = _json.dumps(payload)
            send(body, queue, mount)
            logger.info('t5de: mirrored chat to the audience channel of %r: %s', instanceId, _t5de_hidden(text))
            return True

    except Exception:
        logger.exception('t5de: could not mirror chat to the audience channel of %r', instanceId)
        return False

    return


def room_owner_cid(instanceId):
    """The owner of a room instance: its id is `<owner cid>-<sequence>`.

    Live rooms are missing an owner name in the legacy room-card data (that service has no
    chat row for them), but the cid is embedded in the instance id, so only the username needs
    resolving - and that comes from the same user-document cache as the presenter faces.
    """
    try:
        return int(str(instanceId).split('-')[0])
    except (TypeError, ValueError, IndexError):
        return 0


def _user_doc_worker():
    """Single background worker for presenter user documents.

    The tile handler runs on the gecko thread, so it must never do network I/O: 25 rooms with
    four faces each meant ~100 synchronous GETs and froze the interface. Fetches are queued
    here instead, deduplicated by user id.
    """
    import time as _time
    seen = _LIVE.setdefault('userDocSeen', set())
    while True:
        queue = _LIVE.get('userDocQueue')
        if not queue:
            _time.sleep(0.2)
            continue
        try:
            key = queue.pop(0)
        except IndexError:
            continue
        else:
            try:
                _t5de_fetch_user_doc_now(key)
            except Exception:
                logger.exception('t5de: user document worker failed for %r', key)
            finally:
                seen.discard(key)


def _start_user_doc_worker(count=4):
    """Start `count` background workers: ~100 presenter lookups in parallel, off the UI thread."""
    try:
        import thread
        started = _LIVE.setdefault('userDocWorkers', 0)
        if started >= count:
            return
        while started < count:
            thread.start_new_thread(_user_doc_worker, ())
            started += 1
            _LIVE['userDocWorkers'] = started

        logger.info('t5de: %d user document workers started', count)
    except Exception:
        logger.exception('t5de: could not start the user document workers')


def _t5de_fetch_user_doc_now(key):
    info = {'userId': key, 'name': '', 'image': ''}
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    if network and auth and key.isdigit():
        try:
            _status, _doc, _denorm, node = _t5de_get_json(network, auth, 'https://api.imvu.com/user/user-%s' % key)
            data = (node or {}).get('data') or {}
            info['name'] = data.get('display_name') or data.get('username') or ''
            info['image'] = data.get('thumbnail_url') or ''
            info['raw'] = data
        except Exception:
            logger.info('t5de: user document %r unavailable', key)

    _LIVE.setdefault('userDocs', {})[key] = info
    _LIVE.setdefault('userDocTimes', {})[key] = _time.time()
    return info


USER_DOC_TTL = 300

def refresh_user_docs(instanceIds):
    """Forget the presenter documents of these rooms, so a list reload re-reads the pictures.

    The client's thumbnail URL changes when the avatar changes, but the document used to be
    cached for the whole session - which is why live-room tiles kept showing the first picture
    that had been seen for a presenter.
    """
    cache = _LIVE.setdefault('userDocs', {})
    times = _LIVE.setdefault('userDocTimes', {})
    dropped = 0
    for instance in list(instanceIds or []):
        people = current_scene_participants(instance) or []
        for person in people:
            key = str(person.get('userId'))
            if cache.pop(key, None) is not None:
                times.pop(key, None)
                dropped += 1

    logger.info('t5de: presenter documents refreshed for %r (%d dropped)', instanceIds, dropped)
    return dropped


def fetch_user_doc(userId, blocking=False, maxAge=None):
    """Cached user document. By default it never blocks: the fetch is queued for the worker.

    A cached entry older than `maxAge` (USER_DOC_TTL by default) is still returned while a
    refresh is queued, so tiles keep their picture and pick the new one up on the next poll.
    """
    cache = _LIVE.setdefault('userDocs', {})
    times = _LIVE.setdefault('userDocTimes', {})
    key = str(userId)
    maxAge = USER_DOC_TTL if maxAge is None else maxAge
    if key in cache:
        if _time.time() - times.get(key, 0) < maxAge:
            return cache[key]
        _start_user_doc_worker()
        queue = _LIVE.setdefault('userDocQueue', [])
        seen = _LIVE.setdefault('userDocSeen', set())
        if key not in seen and len(queue) < 400:
            seen.add(key)
            queue.append(key)
        return cache[key]
    else:
        if blocking:
            return _t5de_fetch_user_doc_now(key)
        _start_user_doc_worker()
        queue = _LIVE.setdefault('userDocQueue', [])
        seen = _LIVE.setdefault('userDocSeen', set())
        if key not in seen and len(queue) < 400:
            seen.add(key)
            queue.append(key)
        return {'userId': key, 'name': '', 'image': ''}


def _cache_policy_module():
    r"""Import `cache_policy`, which the installer drops next to the client.

    It is not inside library.zip on purpose: the pruning rules are meant to be editable
    without rebuilding the archive (`%LOCALAPPDATA%\IMVUClient\_t5de_kit\cache_policy.py`).
    """
    try:
        import sys
        runtime = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'IMVUClient', '_t5de_kit')
        if runtime not in sys.path:
            sys.path.append(runtime)
        import cache_policy
        return cache_policy
    except Exception:
        logger.exception('t5de: cache policy module unavailable')
        return

    return


ASSET_CACHE_BYTES = 2147483648L


FRAME_RATE_PREF = 'frameRateLimit'
FRAME_RATE_CHOICES = (30, 60, 120, 240)
ZERO_FRAME_LITERAL_RVA = 0x2B3D4

# SceneWindow.dll per-frame camera easing (CameraController::step). The factors are
# baked into the code as absolute operands, and the camera runs once per step, so its
# wall-clock speed follows the frame rate unless the factors are rescaled.
SCENE_CAMERA_FAST_EASE = 0.4
SCENE_CAMERA_SLOW_EASE = 0.1
SCENE_CAMERA_FAST_SITES = (0x57434, 0x574C8, 0x5755C, 0x575EA)  # heading, pitch, zoom, position
SCENE_CAMERA_SLOW_SITE = 0x56F23                                # focus lerp
SCENE_CHASE_FRAMES = 59
SCENE_CHASE_SITES = (0x55184, 0x5520A, 0x56872)                 # chase start x2, step counter


def _frame_rate_from_pref():
    """The chosen frame rate (30/60/120/240); 60 when the pref is missing or invalid."""
    serviceProvider = _LIVE.get('serviceProvider')
    if serviceProvider is None:
        return 60
    prefService = getattr(serviceProvider, 'prefService', None)
    if prefService is None:
        return 60
    try:
        raw = prefService.getPref(FRAME_RATE_PREF)
    except Exception:
        return 60
    try:
        fps = int(raw)
    except Exception:
        return 60
    if fps not in FRAME_RATE_CHOICES:
        return 60
    return fps


# Animation timing. Products store starting delays, ramps, loop points and durations as
# counts of 30 fps frames, but SceneWindow.dll compares them with the running step count,
# so they expire 2/4/8x too early at 60/120/240 fps. GazeState (which also triggers the
# 'blink' action from its step countdown) and the cross-fades count steps as well.
# BubbleManager::step runs once per frame, so chat bubbles float faster as well.
# RVAs and stock bytes are for the SceneWindow.dll shipped with 554.10; nothing is
# touched when the bytes differ.
ANIM_CONTROLS_RVA = 0x13D1C        # tail of the helper that fills every EffectControls
ANIM_GAZE_CALL_RVA = 0x67389       # SceneObject::step -> GazeState::step
ANIM_GAZE_STEP_RVA = 0x5A510
# startingDelay, rampUp, rampDown, loopSectionStart, loopSectionEnd, duration
ANIM_CONTROL_FIELDS = (0x08, 0x14, 0x18, 0x1C, 0x20, 0x28)
ANIM_GAZE_PAD = 0x3A               # unused padding byte in GazeState, holds the sub-step
ANIM_BUBBLE_CALL_RVA = 0x838DD     # SceneViewer::step -> BubbleManager::step
ANIM_BUBBLE_STEP_RVA = 0x1CF60
ANIM_BUBBLE_PAD = 0x4C5            # unused padding byte in BubbleManager
ANIM_FADE_STEPS = 10
ANIM_FADE_LIMIT_SITES = ((0x37401, '\x83\xfa'), (0x37461, '\x83\x7b\x14'))
# the two fade counters go up once per frame; the hooks add the elapsed steps instead
ANIM_FADE_IN_SITE = (0x37433, '\x8b\x46\x08\x83\x78\x48\x0a\x73\x03\xff\x40\x48')
ANIM_FADE_OUT_SITE = (0x3752A, '\xff\x43\x14\x8b\x43\x0c\x8b\x53\x14')
ANIM_FADE_FLOAT_SITES = ((0x37551, '\xd8\x0d', 16), (0x3757E, '\xf3\x0f\x5c\x05', 36), (0x3758E, '\xf3\x0f\x58\x05', 36))
# where the main loop and its timers read millisecondsPerFrame to schedule the next frame.
# They get their own value, so frames can be drawn less often in the background while the
# animation clock (steps of 1000 / fps ms) keeps running at the chosen rate.
ANIM_SCHEDULE_SITES = ((0x8FA94, '\x8b\x15'), (0x8FAB0, '\xa1'), (0x8FABE, '\x8b\x35'), (0x8FE6C, '\x8b\x15'),
                       (0x8FE8F, '\xa1'), (0x8FE99, '\x8b\x15'), (0x98B4F, '\x8b\x15'), (0x98B89, '\xa1'))
# The main loop waits one frame, then adds the frame time to its schedule. If the frame time
# went up during the wait (8 ms waited, 66 added), the schedule is ahead of the clock; the
# unsigned "now - schedule" is then huge and every frame is drawn at once, for good.
ANIM_LOOP_SITE = (0x98B57, '\x8b\xf0\x2b\xc7\x89\x44\x24\x14')
# A loop section of authored frames a..b shows a..b-1; b is often the start of another pose.
# With several steps per authored frame the loop would run on towards b before it goes back:
# a held pose (b = a + 1) shakes and longer loops flash the next pose. The hook keeps the
# steps after b-1 on b-1. In Effect::effectPlayStateForEnsembleFrame, ebx = Effect,
# edi / esi = loop start / end, [esp+0x1c] = frame to show.
ANIM_HOLD_SITE = (0x11BC1, '\x8b\x53\x30\x8b\x4b\x2c')
# Ramps are short straight lines between authored frames. A two-frame effect that restarts
# for ever (position adjusters: Left+, Up+...) has the same weight in both frames, so it holds
# still; with several steps per authored frame the ramp would be drawn as a hump, over and
# over, and the avatar shakes. The hook replaces the end of effectPlayStateForEnsembleFrame:
# the weight is the one of the authored frames, blended in between. Here [esp+0x14] = step,
# [ebx+0x1c] / [ebx+0x20] = ramp up / down, st(0) = steps left when dl is set.
ANIM_RAMP_SITE = (0x11CF6, '\x8b\x75\x08\xd9\xee')
ANIM_RAMP_DONE_RVA = 0x11DA6
ANIM_RAMP_HOOK = 1408
ANIM_SCHEDULE_RVA = 0xCA824        # import slot of zero.dll's millisecondsPerFrame
# zero.dll allows at most 5 steps per frame (165 ms at 30 fps); keep that a time, not a count
ANIM_CATCHUP_SITES = ((0x156FC, '\x83\xf8', '\x05'), (0x1570F, '\xc7\x00', '\x05\x00\x00\x00'))
ANIM_CATCHUP_MS = 165
ANIM_FADE_FLOAT_RVA = 0xD3E50
ANIM_FADE_DOUBLE_SITE = (0x373CC, '\xdd\x05')
ANIM_FADE_DOUBLE_RVA = 0xCBA40


def _animation_parameters(fps, ms, block=0, frameMs=None):
    """Data block read by the hooks: frame ratio, gaze divider, cross-fade, frame schedule."""
    import struct as _struct
    divider = max(1, int(fps) // 30)
    shift = {1: 0, 2: 1, 4: 2, 8: 3}[divider]
    if divider == 1:
        num, den = 1, 1
    else:
        # (1000 / 30 ms per authored frame) / (ms per step)
        num, den = 100, 3 * ms
    step = 1.0 / (ANIM_FADE_STEPS * divider)
    frameMs = frameMs or ms
    replace = min(1.0, step * max(1.0, float(frameMs) / ms))   # added once per drawn frame
    return _struct.pack('<IIIIf4xdIfII', num, den, divider - 1, shift, step, step,
                        ANIM_FADE_STEPS * divider, replace, frameMs, (block + 40) & 0xFFFFFFFF)


def _animation_hook_code(block, scene):
    """Machine code for the hooks: (offset, code) pairs."""
    import struct as _struct

    def u32(value):
        return _struct.pack('<I', value & 0xFFFFFFFF)

    num, den, mask, shift = [u32(block + offset) for offset in (0, 4, 8, 12)]
    # ebx = EffectControls*; field = (field * num + den / 2) / den, left alone on overflow
    controls = '\x50\x51\x52'                                   # push eax, ecx, edx
    for field in ANIM_CONTROL_FIELDS:
        controls += '\x8b\x43' + chr(field)                     # mov eax, [ebx+field]
        controls += '\xf7\x25' + num                            # mul dword [num]
        controls += '\x8b\x0d' + den + '\xd1\xe9'               # mov ecx, [den]; shr ecx, 1
        controls += '\x01\xc8\x83\xd2\x00'                      # add eax, ecx; adc edx, 0
        controls += '\x3b\x15' + den + '\x73\x09'               # cmp edx, [den]; jae +9
        controls += '\xf7\x35' + den                            # div dword [den]
        controls += '\x89\x43' + chr(field)                     # mov [ebx+field], eax
    controls += '\x5a\x59\x58'                                  # pop edx, ecx, eax
    controls += '\x5f\x5e\x8b\xc3\x5b'                          # the five stock bytes
    end = block + 64 + len(controls) + 5
    controls += '\xe9' + u32(scene + ANIM_CONTROLS_RVA + 5 - end)
    # ecx = GazeState*, [esp+4] = FrameInterval*; run only every (mask + 1)th step
    gaze = '\x8b\x44\x24\x04\x8b\x00'                          # mov eax, [esp+4]; mov eax, [eax]
    gaze += '\x0f\xb6\x51' + chr(ANIM_GAZE_PAD)                # movzx edx, byte [ecx+pad]
    gaze += '\x23\x15' + mask + '\x01\xd0'                     # and edx, [mask]; add eax, edx
    gaze += '\x89\xc2\x23\x15' + mask                         # mov edx, eax; and edx, [mask]
    gaze += '\x88\x51' + chr(ANIM_GAZE_PAD)                    # mov [ecx+pad], dl
    gaze += '\x51\x8b\x0d' + shift + '\xd3\xe8\x59'           # push ecx; mov ecx, [shift]; shr eax, cl; pop ecx
    gaze += '\x8b\x54\x24\x04'                                # mov edx, [esp+4]
    gaze += '\xff\x72\x0c\xff\x72\x08\xff\x72\x04\x50'        # copy of the interval, new count
    gaze += '\x54'                                            # push esp (FrameInterval*)
    end = block + 512 + len(gaze) + 5
    gaze += '\xe8' + u32(scene + ANIM_GAZE_STEP_RVA - end)     # call GazeState::step (ret 4)
    gaze += '\x83\xc4\x10\xc2\x04\x00'                        # add esp, 16; ret 4
    # ecx = BubbleManager*; SceneViewer::step keeps its FrameInterval at [esp+0x48] here.
    # Runs at the 30 fps pace of elapsed steps, up to 3 times per drawn frame.
    pad = u32(ANIM_BUBBLE_PAD)
    bubbles = '\x8b\x15' + mask + '\x85\xd2\x74\x48'         # mov edx, [mask]; test edx, edx; jz stock
    bubbles += '\x0f\xb6\x81' + pad + '\x21\xd0'             # movzx eax, byte [ecx+pad]; and eax, edx
    bubbles += '\x03\x44\x24\x48\x21\xc2\x88\x91' + pad      # add eax, [esp+0x48]; and edx, eax; mov [ecx+pad], dl
    bubbles += '\x51\x8b\x0d' + shift + '\xd3\xe8\x59'        # push ecx; mov ecx, [shift]; shr eax, cl; pop ecx
    bubbles += '\x83\xf8\x03\x76\x05\xb8\x03\x00\x00\x00'      # cmp eax, 3; jbe +5; mov eax, 3
    bubbles += '\x56\x57\x89\xce\x89\xc7'                    # push esi; push edi; mov esi, ecx; mov edi, eax
    bubbles += '\x4f\x78\x11'                                # loop: dec edi; js done
    bubbles += '\xff\x74\x24\x10\xff\x74\x24\x10\x89\xf1'      # push both arguments; mov ecx, esi
    end = block + 768 + len(bubbles) + 5
    bubbles += '\xe8' + u32(scene + ANIM_BUBBLE_STEP_RVA - end) + '\xeb\xec'  # call BubbleManager::step; jmp loop
    bubbles += '\x5f\x5e\xc2\x08\x00'                        # done: pop edi; pop esi; ret 8
    end = block + 768 + len(bubbles) + 5
    bubbles += '\xe9' + u32(scene + ANIM_BUBBLE_STEP_RVA - end)  # stock: jmp BubbleManager::step
    # Both run inside ModelInstance::step, whose FrameInterval* is [ebp+8]; cl must survive.
    limit = u32(block + 32)
    steps = '\x51\x8b\x4d\x08\x8b\x09\x85\xc9\x75\x01\x41'     # push ecx; ecx = max(1, interval->count)
    fadeIn = '\x8b\x46\x08' + steps                           # mov eax, [esi+8]
    fadeIn += '\x8b\x15' + limit + '\x39\x50\x48\x73\x0c'      # mov edx, [limit]; cmp [eax+0x48], edx; jae +12
    fadeIn += '\x03\x48\x48\x39\xd1\x76\x02\x89\xd1\x89\x48\x48'  # counter = min(counter + ecx, edx)
    fadeIn += '\x59\xc3'                                      # pop ecx; ret
    fadeOut = steps + '\x8b\x15' + limit                      # mov edx, [limit]
    fadeOut += '\x03\x4b\x14\x39\xd1\x76\x02\x89\xd1\x89\x4b\x14'  # counter = min(counter + ecx, edx)
    fadeOut += '\x59\x8b\x43\x0c\x8b\x53\x14\xc3'              # pop ecx; the two stock loads; ret
    # eax = now, edi = when the last frame was due; restart from now if that is in the future
    loop = '\x8b\xf0\x2b\xc7\x79\x04'                        # mov esi, eax; sub eax, edi; jns +4
    loop += '\x8b\xfe\x33\xc0'                               # mov edi, esi; xor eax, eax
    loop += '\x89\x44\x24\x14'                               # mov [esp+0x14], eax
    end = block + 1024 + len(loop) + 5
    loop += '\xe9' + u32(scene + ANIM_LOOP_SITE[0] + len(ANIM_LOOP_SITE[1]) - end)
    clamp = '\x8b\xc6\xf7\x25' + den                          # mov eax, esi; mul dword [den]
    clamp += '\x8b\x0d' + num + '\xd1\xe9\x03\xc1'             # mov ecx, [num]; shr ecx, 1; add eax, ecx
    clamp += '\xf7\x35' + num + '\x48'                         # div dword [num]; dec eax: last authored frame
    clamp += '\xf7\x25' + num + '\xf7\x35' + den               # mul dword [num]; div dword [den]: its step
    clamp += '\x3b\xc7\x73\x02\x8b\xc7'                       # eax = max(eax, edi)
    clamp += '\x39\x44\x24\x1c\x76\x04\x89\x44\x24\x1c'       # [esp+0x1c] = min([esp+0x1c], eax)
    hold = ''
    for test, jump in (('\x8b\x44\x24\x1c\x3b\xc6', '\x73'),   # past the loop: jae out
                       ('\x83\x7b\x2c\x01', '\x74'),           # played once, no loop: je out
                       ('\x3b\x73\x28', '\x75'),               # loop to the end of the clip: jne out
                       ('\x3b\xf7', '\x76')):                  # no loop section: jbe out
        hold = test + jump + chr(len(hold) + len(clamp)) + hold
    hold += clamp + ANIM_HOLD_SITE[1]
    end = block + 1152 + len(hold) + 5
    hold += '\xe9' + u32(scene + ANIM_HOLD_SITE[0] + len(ANIM_HOLD_SITE[1]) - end)
    # authored rate: the two stock instructions
    ramp = '\xa1' + num + '\x3b\x05' + den + '\x75\x0a\x8b\x75\x08\xd9\xee\xe9' + u32(scene + ANIM_RAMP_SITE[0] + 5 - (block + ANIM_RAMP_HOOK + 0x17))
    # played a limited time: edi = last authored frame, [esp+0x24] = its step
    ramp += '\x84\xd2\x74\x2d\xdb\x5c\x24\x20\xdd\xd8\x8b\x4c\x24\x20\x03\x4c\x24\x14\x49\x89'
    ramp += '\xc8\xe8\x9a\x00\x00\x00\x89\xc7\x89\xc6\x85\xc9\x75\x01\x41\x89\x4c\x24\x24\x8b'
    ramp += '\x43\x20\xe8\x85\x00\x00\x00\xeb\x1a'
    # endless: one step is den / num authored frames, no ramp down
    ramp += '\xdd\xd8\xdd\xd8\xbf\xfe\xff\xff\x7f\x8b\x35' + den + '\xa1' + num + '\x89\x44\x24\x24\x31\xc0'
    # authored ramp lengths, then the authored frame of this step and the rest
    ramp += '\x83\xf8\x01\x83\xd0\x00\x89\x44\x24\x18\x8b\x43\x1c\xe8\x57\x00\x00\x00\x83\xf8'
    ramp += '\x01\x83\xd0\x00\x89\x44\x24\x10\x8b\x44\x24\x14\xf7\xe6\xf7\x74\x24\x24\x89\x54'
    ramp += '\x24\x28\x8b\x4c\x24\x24\x29\xd1\x89\x4c\x24\x2c\x89\xc6\xe8\x4a\x00\x00\x00\xda'
    ramp += '\x4c\x24\x2c\x46\xe8\x40\x00\x00\x00\xda\x4c\x24\x28\xde\xc1\xda\x74\x24\x24\xda'
    ramp += '\x74\x24\x10\xda\x74\x24\x18\x8b\x75\x08\x8b\x44\x24\x1c\x89\x46\x08\xd9\x5e\x04'
    ramp += '\xe9' + u32(scene + ANIM_RAMP_DONE_RVA - (block + ANIM_RAMP_HOOK + 0xcb))
    # eax = eax * den / num, rounded
    ramp += '\x51\xf7\x25' + den + '\x8b\x0d' + num + '\xd1\xe9\x01\xc8\x83\xd2\x00\xf7\x35' + num
    ramp += '\x59\xc3'
    # push ramp up * ramp down of authored frame esi
    ramp += '\x8d\x46\x01\x3b\x44\x24\x14\x0f\x47\x44\x24\x14\x8d\x4f\x01\x29\xf1\x3b\x4c\x24'
    ramp += '\x1c\x0f\x47\x4c\x24\x1c\x0f\xaf\xc1\x89\x44\x24\x24\xdb\x44\x24\x24\xc3'
    return ((64, controls), (512, gaze), (768, bubbles), (896, fadeIn), (960, fadeOut), (1024, loop), (1152, hold),
            (ANIM_RAMP_HOOK, ramp))


def _animation_patch_sites(block, scene, fps):
    """[(rva, stock bytes, patched bytes)] for SceneWindow.dll."""
    import struct as _struct

    def u32(value):
        return _struct.pack('<I', value & 0xFFFFFFFF)

    limit = ANIM_FADE_STEPS * max(1, int(fps) // 30)
    sites = [
     (ANIM_CONTROLS_RVA, '\x5f\x5e\x8b\xc3\x5b',
      '\xe9' + u32(block + 64 - (scene + ANIM_CONTROLS_RVA + 5))),
     (ANIM_GAZE_CALL_RVA, '\xe8' + u32(ANIM_GAZE_STEP_RVA - (ANIM_GAZE_CALL_RVA + 5)),
      '\xe8' + u32(block + 512 - (scene + ANIM_GAZE_CALL_RVA + 5))),
     (ANIM_BUBBLE_CALL_RVA, '\xe8' + u32(ANIM_BUBBLE_STEP_RVA - (ANIM_BUBBLE_CALL_RVA + 5)),
      '\xe8' + u32(block + 768 - (scene + ANIM_BUBBLE_CALL_RVA + 5)))]
    for rva, opcode, offset in ANIM_FADE_FLOAT_SITES:
        sites.append((rva, opcode + u32(scene + ANIM_FADE_FLOAT_RVA), opcode + u32(block + offset)))
    for rva, opcode in ANIM_SCHEDULE_SITES:
        sites.append((rva, opcode + u32(scene + ANIM_SCHEDULE_RVA), opcode + u32(block + 44)))
    for (rva, stock), offset in ((ANIM_FADE_IN_SITE, 896), (ANIM_FADE_OUT_SITE, 960)):
        sites.append((rva, stock, '\xe8' + u32(block + offset - (scene + rva + 5)) + '\x90' * (len(stock) - 5)))
    rva, stock = ANIM_LOOP_SITE
    sites.append((rva, stock, '\xe9' + u32(block + 1024 - (scene + rva + 5)) + '\x90' * (len(stock) - 5)))
    rva, stock = ANIM_HOLD_SITE
    sites.append((rva, stock, '\xe9' + u32(block + 1152 - (scene + rva + 5)) + '\x90' * (len(stock) - 5)))
    rva, stock = ANIM_RAMP_SITE
    sites.append((rva, stock, '\xe9' + u32(block + ANIM_RAMP_HOOK - (scene + rva + 5)) + '\x90' * (len(stock) - 5)))
    rva, opcode = ANIM_FADE_DOUBLE_SITE
    sites.append((rva, opcode + u32(scene + ANIM_FADE_DOUBLE_RVA), opcode + u32(block + 24)))
    for rva, opcode in ANIM_FADE_LIMIT_SITES:
        sites.append((rva, opcode + chr(ANIM_FADE_STEPS), opcode + chr(limit)))
    return sites


BACKGROUND_PREF = 'lowerBackgroundFps'
BACKGROUND_FRAME_MS = 66      # 15 fps
BACKGROUND_DELAY = 1.0        # seconds without focus before slowing down
BACKGROUND_POLL = 0.15


def _drawn_frame_ms(ms):
    """Milliseconds between drawn frames right now."""
    return max(ms, BACKGROUND_FRAME_MS) if _LIVE.get('inBackground') else ms


def set_background(background):
    """Draw at 15 fps (or go back). Only data is written, so any thread may call this."""
    if bool(_LIVE.get('inBackground')) == bool(background):
        return False
    _LIVE['inBackground'] = bool(background)
    block, rate = _LIVE.get('animationTimingBlock'), _LIVE.get('animationFps')
    if not block or not rate or not _LIVE.get('animationTimingBytes'):
        return False
    import ctypes
    parameters = _animation_parameters(rate[0], rate[1], block, _drawn_frame_ms(rate[1]))
    ctypes.memmove(block + 36, parameters[36:44], 8)
    logger.info('t5de: %s', 'in the background - drawing at 15 fps' if background else 'in front again - full frame rate')
    return True


def background_wanted(focused, lostSince, now, enabled):
    """(background now, new lostSince) for one look at the foreground window."""
    if focused or not enabled:
        return (False, None)
    if lostSince is None:
        return (False, now)
    return (now - lostSince >= BACKGROUND_DELAY, lostSince)


def _focus_loop():
    import ctypes, time as _time
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    me = ctypes.windll.kernel32.GetCurrentProcessId()
    lostSince = None
    failures = 0
    while failures < 5:
        _time.sleep(BACKGROUND_POLL)
        try:
            window = user32.GetForegroundWindow()
            if not window:
                continue      # no foreground window for a moment while switching
            owner = ctypes.c_uint32(0)
            user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(owner))
            try:
                enabled = bool(_LIVE['serviceProvider'].prefService.getPref(BACKGROUND_PREF))
            except Exception:
                enabled = True
            wanted, lostSince = background_wanted(owner.value == me, lostSince, _time.time(), enabled)
            set_background(wanted)
            failures = 0
        except Exception:
            failures += 1
            logger.exception('t5de: background frame rate failed')
    set_background(False)


def start_background_fps():
    if _LIVE.get('backgroundFps'):
        return
    _LIVE['backgroundFps'] = True
    import thread
    thread.start_new_thread(_focus_loop, ())


def _apply_catchup_limit(kernel32, module, ms):
    """Let slow frames catch up on 165 ms of animation at every rate, as at 30 fps."""
    import ctypes
    steps = max(5, ANIM_CATCHUP_MS // ms)
    before = _LIVE.get('animationCatchup') or 5
    for rva, opcode, stock in ANIM_CATCHUP_SITES:
        old = opcode + chr(before) + stock[1:]
        new = opcode + chr(steps) + stock[1:]
        if ctypes.string_at(module + rva, len(old)) != old:
            logger.info('t5de: unexpected zero.dll bytes at %#x - catch-up limit left alone', rva)
            return False
        oldProtect = ctypes.c_uint32(0)
        if not kernel32.VirtualProtect(module + rva, len(new), 0x40, ctypes.byref(oldProtect)):
            logger.info('t5de: could not unlock zero.dll at %#x', rva)
            return False
        ctypes.memmove(module + rva, new, len(new))
        kernel32.VirtualProtect(module + rva, len(new), oldProtect.value, ctypes.byref(oldProtect))
    _LIVE['animationCatchup'] = steps
    return True


def _apply_animation_timing(kernel32, scene, fps, ms):
    """Keep delays, loops, fades, gaze and blinking at their 30 fps speed."""
    import ctypes
    kernel32.VirtualAlloc.restype = ctypes.c_void_p
    kernel32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32]
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.FlushInstructionCache.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    block = _LIVE.get('animationTimingBlock')
    installed = _LIVE.get('animationTimingBytes')
    if not block:
        block = kernel32.VirtualAlloc(None, 4096, 0x3000, 0x40)  # commit+reserve, RWX
        if not block:
            logger.info('t5de: no memory for the animation timing hooks')
            return False
        _LIVE['animationTimingBlock'] = block
        for offset, code in _animation_hook_code(block, scene):
            ctypes.memmove(block + offset, code, len(code))
    sites = _animation_patch_sites(block, scene, fps)
    for index, (rva, stock, patched) in enumerate(sites):
        expected = installed[index] if installed else stock
        if ctypes.string_at(scene + rva, len(stock)) != expected:
            logger.info('t5de: unexpected SceneWindow.dll bytes at %#x - animation timing not scaled', rva)
            return False
    opened = []
    try:
        for rva, stock, patched in sites:
            oldProtect = ctypes.c_uint32(0)
            if not kernel32.VirtualProtect(scene + rva, len(patched), 0x40, ctypes.byref(oldProtect)):
                logger.info('t5de: could not unlock SceneWindow.dll at %#x - animation timing not scaled', rva)
                return False
            opened.append((scene + rva, len(patched), oldProtect.value))
        _LIVE['animationFps'] = (fps, ms)
        parameters = _animation_parameters(fps, ms, block, _drawn_frame_ms(ms))
        ctypes.memmove(block, parameters, len(parameters))
        for rva, stock, patched in sites:
            ctypes.memmove(scene + rva, patched, len(patched))
        _LIVE['animationTimingBytes'] = [patched for rva, stock, patched in sites]
    finally:
        for address, size, protect in reversed(opened):
            kernel32.VirtualProtect(address, size, protect, ctypes.byref(ctypes.c_uint32(0)))
        kernel32.FlushInstructionCache(kernel32.GetCurrentProcess(), None, 0)
    logger.info('t5de: animation timing scaled for %r fps (delays/loops/fades/gaze/blink/bubbles at 30 fps speed)', fps)
    return True


def apply_frame_rate():
    """Write the preferred frame rate into zero.dll's loaded image.

    The 60 fps values are also patched into the file by FrameRatePatch, but the
    Settings > Advanced selector (`frameRateLimit`) has to change them at runtime.
    Three values have to move together: millisecondsPerFrame (the frame budget and the
    per-frame animation step), secondsPerFrame (the effect step) and the 33.0f literal
    FrameIntervalMaker divides elapsed time by to count animation steps. The exported
    globals sit in zero.dll's read-only .rdata, so each page is made writable for the
    write and restored afterwards.
    """
    try:
        import ctypes
        import struct as _struct
    except Exception:
        logger.exception('t5de: ctypes unavailable')
        return
    fps = _frame_rate_from_pref()
    ms = max(1, int(1000 // fps))
    seconds = ms / 1000.0
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        kernel32.GetProcAddress.restype = ctypes.c_void_p
        kernel32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        kernel32.VirtualProtect.restype = ctypes.c_int
        kernel32.VirtualProtect.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                            ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
        module = kernel32.GetModuleHandleW(u'zero.dll')
        if not module:
            logger.info('t5de: zero.dll is not loaded - frame rate %r not applied', fps)
            return
        millisecondsAddress = kernel32.GetProcAddress(module, '?millisecondsPerFrame@@3IB')
        secondsAddress = kernel32.GetProcAddress(module, '?secondsPerFrame@@3MB')
        if not millisecondsAddress or not secondsAddress:
            logger.info('t5de: zero.dll frame symbols missing - frame rate %r not applied', fps)
            return
        literalAddress = module + ZERO_FRAME_LITERAL_RVA
        PAGE_READWRITE = 0x04
        for address, payload in ((millisecondsAddress, _struct.pack('<I', ms)),
                                 (secondsAddress, _struct.pack('<f', seconds)),
                                 (literalAddress, _struct.pack('<f', float(ms)))):
            oldProtect = ctypes.c_uint32(0)
            if not kernel32.VirtualProtect(address, len(payload), PAGE_READWRITE, ctypes.byref(oldProtect)):
                logger.info('t5de: could not make zero.dll writable at %r (left at %r fps)', address, fps)
                return
            try:
                ctypes.memmove(address, payload, len(payload))
            finally:
                kernel32.VirtualProtect(address, len(payload), oldProtect.value, ctypes.byref(oldProtect))
        # SceneWindow.dll eases the camera once per frame with fixed factors (0.4 for
        # heading/pitch/zoom/position, 0.1 for the focus lerp) and runs the chase for a
        # fixed 59 frames. At another frame rate that changes how fast the camera moves,
        # so rescale the factors to keep the 30 fps wall-clock speed:
        #     f(rate) = 1 - (1 - f30) ** (30 / rate)
        # The factors are loaded through absolute addresses inside the code, so those
        # operands are redirected once to a small buffer whose floats are rewritten here.
        scene = kernel32.GetModuleHandleW(u'SceneWindow.dll')
        if not scene:
            logger.info('t5de: SceneWindow.dll is not loaded - camera speed not scaled')
            return
        ratio = 30.0 / float(fps)
        fast = 1.0 - (1.0 - SCENE_CAMERA_FAST_EASE) ** ratio
        slow = 1.0 - (1.0 - SCENE_CAMERA_SLOW_EASE) ** ratio
        buffer = _LIVE.get('frameRateFactorBuffer')
        if buffer is None:
            buffer = ctypes.create_string_buffer(8)
            _LIVE['frameRateFactorBuffer'] = buffer
        bufferAddress = ctypes.addressof(buffer)
        ctypes.memmove(bufferAddress, _struct.pack('<f', fast), 4)
        ctypes.memmove(bufferAddress + 4, _struct.pack('<f', slow), 4)
        PAGE_EXECUTE_READWRITE = 0x40
        if not _LIVE.get('frameRateCameraRedirected'):
            redirected = True
            for site in SCENE_CAMERA_FAST_SITES + (SCENE_CAMERA_SLOW_SITE,):
                oldProtect = ctypes.c_uint32(0)
                if not kernel32.VirtualProtect(scene + site, 4, PAGE_EXECUTE_READWRITE, ctypes.byref(oldProtect)):
                    logger.info('t5de: could not patch a camera easing operand at %r', scene + site)
                    redirected = False
                    continue
                try:
                    target = bufferAddress + 4 if site == SCENE_CAMERA_SLOW_SITE else bufferAddress
                    ctypes.memmove(scene + site, _struct.pack('<I', target), 4)
                finally:
                    kernel32.VirtualProtect(scene + site, 4, oldProtect.value, ctypes.byref(oldProtect))
            _LIVE['frameRateCameraRedirected'] = redirected
        chase = int(round(SCENE_CHASE_FRAMES * float(fps) / 30.0))
        for site in SCENE_CHASE_SITES:
            oldProtect = ctypes.c_uint32(0)
            if not kernel32.VirtualProtect(scene + site, 4, PAGE_EXECUTE_READWRITE, ctypes.byref(oldProtect)):
                logger.info('t5de: could not patch the camera chase counter at %r', scene + site)
                continue
            try:
                ctypes.memmove(scene + site, _struct.pack('<I', chase), 4)
            finally:
                kernel32.VirtualProtect(scene + site, 4, oldProtect.value, ctypes.byref(oldProtect))
        logger.info('t5de: frame rate set to %r fps (%r ms/frame); camera easing %.4f/%.4f per frame, chase %r frames',
                    fps, ms, fast, slow, chase)
        if _apply_animation_timing(kernel32, scene, fps, ms):
            _apply_catchup_limit(kernel32, module, ms)
    except Exception:
        logger.exception('t5de: could not apply the frame rate')
    return

MEMORY_PREF = 'showMemoryUsage'
MEMORY_INTERVAL = 3.0
MEMORY_WARN = 0.85            # share of the address space
MEMORY_REARM = 0.75
MEMORY_SUFFIX = re.compile(u'  \\|  Memory [0-9.]+ / [0-9.]+ GB$')


def address_space():
    """(used, total) bytes of this process's address space: what a 32-bit client runs out of."""
    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_uint32), ('dwMemoryLoad', ctypes.c_uint32)] + [(name, ctypes.c_uint64) for name in (
         'ullTotalPhys', 'ullAvailPhys', 'ullTotalPageFile', 'ullAvailPageFile',
         'ullTotalVirtual', 'ullAvailVirtual', 'ullAvailExtendedVirtual')]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return (0, 0)
    return (status.ullTotalVirtual - status.ullAvailVirtual, status.ullTotalVirtual)


def memory_title(title, used, total, show):
    """The window title with (or without) the memory readout."""
    base = MEMORY_SUFFIX.sub(u'', title)
    if not show or not total:
        return base
    return u'%s  |  Memory %.1f / %.1f GB' % (base, used / 1073741824.0, total / 1073741824.0)


def memory_warning_due(used, total, warned):
    """(warn now, new warned flag): once per climb above the limit."""
    share = float(used) / total if total else 0.0
    if not warned and share >= MEMORY_WARN:
        return (True, True)
    return (False, warned and share >= MEMORY_REARM)


MEMORY_LOG_EVERY = 100         # readings: about 5 minutes
MEMORY_OBJECTS_EVERY = 600     # about 30 minutes


def memory_regions():
    """[(size, state, type, protection)] of every used or free block of this process."""
    import ctypes

    class REGION(ctypes.Structure):
        _fields_ = [('base', ctypes.c_size_t), ('allocation', ctypes.c_size_t), ('allocationProtect', ctypes.c_uint32),
         ('size', ctypes.c_size_t), ('state', ctypes.c_uint32), ('protect', ctypes.c_uint32), ('type', ctypes.c_uint32)]

    query = ctypes.windll.kernel32.VirtualQuery
    query.argtypes = [ctypes.c_size_t, ctypes.POINTER(REGION), ctypes.c_size_t]
    query.restype = ctypes.c_size_t
    region, address, found = REGION(), 0, []
    limit = 1 << (8 * ctypes.sizeof(ctypes.c_void_p))
    while address < limit and query(address, ctypes.byref(region), ctypes.sizeof(region)) and region.size:
        found.append((region.size, region.state, region.type, region.allocationProtect))
        address = region.base + region.size
    return found


def memory_breakdown(regions):
    """One log line: what the address space is spent on, in MB."""
    names = ('private', 'graphics', 'reserved', 'mapped', 'files', 'free', 'largest free')
    total = dict.fromkeys(names, 0)
    sizes = {}
    for size, state, kind, protect in regions:
        if state == 0x10000:                      # MEM_FREE
            total['free'] += size
            total['largest free'] = max(total['largest free'], size)
        elif state == 0x2000:                     # MEM_RESERVE: taken, not in use
            total['reserved'] += size
        elif kind == 0x1000000:                   # MEM_IMAGE: program files
            total['files'] += size
        elif kind == 0x40000:                     # MEM_MAPPED
            total['mapped'] += size
        else:
            total['graphics' if protect & 0x400 else 'private'] += size   # 0x400: write-combined
            step = 1 << (int(size) >> 12).bit_length()
            sizes[step] = sizes.get(step, 0) + size
    top = sorted(sizes.items(), key=lambda item: -item[1])[:5]
    return '%s; private by block size (up to KB: MB) %s' % (
        ', '.join('%s %d' % (name, total[name] >> 20) for name in names),
        ', '.join('%d: %d' % (step * 4, size >> 20) for step, size in top))


def object_breakdown():
    """The most common Python objects, to spot something that only ever grows."""
    import gc
    counts = {}
    objects = gc.get_objects()
    for item in objects:
        name = type(item).__name__
        counts[name] = counts.get(name, 0) + 1
    total = len(objects)
    del objects
    return '%d: %s' % (total, ', '.join('%s %d' % (name, count) for count, name in
                                        sorted(((count, name) for name, count in counts.items()), reverse=True)[:12]))


def log_memory(reading):
    """Write what uses the memory to the log now and then."""
    import ctypes, threading
    if reading % MEMORY_LOG_EVERY == 20:
        kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
        process = ctypes.c_void_p(kernel32.GetCurrentProcess())
        handles = ctypes.c_uint32()
        kernel32.GetProcessHandleCount(process, ctypes.byref(handles))
        logger.info('t5de: memory (MB): %s; handles %d, gdi %d, windows %d, python threads %d',
                    memory_breakdown(memory_regions()), handles.value, user32.GetGuiResources(process, 0),
                    user32.GetGuiResources(process, 1), threading.activeCount())
    if reading % MEMORY_OBJECTS_EVERY == 20:
        logger.info('t5de: python objects: %s', object_breakdown())


def _main_window_title(user32, cached):
    """(hwnd, title) of the client's main window, or (None, u'')."""
    import ctypes

    def text(hwnd):
        # reads the stored caption without sending a message to the window's thread
        buf = ctypes.create_unicode_buffer(512)
        user32.InternalGetWindowText(ctypes.c_void_p(hwnd), buf, 512)
        return buf.value

    def is_main(title):
        return MEMORY_SUFFIX.sub(u'', title).endswith(u' - IMVU')

    if cached and user32.IsWindow(ctypes.c_void_p(cached)):
        title = text(cached)
        if is_main(title):
            return (cached, title)
    found = []
    pid = ctypes.windll.kernel32.GetCurrentProcessId()

    def visit(hwnd, _):
        owner = ctypes.c_uint32(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            title = text(hwnd)
            if is_main(title):
                found.append((hwnd, title))
                return 0
        return 1

    proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(visit)
    user32.EnumWindows(proc, None)
    return found[0] if found else (None, u'')


def _memory_loop():
    import ctypes, time as _time
    user32 = ctypes.windll.user32
    hwnd = None
    warned = False
    failures = 0
    reading = 0
    while failures < 5:
        _time.sleep(MEMORY_INTERVAL)
        reading += 1
        try:
            log_memory(reading)
        except Exception:
            logger.exception('t5de: memory log failed')
        try:
            used, total = address_space()
            try:
                show = bool(_LIVE['serviceProvider'].prefService.getPref(MEMORY_PREF))
            except Exception:
                show = True
            hwnd, title = _main_window_title(user32, hwnd)
            if hwnd:
                wanted = memory_title(title, used, total, show)
                if wanted != title:
                    # WM_SETTEXT, SMTO_ABORTIFHUNG: never wait long for a busy main thread
                    user32.SendMessageTimeoutW(ctypes.c_void_p(hwnd), 0x000C, None, ctypes.c_wchar_p(wanted), 2, 500, None)
            warn, warned = memory_warning_due(used, total, warned)
            if warn:
                logger.warning('t5de: memory is nearly full: %d of %d MB', used >> 20, total >> 20)
                request_dialog({'title': u'Memory almost full',
                   'text': u'IMVU is using %.1f of the %.1f GB it can use, and may crash when it runs out.<br><br>Close a room, or restart IMVU.' % (used / 1073741824.0, total / 1073741824.0),
                   'buttons': [{'name': u'OK', 'value': 'OK', 'tabindex': 1}]})
            failures = 0
        except Exception:
            failures += 1
            logger.exception('t5de: memory display failed')


def start_memory_display():
    """Show address-space use in the title bar and warn before it runs out."""
    if _LIVE.get('memoryDisplay'):
        return
    _LIVE['memoryDisplay'] = True
    import thread
    thread.start_new_thread(_memory_loop, ())


def watch_frame_rate_pref():
    """Re-apply the frame rate as soon as Settings > Advanced changes frameRateLimit."""
    serviceProvider = _LIVE.get('serviceProvider')
    if serviceProvider is None:
        return
    if _LIVE.get('frameRateWatcher'):
        return
    prefService = getattr(serviceProvider, 'prefService', None)
    eventBus = getattr(serviceProvider, 'eventBus', None)
    if prefService is None or eventBus is None:
        return

    def _changed(event):
        apply_frame_rate()

    eventBus.register(prefService, 'PrefChanged-' + FRAME_RATE_PREF, _changed)
    _LIVE['frameRateWatcher'] = _changed
    logger.info('t5de: watching the %s preference', FRAME_RATE_PREF)
    return


def tune_asset_cache(limitBytes=None):
    """Raise the client's extracted-texture cache budget; returns the new size or None.

    `imvu.cfl.AssetCache` is a LimitedSizeCache over `cacheFileSystem/assets`, and the
    client sets its budget to 250 MB during startup. Shrinking is never done here: a user
    who set something bigger keeps it. Safe to call repeatedly - the startup order makes
    the client's own `setMaxSize(262144000)` land *after* login, so this has to be
    re-asserted once the app is fully up (see maintain_cache_once).
    """
    serviceProvider = _LIVE.get('serviceProvider')
    if serviceProvider is None:
        return
    else:
        try:
            cache = getattr(serviceProvider, 'assetCache', None)
        except Exception:
            logger.exception('t5de: no asset cache service')
            return
        else:
            if cache is None:
                return
            target = int(limitBytes or ASSET_CACHE_BYTES)
            try:
                before = cache.maxSize
            except Exception:
                before = None
            else:
                if before is not None and before != 'inf' and before >= target:
                    logger.info('t5de: asset cache budget already %r bytes', before)
                    return before

            try:
                cache.setMaxSize(target)
                after = cache.maxSize
            except Exception:
                logger.exception('t5de: could not raise the asset cache budget')
                return

        logger.info('t5de: asset cache budget %r -> %r bytes (%r MB)', before, after, int(after) // 1048576 if after and after != 'inf' else 'inf')
        return after


def log_patch_health():
    """Log whether both halves are really installed (a half-install looks like "no feature")."""
    try:
        import sys
        kit = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'IMVUClient', '_t5de_kit')
        if kit not in sys.path:
            sys.path.append(kit)
        import verify
    except Exception:
        logger.exception('t5de: verify module unavailable')
        return None
    try:
        report = verify.health()
        logger.info('t5de: %s', verify.summary(report))
        for problem in report.get('problems') or []:
            logger.info('t5de: patch health problem: %s', problem)
        return report
    except Exception:
        logger.exception('t5de: patch health check failed')
        return None


def maintain_cache_once():
    """Trim the asset caches to the size/TTL budget; safe to call repeatedly."""
    try:
        tune_asset_cache()
    except Exception:
        logger.exception('t5de: could not tune the asset cache')

    module = _cache_policy_module()
    if module is None:
        return
    else:
        try:
            config = module.load_config()
            stats = module.prune(config)
            logger.info('t5de: cache policy: %s', module.describe(stats))
            if stats.get('failed'):
                logger.info('t5de: cache policy could not remove %r file(s)', stats['failed'])
            return stats
        except Exception:
            logger.exception('t5de: cache pruning failed')
            return

        return


def start_cache_maintenance(intervalHours=6, firstDelaySeconds=90):
    """Prune the caches at login and every few hours, off the main thread."""

    def _loop():
        import time as _t
        try:
            _t.sleep(firstDelaySeconds)
        except Exception:
            pass
        else:
            while True:
                try:
                    maintain_cache_once()
                except Exception:
                    logger.exception('t5de: cache maintenance failed')
                else:
                    try:
                        _t.sleep(max(1, int(intervalHours)) * 3600)
                    except Exception:
                        return

    try:
        import thread
        if not _LIVE.get('cacheMaintenance'):
            _LIVE['cacheMaintenance'] = True
            thread.start_new_thread(_loop, ())
            logger.info('t5de: cache maintenance started (every %d h, first in %d s)', intervalHours, firstDelaySeconds)
    except Exception:
        logger.exception('t5de: could not start cache maintenance')


def buddy_cids():
    """Friend ids from the client's own buddy state (cached for a few minutes)."""
    now = time.time()
    cached = _LIVE.get('buddyCache')
    if cached and now - cached[0] < 300:
        return cached[1]
    else:
        friends = set()
        try:
            path = os.path.join(_t5de_user_dir(), '_buddyState.pickle')
            handle = open(path, 'rb')
            try:
                data = pickle.load(handle)
            finally:
                handle.close()

            for value in (data or {}).values():
                state = value[1] if isinstance(value, (list, tuple)) and len(value) > 1 else value
                groups = state.get('buddy_list') if isinstance(state, dict) else None
                for bucket, ids in (groups or {}).items():
                    if 'friend' not in str(bucket).lower():
                        continue
                    for cid in ids or []:
                        try:
                            friends.add(int(cid))
                        except (TypeError, ValueError):
                            continue

        except Exception:
            logger.exception('t5de: could not read the buddy list')

        _LIVE['buddyCache'] = (
         now, friends)
        logger.info('t5de: %d friends loaded for live-room badges', len(friends))
        return friends


def live_room_details(instanceIds):
    """Presenter faces and friend counts for the live tiles.

    Never blocks the interface: it answers from the occupant cache and starts a background
    read for rooms that were not walked yet, so the next poll has something to show.
    """
    friends = buddy_cids()
    details = {}
    for instance in instanceIds or []:
        inst = str(instance)
        roster = get_room_occupants_cached(inst)
        presenters = []
        friendCount = 0
        if roster:
            for person in roster[:4]:
                info = fetch_user_doc(person.get('userId'))
                userId = person.get('userId')
                isFriend = userId in friends
                if isFriend:
                    friendCount += 1
                presenters.append({'userId': userId, 'name': info.get('name') or person.get('name') or '', 
                   'image': info.get('image') or '', 
                   'friend': bool(isFriend)})

            for person in roster[4:]:
                if person.get('userId') in friends:
                    friendCount += 1

        else:
            refresh_room_occupants_async(inst)
        details[inst] = {'presenters': presenters, 'friend_count': friendCount, 'favorite': bool(is_favorite(inst)), 
           'ready': roster is not None}

    return details


WHISPER_PREFIX = '*t5de:whisper '

def whisper_envelope(toCid, body):
    """The wire form of a whisper: an addressed protocol line on the room channel."""
    import json as _json
    return WHISPER_PREFIX + _json.dumps({'to': int(toCid), 'text': body})


def parse_whisper(text):
    """(toCid, body) for a whisper envelope, else None."""
    if not isinstance(text, basestring) or not text.startswith(WHISPER_PREFIX):
        return
    import json as _json
    try:
        data = _json.loads(text[len(WHISPER_PREFIX):])
    except Exception:
        logger.info('t5de: malformed whisper envelope: %s', _t5de_hidden(text))
        return

    if not hasattr(data, 'get'):
        return
    else:
        try:
            toCid = int(data.get('to'))
        except (TypeError, ValueError):
            return
        else:
            body = data.get('text')
            if body is None:
                return

        return (
         toCid, body)


def my_cid():
    auth = _LIVE.get('auth') or ()
    try:
        return int(auth[0])
    except (IndexError, TypeError, ValueError):
        return 0


def note_whisper(instanceId, fromCid):
    """Remember who whispered last, for /r."""
    whispers = _LIVE.setdefault('whispers', {})
    whispers[str(instanceId)] = {'lastFrom': fromCid}


def last_whisper_from(instanceId):
    whispers = _LIVE.get('whispers') or {}
    return (whispers.get(str(instanceId)) or {}).get('lastFrom')


def resolve_participant(instanceId, who):
    """A participant id from a room roster, given a cid or (part of) an avatar name."""
    if not who:
        return
    else:
        text = str(who).strip().lstrip('@')
        if text.isdigit():
            return int(text)
        roster = get_room_occupants_cached(instanceId) or []
        lowered = text.lower()
        for person in roster:
            name = str(person.get('name') or '').lower()
            if name == lowered:
                return person.get('userId')

        for person in roster:
            name = str(person.get('name') or '').lower()
            if name.startswith(lowered):
                return person.get('userId')

        return


def whisper_command(instanceId, text):
    """Parse `/w`, `/whisper` and `/r` from the chat input.

    Returns (targetCid, body) when it is a whisper that can be sent, ('', body) when the
    target could not be resolved (so the caller can report it), or None when the line is
    not a whisper at all.
    """
    if not isinstance(text, basestring):
        return
    else:
        stripped = text.strip()
        lowered = stripped.lower()
        for prefix in ('/w ', '/whisper ', '/wh '):
            if lowered.startswith(prefix):
                rest = stripped[len(prefix):].strip()
                if not rest:
                    return ('', '')
                parts = rest.split(None, 1)
                target = parts[0]
                body = parts[1] if len(parts) > 1 else ''
                if not body:
                    return ('', '')
                cid = resolve_participant(instanceId, target)
                return (
                 cid or '', body)

        if lowered == '/r' or lowered.startswith('/r '):
            body = stripped[3:].strip()
            if not body:
                return ('', '')
            cid = last_whisper_from(instanceId)
            return (
             cid or '', body)
        return


def prepare_outgoing(instanceId, data, text):
    """Decide what an outgoing live-room line becomes.

    Returns (action, payload) where action is one of:
      'im'        - payload is (targetCid, body); send it as a real IM (private, no leak)
      'drop'      - swallow the line (a whisper we cannot address)
      'untouched' - not a whisper, publish as it is (ordinary room chat)

    A live room has no chat service, so a "whisper" published on its channel is not private:
    other clients render the raw text (this happened - the recipient saw
    `*t5de:whisper {...}` as a normal message). Both the classic whisper UI and our `/w`
    therefore go out through IMVU's conversations API instead, which is private by
    construction and reaches Desktop and mobile.
    """
    if not hasattr(data, 'get'):
        return ('untouched', data)
    else:
        command = whisper_command(instanceId, text)
        if command is not None:
            target, body = command
            if not target:
                return ('drop', data)
            return ('whisper', (target, body))
        try:
            toCid = int(data.get('to') or 0)
        except (TypeError, ValueError):
            toCid = 0
        else:
            if toCid and isinstance(text, basestring) and not text.lstrip().startswith('*'):
                return ('whisper', (toCid, text))

        return (
         'untouched', data)


CONVERSATIONS_URL = 'https://api.imvu.com/user/user-%s/conversations'
USER_URL = 'https://api.imvu.com/user/user-%s'

def _t5de_sign_get(url, query=''):
    """Signed GET (classic signing covers the query string)."""
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    if not network or not auth:
        return (None, None)
    import urllib2 as _u2
    full = url if not query else '%s?%s' % (url, query)
    headers = _t5de_auth_headers(auth, query)
    data, _info, status = network._downloadUrl(_u2.Request(full), headers)
    return (
     status, data)


def _t5de_json_request(url, auth, payload=None):
    """Signed request with an explicit JSON content type.

    `network._generateRestRequest()` returns a plain `urllib2.Request`, whose default
    Content-Type is `application/x-www-form-urlencoded`; the REST services answer
    **415 Unsupported Media Type** for that (this is what made whispers look sent but
    never arrive). Setting the header on the request is enough - the transport passes the
    request object straight to urllib2.
    """
    import json as _json
    network = _LIVE.get('network')
    body = None
    if payload is not None:
        body = _json.dumps(payload)
    req, headers = network._generateRestRequest(url, auth, body)
    try:
        req.add_header('Content-Type', 'application/json')
        req.add_header('Accept', 'application/json')
    except Exception:
        logger.exception('t5de: could not set the JSON headers on %r', url)

    data, _info, status = network._downloadUrl(req, headers)
    return (
     status, data)


def _t5de_post_json(url, payload):
    """Signed POST with a JSON body (same signing path as the experience actions)."""
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    if not network or not auth:
        return (None, None)
    return _t5de_json_request(url, auth, payload)


def conversations_url(userId=None):
    return CONVERSATIONS_URL % (userId or my_cid())


def send_desktop_whisper(toCid, text):
    """Send a real IM through the conversations API (reaches Desktop and mobile).

    IMVU Desktop builds this request as
        myself.searchEdgeCollection('conversations').create({participants, payloads})
    i.e. POST user/<cid>/conversations with the participants and a text payload, which is
    what the messaging service turns into a normal conversation message.
    """
    try:
        payload = {'participants': [USER_URL % int(toCid)], 'payloads': [{'type': 'text', 'content': text}]}
        status, data = _t5de_post_json(conversations_url(), payload)
        logger.info('t5de: desktop whisper to %r -> %r %r', toCid, status, str(data)[:500])
        return status == 200
    except Exception:
        logger.exception('t5de: desktop whisper to %r failed', toCid)
        return False


def _t5de_documents(data):
    """(root data, relations, denormalized map) from a REST document."""
    import json as _json
    doc = _json.loads(data)
    denorm = doc.get('denormalized') or {}
    root = denorm.get(doc.get('id')) or {}
    return (
     root.get('data') or {}, root.get('relations') or {}, denorm, doc)


def probe_conversations(limit=5):
    """Log the shape of the account's conversations (used to wire replies)."""
    try:
        status, data = _t5de_sign_get(conversations_url(), 'limit=%d' % int(limit))
        logger.info('t5de: conversations -> %r (%d bytes)', status, len(data or ''))
        if status != 200 or not data:
            return
        rdata, rels, denorm, doc = _t5de_documents(data)
        items = rdata.get('items') or []
        logger.info('t5de: conversations data keys=%r items=%d', sorted(rdata.keys()), len(items))
        for item in items[:limit]:
            node = denorm.get(item) or {}
            d = node.get('data') or {}
            r = node.get('relations') or {}
            logger.info('t5de: conversation %r data=%r rels=%r', str(item).rsplit('/', 1)[(-1)], dict((
             k in d and k, d.get(k)) for k in ('id', 'unread', 'updated_at', 'participants')), sorted(r.keys()))
            for rel in ('participants', 'messages', 'last_message'):
                target = r.get(rel)
                if target:
                    logger.info('t5de: conversation %r %s -> %r', str(item).rsplit('/', 1)[(-1)], rel, str(target)[:200])

        return (
         denorm, items)
    except Exception:
        logger.exception('t5de: conversations probe failed')
        return

    return


def read_desktop_messages(fromCid=None, limit=5):
    """Fetch (and log) the newest messages of the conversation with a user."""
    try:
        probe = probe_conversations(limit=10)
        if not probe:
            return []
        denorm, items = probe
        for item in items:
            node = denorm.get(item) or {}
            rels = node.get('relations') or {}
            participants = rels.get('participants') or []
            if isinstance(participants, basestring):
                participants = [
                 participants]
            names = (' ').join(str(p) for p in participants)
            if fromCid and 'user-%s' % fromCid not in names and str(fromCid) not in names:
                continue
            messages = rels.get('messages')
            logger.info('t5de: reading messages of %r (%r)', str(item)[:120], str(messages)[:120])
            if not messages:
                continue
            status, data = _t5de_sign_get(messages, 'limit=%d' % int(limit))
            logger.info('t5de: messages -> %r (%d bytes)', status, len(data or ''))
            if status != 200 or not data:
                continue
            mdata, mrels, mdenorm, _doc = _t5de_documents(data)
            mitems = mdata.get('items') or []
            logger.info('t5de: messages items=%d data keys=%r', len(mitems), sorted(mdata.keys()))
            parsed = []
            for mitem in mitems:
                mnode = mdenorm.get(mitem) or {}
                md = mnode.get('data') or {}
                logger.info('t5de: message %r keys=%r data=%r', str(mitem).rsplit('/', 1)[(-1)], sorted(md.keys()), _t5de_hidden(str(md)))
                parsed.append(md)

            return parsed

        return []
    except Exception:
        logger.exception('t5de: reading desktop messages failed')
        return []


def desktop_whisper_command(instanceId, text):
    """`/wm <target> <text>` - a whisper that goes out over the IM network."""
    if not isinstance(text, basestring):
        return
    else:
        stripped = text.strip()
        for prefix in ('/wm ', '/message ', '/dm '):
            if stripped.lower().startswith(prefix):
                rest = stripped[len(prefix):].strip()
                if not rest:
                    return ('', '')
                parts = rest.split(None, 1)
                body = parts[1] if len(parts) > 1 else ''
                if not body:
                    return ('', '')
                return (resolve_participant(instanceId, parts[0]) or '', body)

        return


def _t5de_handle_incoming_im(payload):
    """Show an IM that arrived from Desktop/mobile as a whisper in the current live room."""
    try:
        fromCid = None
        if hasattr(payload, 'get'):
            fromCid = payload.get('from') or payload.get('from_id')
        logger.info('t5de: incoming IM signal from %r (%s)', fromCid, _t5de_hidden(payload))
        if not fromCid:
            return
        messages = read_desktop_messages(fromCid, limit=3)
        texts = []
        for message in messages:
            payloads = message.get('payloads') or []
            for entry in payloads:
                if isinstance(entry, dict) and entry.get('type') == 'text' and entry.get('content'):
                    texts.append(entry.get('content'))

        if not texts:
            logger.info('t5de: IM from %r had no text payload to show', fromCid)
            return
        _t5de_show_incoming_whisper(fromCid, texts[(-1)])
    except Exception:
        logger.exception('t5de: could not show the incoming IM')

    return


def _t5de_show_incoming_whisper(fromCid, body):
    """Put a received IM into the live-room chat as a whisper line."""
    try:
        import time as _time, im.common
        instance = _LIVE.get('currentRoom') or ''
        dispatcher = get_live_dispatcher(instance)
        if dispatcher is None:
            logger.info('t5de: no live room open, IM from %r not shown in chat', fromCid)
            return False
        msg = im.common.ImMessage(message=u'(whisper) %s' % body, timestamp=_time.time(), fromId=int(fromCid), toId=0, isMacroExpansionMsg=False)
        dispatcher.notifyNewMessage(msg)
        note_whisper(instance, int(fromCid))
        logger.info('t5de: IM from %r shown as whisper: %s', fromCid, _t5de_hidden(body))
        return True
    except Exception:
        logger.exception('t5de: could not display the incoming IM')
        return False

    return


def probe_live_room_chat(instanceId=None):
    """Dump what a live room offers for chat: its relations, and any chat/IMQ queue.

    Desktop's live-room chat is a conversation with an `imq_queue` (`getReportChatId()`), so
    the room document (or its hangout experience) may expose a `chat` relation with
    `imq_queue` / `message_mount`. If it does, whispers can be published there and Desktop /
    mobile will render them as whispers, instead of only our own envelope on the scene mount.
    """
    instance = str(instanceId or _LIVE.get('currentRoom') or '')
    if not instance:
        logger.info('t5de: chatprobe needs a live room to be open')
        return
    else:
        try:
            roomUrl = 'https://api.imvu.com/room/room-%s' % instance
            status, _doc, denorm, room = _t5de_get_json(_LIVE.get('network'), _LIVE.get('auth'), roomUrl)
            rdata = (room or {}).get('data') or {}
            rels = (room or {}).get('relations') or {}
            logger.info('t5de: chatprobe room=%r status=%r data keys=%r rels=%r', instance, status, sorted(rdata.keys()), sorted(rels.keys()))
            for key in sorted(rels.keys()):
                logger.info('t5de: chatprobe room relation %r -> %r', key, str(rels[key])[:200])

            candidates = []
            for rel in ('chat', 'hangout_experience', 'media_experience'):
                if rels.get(rel):
                    candidates.append((rel, rels[rel]))

            for label, url in list(candidates):
                try:
                    _s, _d, _den, node = _t5de_get_json(_LIVE.get('network'), _LIVE.get('auth'), url)
                    for rel, target in ((node or {}).get('relations') or {}).items():
                        if 'audience' in str(rel).lower() and target:
                            candidates.append(('%s.%s' % (label, rel), target))

                except Exception:
                    logger.info('t5de: chatprobe could not expand %r', label)

            for label, url in candidates:
                try:
                    _s, _d, _den, node = _t5de_get_json(_LIVE.get('network'), _LIVE.get('auth'), url)
                    data = (node or {}).get('data') or {}
                    nrels = (node or {}).get('relations') or {}
                    logger.info('t5de: chatprobe %s=%r status=%r data keys=%r rels=%r', label, url, _s, sorted(data.keys()), sorted(nrels.keys()))
                    for field in ('imq_queue', 'message_mount', 'state_mount', 'queue',
                                  'chat_id'):
                        if data.get(field):
                            logger.info('t5de: chatprobe %s.%s = %r', label, field, data.get(field))

                    for rel in sorted(nrels.keys()):
                        logger.info('t5de: chatprobe %s relation %r -> %r', label, rel, str(nrels[rel])[:200])
                        if 'chat' in str(rel).lower():
                            try:
                                _s2, _d2, _den2, chatNode = _t5de_get_json(_LIVE.get('network'), _LIVE.get('auth'), nrels[rel])
                                cdata = (chatNode or {}).get('data') or {}
                                crels = (chatNode or {}).get('relations') or {}
                                logger.info('t5de: chatprobe chat doc data=%r rels=%r', str(cdata)[:400], sorted(crels.keys()))
                            except Exception:
                                logger.info('t5de: chatprobe could not read %r', rel)

                except Exception:
                    logger.exception('t5de: chatprobe failed for %r', label)

            return rels
        except Exception:
            logger.exception('t5de: chatprobe failed for %r', instance)
            return

        return


def _xmlrpc_proxy():
    """The client's own XMLRPC server proxy (the only channel this build can write on).

    The classic client has no REST write path at all - `network._generateRestRequest()` is
    used for GETs, and posting to api.imvu.com answers 401 - so messaging has to go through
    the same XMLRPC service the rest of the client uses.
    """
    sp = _LIVE.get('serviceProvider')
    gateway = getattr(sp, 'clientGateway', None) if sp is not None else None
    if gateway is None:
        return
    else:
        return getattr(gateway, '_ClientGateway__clientProxy', None)


def probe_message_rpc():
    """Ask the XMLRPC service which messaging methods exist and log the interesting ones."""
    proxy = _xmlrpc_proxy()
    if proxy is None:
        logger.info('t5de: no xmlrpc proxy available')
        return
    else:
        try:
            methods = proxy.system.listMethods()
        except Exception:
            logger.exception('t5de: system.listMethods is not available')
            methods = None

        if methods:
            names = [ str(m) for m in methods ]
            logger.info('t5de: xmlrpc exposes %d methods', len(names))
            keywords = ('message', 'send', 'chat', 'whisper', 'conversation', 'instant',
                        'im')
            interesting = sorted(m for m in names if any(k in m.lower() for k in keywords))
            for name in interesting[:40]:
                logger.info('t5de: xmlrpc messaging candidate: %s', name)

            if not interesting:
                logger.info('t5de: no messaging-looking methods; first 20 = %r', names[:20])
            return interesting
        for name in ('test.sendMessage', 'test.sendIm', 'test.sendInstantMessage',
                     'message.sendMessage'):
            try:
                result = getattr(getattr(proxy, name.split('.')[0]), name.split('.')[1])({})
                logger.info('t5de: %s -> %r', name, str(result)[:200])
            except Exception as exc:
                logger.info('t5de: %s failed: %r', name, getattr(exc, 'faultString', exc))

        return


def toggle_favorite(instanceId):
    """Star or unstar a room: remembered locally and mirrored to the account's favourites."""
    inst = str(instanceId or '')
    if not inst:
        return
    else:
        try:
            store = _load_store()
            favorites = store.setdefault('favorite', [])
            if inst in favorites:
                favorites.remove(inst)
                state = False
                action = 'removeFavoriteRoom'
            else:
                favorites.append(inst)
                state = True
                action = 'addFavoriteRoom'
            _save_store()
            server = False
            sp = _LIVE.get('serviceProvider')
            gateway = getattr(sp, 'clientGateway', None) if sp is not None else None
            if gateway is not None and hasattr(gateway, action):

                def _mirror():
                    try:
                        getattr(gateway, action)(inst)
                        logger.info('t5de: %s(%r) accepted', action, inst)
                    except Exception:
                        logger.exception('t5de: %s(%r) failed', action, inst)

                try:
                    import thread
                    thread.start_new_thread(_mirror, ())
                    server = True
                except Exception:
                    logger.exception('t5de: could not mirror favourite %r', action)

            logger.info('t5de: favorite %r -> %r (server call=%r)', inst, state, server)
            return state
        except Exception:
            logger.exception('t5de: could not toggle favorite for %r', instanceId)
            return

        return


LIST_QUERY = 'hashtags=&keywords=%(keywords)s&rating=%(rating)s&room_type=%(roomType)s&scene_occupancy_max=%(sceneMax)s&scene_occupancy_min=%(sceneMin)s&total_occupancy_max=250&total_occupancy_min=0'

def _quote(value):
    try:
        import urllib
        return urllib.quote(str(value), '')
    except Exception:
        logger.exception('t5de: could not quote %r', value)
        return ''


def _t5de_occupancy_range(value):
    """Classic chat-rooms occupancy filter values -> scene occupancy bounds."""
    value = str(value or '').strip()
    if not value or value == 'none':
        return (0, 10)
    if value in ('0', 'empty-rooms'):
        return (0, 0)
    if value == '1-10':
        return (1, 10)
    try:
        if '-' in value:
            low, high = value.split('-', 1)
            return (
             max(0, int(low)), max(0, int(high)))
        else:
            count = int(value)
            return (
             count, count)

    except Exception:
        logger.info('t5de: unsupported occupancy filter %r, ignoring', value)
        return (0, 10)


def _t5de_room_list_params(listName, roomType, filters):
    """Translate the classic page's filter criteria into room_list query params."""
    filters = filters if hasattr(filters, 'get') else {}
    sceneMin, sceneMax = _t5de_occupancy_range(filters.get('occupancy'))
    rating = filters.get('rating')
    if rating in (None, '', 'all'):
        hearts = filters.get('hearts')
        try:
            hearts = int(hearts)
        except Exception:
            hearts = 0

        rating = str(hearts) if 1 <= hearts <= 5 else 'all'
    else:
        rating = str(rating)
    keywords = filters.get('search') or filters.get('keywords') or ''
    params = {'keywords': _quote(keywords.encode('utf-8') if isinstance(keywords, unicode) else str(keywords)), 'rating': rating, 
       'roomType': str(roomType), 
       'sceneMin': str(sceneMin), 
       'sceneMax': str(sceneMax)}
    extra = []
    if str(filters.get('ap')) == '1':
        extra.append('imvu_plus=1')
    elif str(filters.get('ap')) == '4':
        extra.append('imvu_plus=1')
    if str(filters.get('vip')) == '1':
        extra.append('vip_only=1')
    signature = ('&').join([ '%s=%s' % (k, params[k]) for k in sorted(params) ] + sorted(extra) + ['list=%s' % listName])
    return (
     params, extra, signature)


def get_room_list_cached(listName, roomType='all', filters=None):
    """Cache-only lookup. None means 'not fetched yet, start a fetch'."""
    lists = _LIVE.get('lists') or {}
    _params, _extra, signature = _t5de_room_list_params(listName, roomType, filters)
    return lists.get(signature)


def _t5de_begin_fetch(signature):
    """Single-flight guard: only one thread may fetch a given view at a time."""
    fetching = _LIVE.get('fetching')
    if fetching is None:
        fetching = _LIVE['fetching'] = set()
    if signature in fetching:
        return False
    else:
        fetching.add(signature)
        return True


def _t5de_end_fetch(signature):
    fetching = _LIVE.get('fetching')
    if fetching:
        fetching.discard(signature)


def _t5de_room_doc(network, auth, rid):
    """One plain GET /room/<id> (no query, so classic signing works)."""
    roomUrl = 'https://api.imvu.com/room/%s' % rid
    req, headers = network._generateRestRequest(roomUrl, auth, None)
    data, _info, status = network._downloadUrl(req, headers)
    import json as _json
    doc = _json.loads(data)
    root = (doc.get('denormalized') or {}).get(doc.get('id')) or {}
    return {'data': root.get('data') or {}, 'relations': root.get('relations') or {}, 'status': status}


def _t5de_enrich_rooms(network, auth, items, denorm=None, limit=40, workers=8):
    """Resolve room_list item references into room documents.

    room_list answers with references, so every tile needs one extra GET. Doing those 25
    requests one after another is what made the live list take 20-30 s (and the startup
    prefetch plus the interface retry could each run their own copy of the whole fetch).
    They now run `workers` at a time, use the denormalized nodes when the service happens
    to include them, and every room document is cached for the session - so switching
    filters only downloads rooms that are genuinely new.
    """
    docs = _LIVE.setdefault('roomDocs', {})
    denorm = denorm or {}
    pairs = []
    for item in items[:limit]:
        try:
            pairs.append((item, str(item).rstrip('/').rsplit('/', 1)[(-1)]))
        except Exception:
            continue

    pending = []
    for item, rid in pairs:
        node = denorm.get(item) or {}
        if node.get('data'):
            docs[rid] = {'data': node.get('data') or {}, 'relations': node.get('relations') or {}, 'status': 'denormalized'}
        elif rid not in docs:
            pending.append(rid)

    if pending:
        import Queue, threading
        work = Queue.Queue()
        for rid in pending:
            work.put(rid)

        lock = threading.Lock()
        failed = []

        def worker():
            while True:
                try:
                    rid = work.get_nowait()
                except Queue.Empty:
                    return
                else:
                    try:
                        doc = _t5de_room_doc(network, auth, rid)
                    except Exception:
                        with lock:
                            failed.append(rid)
                        logger.exception('t5de: room doc %r failed', rid)

                    with lock:
                        docs[rid] = doc

        threads = []
        for _ in range(min(workers, len(pending))):
            thread = threading.Thread(target=worker)
            thread.setDaemon(True)
            thread.start()
            threads.append(thread)

        for thread in threads:
            thread.join(15)

        logger.info('t5de: room docs %d items: %d cached, %d fetched in %d threads, %d failed', len(pairs), len(pairs) - len(pending), len(pending), min(workers, len(pending)), len(failed))
    out = []
    for item, rid in pairs:
        doc = docs.get(rid)
        if not doc or not doc.get('data'):
            continue
        out.append({'url': item, 'id': rid, 'data': doc['data'], 'relations': doc.get('relations') or {}})

    return out


def fetch_room_list(listName, roomType='all', filters=None):
    """Fetch a room_list view (explore/recent/favorite) and enrich its rooms."""
    params, extra, signature = _t5de_room_list_params(listName, roomType, filters)
    lists = _LIVE.get('lists')
    if lists is None:
        lists = _LIVE['lists'] = {}
    if signature in lists:
        return lists[signature]
    else:
        if not _t5de_begin_fetch(signature):
            logger.info('t5de: room_list %s/%s already being fetched', listName, roomType)
            return []
        rooms = []
        language = None
        try:
            language = str(filters.get('language')) if hasattr(filters, 'get') and filters.get('language') else None
            import json as _json, urllib2 as _u2
            network = _LIVE.get('network')
            auth = _LIVE.get('auth')
            if not network or not auth:
                logger.info('t5de: room_list skipped (no rest context)')
                return rooms
            query = LIST_QUERY % params
            if extra:
                query = query + '&' + ('&').join(extra)
            url = 'https://api.imvu.com/room_list/room_list-%s-%s/rooms?%s' % (
             auth[0], listName, query)
            headers = _t5de_auth_headers(auth, url.split('?', 1)[1])
            data, _info, status = network._downloadUrl(_u2.Request(url), headers)
            doc = _json.loads(data)
            denorm = doc.get('denormalized') or {}
            root = denorm.get(doc.get('id')) or {}
            items = (root.get('data') or {}).get('items') or []
            logger.info('t5de: room_list %s/%s filters=%r -> %r items=%d', listName, roomType, query, status, len(items))
            for entry in _t5de_enrich_rooms(network, auth, items, denorm):
                rd = entry['data']
                if not rd.get('supports_audience'):
                    continue
                inst = '%s-%s' % (rd.get('customers_id'), rd.get('customers_room_id'))
                remember_live_room(inst, (entry.get('relations') or {}).get('hangout_experience'), rd.get('capacity'), 'room_list')
                if language and rd.get('language') and rd.get('language') != language:
                    logger.info('t5de: dropping %r (language %r != %r)', inst, rd.get('language'), language)
                    continue
                rooms.append(entry)

            lists[signature] = rooms
        except Exception:
            logger.exception('t5de: room_list fetch failed for %s/%s', listName, roomType)
        finally:
            _t5de_end_fetch(signature)

        return rooms


def _t5de_get_json(network, auth, url):
    """Plain GET with classic signing (works because there is no query string)."""
    req, headers = network._generateRestRequest(url, auth, None)
    data, _info, status = network._downloadUrl(req, headers)
    import json as _json
    doc = _json.loads(data)
    denorm = doc.get('denormalized') or {}
    root = denorm.get(doc.get('id')) or {}
    return (
     status, doc, denorm, root)


def fetch_room_occupants(instanceId, force=False):
    """room -> hangout_experience -> scene_experience participants (live rooms have no chat).

    The roster is cached with a timestamp. One younger than `OCCUPANT_TTL_SECONDS` is reused
    (the interface opens the same card several times in a row), an older one is walked again;
    `force` skips the freshness check. A failed walk returns the previous roster instead of
    blanking the card.
    """
    key = 'occ:%s' % instanceId
    cache = _LIVE.setdefault('occupants', {})
    stamps = _LIVE.setdefault('occupantStamps', {})
    previous = cache.get(key)
    if not force and occupant_roster_is_fresh(instanceId):
        return previous
    else:
        result = []
        try:
            if not instanceId:
                return previous or result
            network = _LIVE.get('network')
            auth = _LIVE.get('auth')
            if not network or not auth:
                return previous or result
            roomUrl = 'https://api.imvu.com/room/room-%s' % instanceId
            status, _doc, denorm, root = _t5de_get_json(network, auth, roomUrl)
            rels = root.get('relations') or {}
            hangout = rels.get('hangout_experience')
            logger.info('t5de: occupants[%s] room=%r hangout=%r', instanceId, status, hangout)
            _LIVE.setdefault('liveRoomFlags', {})[str(instanceId)] = bool(hangout)
            if not hangout:
                cache[key] = result
                stamps[key] = time.time()
                return result
            _s2, _d2, _den2, exp = _t5de_get_json(network, auth, hangout)
            try:
                expd = exp.get('data') or {}
                if expd.get('queue'):
                    remember_live_room_queue(instanceId, expd.get('queue'), expd.get('state_mount'), hangout)
            except Exception:
                logger.exception('t5de: could not read hangout queue for %r', instanceId)
            else:
                expRels = exp.get('relations') or {}
                scene = expRels.get('scene_experience')
                logger.info('t5de: occupants[%s] scene_experience=%r', instanceId, scene)
                expUrl = scene or hangout
                parts = {}
                try:
                    _s0, _d0, _den0, _r0 = _t5de_get_json(network, auth, expUrl)
                    expR = _r0.get('relations') or {}
                    cachedEdge = expR.get('cached_participants')
                    if cachedEdge:
                        expUrl = expUrl.rstrip('/')
                        logger.info('t5de: occupants[%s] cached_participants edge=%r', instanceId, cachedEdge)
                        expUrl = cachedEdge.rsplit('/cached_participants', 1)[0]
                except Exception:
                    logger.exception('t5de: could not read cached_participants relation')

            for suffix in ('/cached_participants', ):
                try:
                    st, _d3, den3, r3 = _t5de_get_json(network, auth, expUrl.rstrip('/') + suffix)
                    items = (r3.get('data') or {}).get('items') or []
                    logger.info('t5de: occupants[%s] %s -> %r items=%d', instanceId, suffix, st, len(items))
                    for it in items:
                        node = den3.get(it) or {}
                        d = node.get('data') or {}
                        uid = d.get('userId') or d.get('user_id') or d.get('customers_id')
                        if uid is None:
                            tail = str(it).rstrip('/').rsplit('-', 1)[(-1)]
                            try:
                                uid = int(tail)
                            except Exception:
                                uid = None

                        if uid is not None:
                            parts[uid] = d

                    if items:
                        break
                except Exception as e:
                    logger.info('t5de: occupants[%s] %s failed %r', instanceId, suffix, getattr(e, 'code', e))

            # the audience experience has its own participant list (viewers watching the room):
            # try the same cached_participants edge there so a room card opened from the list
            # can show them even before we have joined the room
            try:
                audUrl = (exp.get('relations') or {}).get('audience_experience')
                if audUrl:
                    audience = []
                    _sa, _da, _dena, _ra = _t5de_get_json(network, auth, audUrl)
                    audEdge = (_ra.get('relations') or {}).get('cached_participants')
                    audBase = audEdge.rsplit('/cached_participants', 1)[0] if audEdge else audUrl
                    _s3, _d3a, den3a, r3a = _t5de_get_json(
                        network, auth, audBase.rstrip('/') + '/cached_participants')
                    audItems = (r3a.get('data') or {}).get('items') or []
                    logger.info('t5de: audience roster[%s] -> %r items=%d', instanceId, _s3, len(audItems))
                    for it in audItems:
                        node = den3a.get(it) or {}
                        d = node.get('data') or {}
                        uid = d.get('userId') or d.get('user_id') or d.get('customers_id')
                        if uid is None:
                            try:
                                uid = int(str(it).rstrip('/').rsplit('-', 1)[-1])
                            except Exception:
                                uid = None
                        if uid is not None:
                            audience.append({'userId': uid,
                                             'name': d.get('display_name') or d.get('avatarname') or str(uid)})
                    _LIVE.setdefault('audienceRosters', {})[str(instanceId)] = audience
            except Exception as audit:
                logger.info('t5de: audience roster[%s] unavailable (%r)', instanceId,
                            getattr(audit, 'code', audit))

            for uid, d in sorted(parts.items()):
                result.append({'userId': uid, 'name': d.get('display_name') or d.get('avatarname') or str(uid), 
                   'seat': d.get('seat_number'), 
                   'presenter': True})

            cache[key] = result
            stamps[key] = time.time()
            logger.info('t5de: occupants[%s] -> %d entries', instanceId, len(result))
        except Exception:
            logger.exception('t5de: occupants fetch failed for %s', instanceId)
            if previous is not None:
                return previous

        return result


def get_room_occupants_cached(instanceId):
    cache = _LIVE.get('occupants') or {}
    return cache.get('occ:%s' % instanceId)


OCCUPANT_TTL_SECONDS = 8

def occupant_roster_is_fresh(instanceId, maxAge=None):
    """True when this room's roster was recorded recently enough to reuse."""
    stamps = _LIVE.get('occupantStamps') or {}
    stamp = stamps.get('occ:%s' % instanceId)
    if stamp is None:
        return False
    else:
        maxAge = OCCUPANT_TTL_SECONDS if maxAge is None else maxAge
        return time.time() - stamp < maxAge


def get_fresh_room_occupants(instanceId, maxAge=None):
    """The cached roster when it is still fresh, else None (the caller refetches)."""
    if not occupant_roster_is_fresh(instanceId, maxAge=maxAge):
        return None
    else:
        return get_room_occupants_cached(instanceId)


def mark_room_occupants_stale(instanceIds=None):
    """Make cached rosters stale without dropping them, so the next card open refetches.

    Called when the chat-rooms tab is (re)opened. The tiles keep drawing the roster they
    already have (their occupancy counts come from the live mount, not from here), while the
    room card walks the room again. Passing a list limits it to those rooms; no list marks
    every room known so far.
    """
    known = _LIVE.get('occupants') or {}
    stamps = _LIVE.setdefault('occupantStamps', {})
    if instanceIds is None:
        keys = set(known.keys())
    else:
        keys = set('occ:%s' % instanceId for instanceId in instanceIds)
    changed = 0
    for key in keys:
        if key in known:
            stamps[key] = 0
            changed += 1

    return changed


def refresh_room_occupants_async(instanceId):
    """Walk one room's roster off the main thread, at most one walk per room at a time."""
    instanceId = str(instanceId)
    fetching = _LIVE.setdefault('occupantFetching', set())
    if instanceId in fetching:
        return False

    def run():
        try:
            fetch_room_occupants(instanceId, force=True)
        finally:
            fetching.discard(instanceId)

    fetching.add(instanceId)
    try:
        import thread
        thread.start_new_thread(run, ())
        return True
    except Exception:
        fetching.discard(instanceId)
        logger.exception('t5de: could not start occupant refresh for %r', instanceId)
        return False


def is_live_room(instanceId):
    """True when this room has a hangout experience (a live/audience room).

    `fetch_room_occupants` records the answer while it walks the room; until that happened
    we fall back to the set of rooms already resolved as audience rooms.
    """
    if not instanceId:
        return False
    else:
        key = str(instanceId)
        known = (_LIVE.get('liveRoomFlags') or {}).get(key)
        if known is not None:
            return known
        return key in _AUDIENCE_ROOMS


def fetch_live_rooms():
    """Warm the live-room list cache the interface reads (called when the mode opens).

    This used to repeat the whole list fetch + 25 sequential room GETs under its own
    cache key, while the interface was doing the same work again for its own key - that
    duplication is most of the 20-30 s the live list took to appear. It now fills the
    exact cache entry `t5deLiveRooms('explore', 'live', {})` will ask for.
    """
    cached = _LIVE.get('liveRooms')
    if cached is not None:
        return cached
    else:
        rooms = fetch_room_list('explore', 'live', {})
        if not rooms:
            return rooms
        _LIVE['liveRooms'] = rooms
        try:
            first = rooms[0].get('data') or {}
            logger.info('t5de: live rooms ready: %d (sample name=%r capacity=%r language=%r)', len(rooms), first.get('name'), first.get('capacity'), first.get('language'))
        except Exception:
            logger.exception('t5de: live room sample log failed')

        return rooms


def invite_to_live_room(recipientCid, instanceId=None):
    """Invite someone into a live room.

    IMVU Desktop does exactly this (electron-app: inviteUserToRoom):
        hangout = room.getSingleEdge('hangout_experience')
        audience = hangout.getSingleEdge('audience_experience')
        POST audience {action:{type:'sendInvite', payload:{recipient: '<legacy_cid>'}}}
    Chat rooms use their chat node's `invites` edge instead; live rooms have no chat.
    """
    try:
        import json as _json
        instance = str(instanceId or _LIVE.get('currentRoom') or '')
        info = _LIVE_ROOMS.get(instance) or {}
        hangout = info.get('hangout')
        auth = _LIVE.get('auth')
        network = _LIVE.get('network')
        if not hangout or not auth or not network:
            logger.info('t5de: cannot invite to %r (no hangout/auth context)', instance)
            return False
        _status, _doc, _denorm, exp = _t5de_get_json(network, auth, hangout)
        rels = (exp or {}).get('relations') or {}
        audience = rels.get('audience_experience')
        if not audience:
            logger.info('t5de: %r has no audience_experience - cannot invite', instance)
            return False
        payload = {'action': {'type': 'sendInvite', 'payload': {'recipient': str(recipientCid)}}}
        status, data = _t5de_json_request(audience, auth, payload)
        logger.info('t5de: sendInvite %r to %r -> %r %r', recipientCid, instance, status, str(data)[:200])
        return status == 200
    except Exception:
        logger.exception('t5de: sendInvite to %r failed', recipientCid)
        return False


def _t5de_log_invite_payload(url, status, data, label='probe'):
    """Log the invite collection payload: body, item ids and each item's data.

    Called for every change detected by watch_invites(), so the
    shape of a live-room invite ends up in IMVULog.log without another code round trip.
    """
    try:
        if status != 200 or not data:
            return False
        import json as _json
        doc = _json.loads(data)
        denorm = doc.get('denormalized') or {}
        root = denorm.get(doc.get('id')) or {}
        rdata = root.get('data') or {}
        items = rdata.get('items') if hasattr(rdata, 'get') else None
        items = items if isinstance(items, list) else []
        logger.info('t5de: %s invite feed: total_count=%r items=%d', label, rdata.get('total_count'), len(items))
        if not items:
            return True
        logger.info('t5de: %s invite feed body=%r', label, str(rdata)[:1200])
        for it in items[:6]:
            node = denorm.get(it) or {}
            d = node.get('data') or {}
            logger.info('t5de: %s invite item %r data=%r relations=%r', label, it, dict((
             hasattr(d, 'get') and k in d and k, d.get(k)) for k in ('type', 'kind',
                                                                     'status', 'sender',
                                                                     'inviter', 'recipient',
                                                                     'room', 'experience',
                                                                     'chat', 'created',
                                                                     'has_read',
                                                                     'id')), node.get('relations') or {})
            try:
                logger.info('t5de: %s invite item %r all_keys=%r', label, it, sorted(d.keys()) if hasattr(d, 'keys') else d)
            except Exception:
                pass

        return True
    except Exception:
        logger.exception('t5de: could not log invite payload from %r', url)
        return False

    return


_INVITES_URL = 'https://api.imvu.com/user/user-%s/invites'
_INVITE_WATCH = {'lastCount': None, 'thread': None}
_ACTIVITY_SEEN = set()
_ACTIVITY_URL = 'https://api.imvu.com/user/user-%s/activity'
INVITE_ACTIVITY_TYPES = ('experience_invite_v2', 'live_room_invite_active', 'live_room_invite',
                         'experience_invite')

def activity_details(url):
    """Read one activity document -> (data, relations); (None, None) when unreadable."""
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    if not network or not auth or not url:
        return (None, None)
    try:
        _status, _doc, _denorm, node = _t5de_get_json(network, auth, url)
    except Exception:
        logger.exception('t5de: could not read activity %r', url)
        return (None, None)

    node = node or {}
    return (
     node.get('data') or {}, node.get('relations') or {})


def resolve_live_room(roomUrl):
    """Room/instance URL -> (instanceId or None, room name).

    Invitations carry `room_uri` such as `https://api.imvu.com/room/room-347143817-57`, i.e.
    the instance id is already in the URL (`<host>-<seq>`); only when it is a plain room
    (`room-<host>`) is the hangout -> scene_experience walk needed. The name comes from the
    room document, falling back to the host room when the instance document is not readable.
    """
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    name = ''
    instance = None
    tail = str(roomUrl or '').rstrip('/').rsplit('/', 1)[(-1)]
    match = re.match('^room-(\\d+)(?:-(\\d+))?$', tail)
    host = match.group(1) if match else None
    if match and match.group(2):
        instance = '%s-%s' % (match.group(1), match.group(2))
    room = None
    try:
        _s, _d, _den, room = _t5de_get_json(network, auth, roomUrl)
        rdata = (room or {}).get('data') or {}
        name = rdata.get('name') or rdata.get('display_name') or ''
    except Exception:
        logger.info('t5de: room document %r not readable, continuing with the url', roomUrl)

    if not name and host:
        try:
            _s, _d, _den, baseRoom = _t5de_get_json(network, auth, 'https://api.imvu.com/room/room-%s' % host)
            bdata = (baseRoom or {}).get('data') or {}
            name = bdata.get('name') or bdata.get('display_name') or ''
            room = room or baseRoom
        except Exception:
            logger.info('t5de: host room %r name unavailable', host)

    if instance:
        return (instance, name)
    else:
        try:
            rels = (room or {}).get('relations') or {}
            hangout = rels.get('hangout_experience')
            if not hangout:
                return (None, name)
            _s, _d, _den, exp = _t5de_get_json(network, auth, hangout)
            erels = (exp or {}).get('relations') or {}
            scene = erels.get('scene_experience')
            if scene:
                _s, _d, _den, sceneDoc = _t5de_get_json(network, auth, scene)
                sdata = (sceneDoc or {}).get('data') or {}
                for key in ('instance_id', 'room_instance_id', 'instance'):
                    if sdata.get(key):
                        instance = str(sdata[key])
                        break

                if not instance:
                    cand = scene.rstrip('/').rsplit('/', 1)[(-1)]
                    if '-' in cand and cand.replace('-', '').isdigit():
                        instance = cand
            if not instance:
                logger.info('t5de: live room %r resolved without an instance id (scene=%r)', name, scene)
            return (instance, name)
        except Exception:
            logger.exception('t5de: could not resolve live room %r', roomUrl)
            return (
             instance, name)

        return


def find_notification_center():
    """The client's NotificationCenterTool instance, if this account has one."""
    sp = _LIVE.get('serviceProvider')
    if sp is None:
        return
    else:
        paths = (
         ('modeManager', 'topLevelWindow'), ('topLevelWindow', ), ('mainWindow', ))
        for path in paths:
            obj = sp
            ok = True
            for attr in path:
                try:
                    obj = getattr(obj, attr, None)
                except Exception:
                    obj = None
                else:
                    if obj is None:
                        ok = False
                        break

            if not ok:
                continue
            try:
                tool = obj.notificationCenterTool()
            except Exception:
                tool = None
            else:
                if tool is not None:
                    return tool

        return


NOTIFICATIONS_PICKLE = 'notifications%s.pickle'

def _t5de_user_dir():
    return os.path.join(os.environ.get('APPDATA', ''), 'IMVU')


def read_notifications(serviceProvider, cid):
    """The notification center's list, read through the client's file system.

    Do not try to learn a path from the returned handle: the client wraps the file and its
    `.name` is the literal string '<fdopen>'. Use the stream itself, with the user directory
    as a fallback.
    """
    name = NOTIFICATIONS_PICKLE % cid
    notes = None
    handle = None
    try:
        handle = serviceProvider.userFileSystem.file(name, 'rb')
    except Exception:
        handle = None

    if handle is not None:
        try:
            notes = pickle.load(handle) or []
            logger.info('t5de: notification store read through the user file system (%d entries)', len(notes) if isinstance(notes, list) else -1)
        except Exception:
            logger.exception('t5de: could not unpickle %r', name)
            notes = None
        finally:
            try:
                handle.close()
            except Exception:
                pass

    if notes is None:
        path = os.path.join(_t5de_user_dir(), name)
        try:
            handle = open(path, 'rb')
            try:
                notes = pickle.load(handle) or []
            finally:
                handle.close()

            logger.info('t5de: notification store read from %r (%d entries)', path, len(notes) if isinstance(notes, list) else -1)
        except Exception:
            notes = []

    if isinstance(notes, list):
        return notes
    else:
        return []


def write_notifications(serviceProvider, cid, notes):
    name = NOTIFICATIONS_PICKLE % cid
    handle = None
    try:
        handle = serviceProvider.userFileSystem.file(name, 'wb')
    except Exception:
        handle = None
    else:
        if handle is not None:
            try:
                pickle.dump(notes, handle, pickle.HIGHEST_PROTOCOL)
                logger.info('t5de: notification store written through the user file system (%d entries)', len(notes))
                return True
            except Exception:
                logger.exception('t5de: could not write %r through the user file system', name)
            finally:
                try:
                    handle.close()
                except Exception:
                    pass

        path = os.path.join(_t5de_user_dir(), name)
        try:
            handle = open(path, 'wb')
            try:
                pickle.dump(notes, handle, pickle.HIGHEST_PROTOCOL)
            finally:
                handle.close()

            logger.info('t5de: notification store written to %r (%d entries)', path, len(notes))
            return True
        except Exception:
            logger.exception('t5de: could not write %r', path)
            return False

    return


def add_notification_entry(serviceProvider, entry):
    """Append to the notification store and make the UI reload it.

    The NotificationCenterTool reads that pickle on every `getAllNotifications` (which the
    page calls when it reloads), so writing it and firing 'NotificationCenterTool.reload' /
    'NotificationCenterTool.show' adds a real entry without needing the tool object - which is
    just as well, because `serviceProvider.modeManager` is not a registered service
    (ServiceError).
    """
    cid = str((_LIVE.get('auth') or [''])[0])
    notes = read_notifications(serviceProvider, cid)
    entry = dict(entry)
    ids = [ n.get('id', -1) for n in notes if isinstance(n, dict) ]
    entry['id'] = (max(ids) if ids else -1) + 1
    entry.setdefault('read', False)
    entry.setdefault('creationTime', time.time())
    entry.setdefault('notificationTimeout', 0)
    notes.insert(0, entry)
    if not write_notifications(serviceProvider, cid, notes):
        return False
    else:
        eventBus = getattr(serviceProvider, 'eventBus', None)
        if eventBus is not None:
            try:
                eventBus.fire(serviceProvider, 'NotificationCenterTool.reload')
                eventBus.fire(serviceProvider, 'NotificationCenterTool.show')
                logger.info('t5de: notification center asked to reload and show')
            except Exception:
                logger.exception('t5de: could not ask the notification center to reload')

        logger.info('t5de: notification entry %r stored', entry.get('comment'))
        return True


def live_invite_dialog_info(inviterName, inviterPic, roomName):
    """dialogInfo for the client's chat-invite popup, retargeted at a live room."""
    who = inviterName or u'Someone'
    where = roomName or u'a room'
    return {'title': u'%s invites you to %s' % (who, where), 
       'buttons': [{'name': u'Ignore', 'value': 'IGNORE', 'grey': 1, 'tabindex': 3}, {'name': u'Join', 'value': 'JOIN', 'yellow': 1, 'tabindex': 1}], 'avInfo': {'name': who, 
                  'age': u'', 
                  'gender': u'', 
                  'imageUrl': inviterPic or '', 
                  'relationship': u''}, 
       'location': {'name': where, 
                    'private': False, 
                    'imageUrl': '', 
                    'ownerName': u'', 
                    'language': u''}}


def play_invite_sound(serviceProvider):
    """The chat invite sound ('invite.ogg'), honouring the same preference."""
    try:
        if not serviceProvider.prefService.getPref('enableChatInviteSound'):
            logger.info('t5de: chat invite sound is disabled in preferences')
            return False
        else:
            import imvu.fs
            path = os.path.join(imvu.fs.getResourceDirectory(), 'invite.ogg')
            serviceProvider.soundService.openSoundFile(path)
            logger.info('t5de: played the chat invite sound (%r)', path)
            return True

    except Exception:
        logger.exception('t5de: could not play the chat invite sound')
        return False


class LiveRoomInviteDialog(object):
    """The chat-invite popup, without ChatInviteDialog's userAccount dependency.

    Same page/markup/size as main.clientapp.ChatInviteDialog, and the page only ever calls
    `endDialog` and `resize` (provided by the dialog machinery), so an empty geckoListeners
    list is exactly what a normal dialog has. `serviceProvider.userAccount` cannot be used:
    it is not a registered service (`ServiceError: Service 'userAccount' not registered`).
    """
    uri = 'chrome://imvu/content/dialogs/invited_to_chat/index.html'
    title = u'Chat Invite'
    size = (650, 460)
    geckoListeners = []

    def __init__(self, serviceProvider, dialogInfo):
        self.serviceProvider = serviceProvider
        self.dialogInfo = dialogInfo


def show_live_invite_popup(serviceProvider, inviterName, inviterPic, roomName, instanceId):
    """The same popup the client uses for a chat invite, with Join instead of Accept.

    Its page renders dialogInfo.buttons and ends with `endDialog([choice, reason])`, so
    showModal returns that tuple. Join goes through the client's own url handler
    (imvu:room/<instance>), i.e. the normal live-room join path.
    """
    if not instanceId:
        logger.info('t5de: no instance id - falling back to the notification entry only')
        return False
    play_invite_sound(serviceProvider)
    try:
        dialog = LiveRoomInviteDialog(serviceProvider, live_invite_dialog_info(inviterName, inviterPic, roomName))
        window = None
        for attr in ('applicationWindow', 'mainWindow', 'containerWindow'):
            try:
                window = getattr(serviceProvider, attr, None)
            except Exception:
                window = None
            else:
                if window is not None:
                    break

        result = serviceProvider.dialogManager.showModal(window, dialog)
        logger.info('t5de: live invite popup closed with %r', result)
        choice = None
        if isinstance(result, (list, tuple)) and result:
            choice = result[0]
        elif isinstance(result, dict):
            choice = result.get('button') or result.get('result')
        if choice == 'JOIN':
            open_invited_room(serviceProvider, instanceId)
            logger.info('t5de: opening invited room %r', instanceId)
        return True
    except Exception:
        logger.exception('t5de: could not show the live invite popup')
        return False

    return


def open_invited_room(serviceProvider, instanceId):
    """Join the room an invitation points at.

    `imvu://room/<host>-<seq>` is wrong twice over: `urlsplit` dispatches handlers on the
    network location, and the legacy public-room parser behind `__room` resolves room ids,
    not instances - it answers "That PublicRoom does not exist" for `<host>-<seq>`. The
    client's own join for a known instance is the `JoinPublicRoom` handler
    (`ModeManager.__JoinPublicRoom`), which takes the instance as a query parameter and lands
    in `modeManager.joinPublicRoom(instance)` - the same room-card join the UI uses, for both
    ordinary and live rooms. It is registered without a network location, hence the single
    slash.
    """
    instanceId = str(instanceId or '')
    try:
        if '-' in instanceId:
            url = 'imvu:JoinPublicRoom?room_instance_id=%s' % instanceId
            logger.info('t5de: handleUrl(%r)', url)
            serviceProvider.urlHandler.handleUrl(url)
            return True
        else:
            if instanceId:
                url = 'imvu://room/%s' % instanceId
                logger.info('t5de: handleUrl(%r)', url)
                serviceProvider.urlHandler.handleUrl(url)
                return True
            logger.info('t5de: no instance id - nothing to open')
            return False

    except Exception:
        logger.exception('t5de: could not open the invited room %r', instanceId)
        return False


def _t5de_request_invite_popup(serviceProvider, inviterName, inviterPic, roomName, instanceId):
    """Ask for the popup through the event bus.

    The popup creates a gecko window, which must happen on the main thread; the notification
    center page listens for this event and calls back into `pop_pending_live_invite()` from a
    gecko callback (main thread). Showing it here would fail with `assertOnMainThread`.
    """
    try:
        _LIVE['pendingLiveInvite'] = {'inviterName': inviterName, 
           'inviterPic': inviterPic, 
           'roomName': roomName, 
           'instanceId': instanceId}
        eventBus = getattr(serviceProvider, 'eventBus', None)
        if eventBus is None:
            logger.info('t5de: no event bus - invite popup not requested')
            return False
        eventBus.fire(serviceProvider, 't5de.liveInvitePending')
        logger.info('t5de: asked the UI to pop the live-room invite (instance=%r)', instanceId)
        return True
    except Exception:
        logger.exception('t5de: could not request the invite popup')
        return False

    return


def request_dialog(info, answered=None):
    """Show an alert dialog from any thread; `answered(value)` runs on the main thread.

    Same route as the invite popup: the notification center page hears the event and calls
    back into `pop_pending_live_invite()` from a gecko callback.
    """
    _LIVE.setdefault('pendingDialogs', []).append((info, answered))
    sp = _LIVE.get('serviceProvider')
    eventBus = getattr(sp, 'eventBus', None)
    if eventBus is None:
        logger.info('t5de: no event bus - dialog %r not shown', info.get('title'))
        return False
    eventBus.fire(sp, 't5de.liveInvitePending')
    return True


def show_pending_dialogs():
    """Main thread only. One at a time: a modal dialog keeps pumping events."""
    if _LIVE.get('dialogOpen'):
        return False
    shown = False
    _LIVE['dialogOpen'] = True
    try:
        while _LIVE.get('pendingDialogs'):
            info, answered = _LIVE['pendingDialogs'].pop(0)
            value = None
            try:
                from imvu.dialog import AlertDialog
                sp = _LIVE.get('serviceProvider')
                window = None
                for attr in ('applicationWindow', 'mainWindow', 'containerWindow'):
                    window = getattr(sp, attr, None)
                    if window is not None:
                        break
                result = sp.dialogManager.showModal(window, AlertDialog(info['title'], info['text'], info['buttons']))
                value = result.get('result') if isinstance(result, dict) else result
                shown = True
                logger.info('t5de: dialog %r closed with %r', info['title'], value)
            except Exception:
                logger.exception('t5de: could not show the dialog %r', info.get('title'))
            if answered is not None:
                try:
                    answered(value)
                except Exception:
                    logger.exception('t5de: dialog answer failed')
    finally:
        _LIVE['dialogOpen'] = False
    return shown


def pop_pending_live_invite():
    """Show the pending invitation; called from a gecko callback (main thread)."""
    shown = show_pending_dialogs()
    return _pop_pending_live_invite() or shown


def _pop_pending_live_invite():
    pending = _LIVE.pop('pendingLiveInvite', None)
    if not pending:
        return False
    else:
        sp = _LIVE.get('serviceProvider')
        if sp is None:
            return False
        logger.info('t5de: popping live invite for %r (instance=%r)', pending.get('inviterName'), pending.get('instanceId'))
        return show_live_invite_popup(sp, pending.get('inviterName'), pending.get('inviterPic'), pending.get('roomName'), pending.get('instanceId'))


def notify_live_room_invite(inviterName, inviterPic, inviterCid, roomName, instanceId):
    """Show a live-room invitation like a chat invite: popup + sound (+ a list entry)."""
    try:
        sp = _LIVE.get('serviceProvider')
        if sp is None:
            logger.info('t5de: no service provider - invite only logged')
            return False
        comment = u'%s invited you to %s' % (inviterName or u'Someone',
         roomName or u'a room')
        element = {'title': u'Room Invite', 
           'comment': comment, 
           'notificationType': 7, 
           'avpic_url': inviterPic or '', 
           'userId': inviterCid or 0, 
           'closeBtn': True, 
           'joinBtn': bool(instanceId), 
           'liveRoomId': instanceId or '', 
           'ignoreBtn': False}
        stored = add_notification_entry(sp, element)
        if stored:
            logger.info('t5de: live-room invite shown: %r (instance=%r)', comment, instanceId)
        else:
            logger.info('t5de: invite entry not stored (instance=%r), popping anyway', instanceId)
        play_invite_sound(sp)
        _t5de_request_invite_popup(sp, inviterName, inviterPic, roomName, instanceId)
        return True
    except Exception:
        logger.exception('t5de: could not add the live-room invite notification')
        return False

    return


def handle_invite_activity(data, relations):
    """Turn one activity item into a notification."""
    roomUrl = relations.get('activity_reference_node') or data.get('activity_reference_node')
    actors = relations.get('actor') or data.get('actor') or []
    if isinstance(actors, str):
        actors = [
         actors]
    name = ''
    pic = ''
    cid = 0
    if actors:
        adata, _arels = activity_details(actors[0])
        if adata:
            name = adata.get('display_name') or adata.get('username') or ''
            pic = adata.get('thumbnail_url') or ''
            cid = adata.get('legacy_cid') or adata.get('id') or 0
    instance, roomName = (None, '')
    if roomUrl:
        instance, roomName = resolve_live_room(roomUrl)
    logger.info('t5de: live-room invite from %r (cid=%r) to %r (instance=%r) type=%r', name, cid, roomName, instance, data.get('activity_type'))
    return notify_live_room_invite(name, pic, cid, roomName, instance)


def is_live_invite_activity(activityType, relations):
    """True for live-room invitations only.

    An ordinary chat-room invite is also an `chat_invite` activity, but its reference points
    at /chat/<id>; a live-room invitation references the room/experience instead.
    """
    kind = str(activityType or '')
    if kind in INVITE_ACTIVITY_TYPES:
        return True
    if kind == 'chat_invite':
        ref = str((relations or {}).get('activity_reference_node') or '')
        return bool(ref) and '/chat/' not in ref
    return False


def read_activity(url):
    """Read one activity, following the item's `ref` to the real document.

    `user/<cid>/activity` lists items like
        https://api.imvu.com/user/user-<cid>/activity/activity-<cid>-<seq>
    whose own node is a stub: `data={}`, `relations={ref: https://api.imvu.com/activity/
    activity-<cid>-<seq>}`. The document behind `ref` carries `data.activity_type` and the
    `actor` / `activity_reference_node` relations.
    """
    data, rels = activity_details(url)
    if data and data.get('activity_type'):
        return (data, rels)
    else:
        ref = (rels or {}).get('ref')
        if isinstance(ref, list):
            ref = ref[0] if ref else None
        if ref:
            refData, refRels = activity_details(ref)
            if refData is not None:
                if not refData:
                    logger.info('t5de: activity %r resolved empty (ref=%r)', url, ref)
                return (refData, refRels)
        return (
         data, rels)


def _t5de_collect_strings(value, out=None, depth=0):
    """Every string inside a (nested) event payload, in order, limited in depth/size."""
    if out is None:
        out = []
    if depth > 6 or len(out) > 200:
        return out
    if isinstance(value, basestring):
        out.append(value)
    elif isinstance(value, dict):
        for key in value:
            _t5de_collect_strings(value[key], out, depth + 1)

    elif isinstance(value, (list, tuple)):
        for item in value[:40]:
            _t5de_collect_strings(item, out, depth + 1)

    return out


def _t5de_first_matching(strings, needles):
    for text in strings:
        for needle in needles:
            if needle in text:
                return text

    return


def _t5de_collect_keys(value, out=None, depth=0):
    """Every dict key inside a (nested) payload, limited in depth/size."""
    if out is None:
        out = set()
    if depth > 6 or len(out) > 200:
        return out
    if isinstance(value, dict):
        for key in value:
            out.add(str(key).lower())
            _t5de_collect_keys(value[key], out, depth + 1)

    elif isinstance(value, (list, tuple)):
        for item in value[:40]:
            _t5de_collect_keys(item, out, depth + 1)

    return out


def note_server_event(token, payload):
    """Handle one ServerEvent; room invitations arrive here for both room kinds.

    Live rooms use the `audienceExperienceInvite` token today, but ordinary chat rooms use a
    different one - the shape is the same idea (`inviting_user` + `room_uri`), so nothing here
    is specific to live rooms. An event counts as a *room* invitation only when it carries a
    room reference (so private-chat invites keep using the client's own dialog) and either the
    token mentions "invite" or the payload has a room-uri field (so a chat message that merely
    contains a room link cannot trigger a popup).
    """
    try:
        name = str(token or '')
        tokens = _LIVE.setdefault('serverEventTokens', {})
        tokens[name] = tokens.get(name, 0) + 1
        if name == 'messageReceived':
            _t5de_handle_incoming_im(payload)
            return False
        strings = _t5de_collect_strings(payload)
        keys = _t5de_collect_keys(payload)
        roomRef = _t5de_first_matching(strings, ('/room/room-', '/experience/experience-',
                                                 '/hangout/'))
        if not roomRef:
            return False
        tokenSaysInvite = 'invit' in name.lower()
        hasRoomField = bool(keys & set(['room_uri', 'room_id', 'room_instance_id',
         'room_ref', 'instance_id']))
        if not (tokenSaysInvite or hasRoomField):
            return False
        logger.info('t5de: room-invite-shaped server event %r payload=%r', name, str(payload)[:800])
        actorRef = _t5de_first_matching(strings, ('/user/user-', ))
        instance = None
        roomName = ''
        if '/room/' in roomRef or '/experience/' in roomRef:
            instance, roomName = resolve_live_room(roomRef)
        else:
            roomName = roomRef
        name_ = ''
        pic = ''
        cid = 0
        if actorRef:
            adata, _arels = activity_details(actorRef)
            if adata:
                name_ = adata.get('display_name') or adata.get('username') or ''
                pic = adata.get('thumbnail_url') or ''
                cid = adata.get('legacy_cid') or adata.get('id') or 0
        logger.info('t5de: server event invite: actor=%r cid=%r room=%r instance=%r token=%r', name_, cid, roomName, instance, name)
        return notify_live_room_invite(name_, pic, cid, roomName, instance)
    except Exception:
        logger.exception('t5de: could not handle server event %r', token)
        return False

    return


def check_invite_activities():
    """Read new activity items; a live-room invite becomes a notification."""
    network = _LIVE.get('network')
    auth = _LIVE.get('auth')
    if not network or not auth:
        return []
    cid = str(auth[0])
    try:
        _s, _d, _den, root = _t5de_get_json(network, auth, _ACTIVITY_URL % cid)
    except Exception:
        logger.exception('t5de: activity list failed')
        return []

    items = (root or {}).get('data', {}).get('items') or []
    newest = items[0] if items else None
    if newest != _LIVE.get('newestActivity'):
        logger.info('t5de: newest activity changed: %r (was %r) total=%r', str(newest).rstrip('/').rsplit('/', 1)[(-1)], str(_LIVE.get('newestActivity')).rstrip('/').rsplit('/', 1)[(-1)], (root or {}).get('data', {}).get('total_count'))
        _LIVE['newestActivity'] = newest
    fresh = [ i for i in items if i not in _ACTIVITY_SEEN ]
    if not fresh:
        return []
    else:
        logger.info('t5de: %d new activity item(s) (of %d)', len(fresh), len(items))
        for url in fresh[:6]:
            _ACTIVITY_SEEN.add(url)
            try:
                data, rels = read_activity(url)
                if data is None:
                    continue
                atype = data.get('activity_type')
                logger.info('t5de: activity %s type=%r keys=%r rels=%r', str(url).rstrip('/').rsplit('/', 1)[(-1)], atype, sorted(data.keys()) if hasattr(data, 'keys') else data, sorted(rels.keys()) if hasattr(rels, 'keys') else rels)
                if not atype and data:
                    logger.info('t5de: activity %r payload=%r', str(url).rstrip('/').rsplit('/', 1)[(-1)], str(data)[:400])
                if is_live_invite_activity(atype, rels):
                    handle_invite_activity(data, rels)
                _LIVE.setdefault('activityTypes', {})[str(atype)] = _LIVE.get('activityTypes', {}).get(str(atype), 0) + 1
            except Exception:
                logger.exception('t5de: could not handle activity %r', url)

        return fresh


def watch_invites():
    """Poll the invite collection and log it whenever something appears.

    This is the data-gathering half of live-room invitation support: the classic client
    never fetches this feed, so we watch it (cheap: one GET per minute) and record the shape
    of any invite, including live-room ones. Once the fields are known the same poll can
    raise a real notification with an Accept action.
    """
    try:
        import thread
        if _INVITE_WATCH.get('thread'):
            return
        _INVITE_WATCH['thread'] = True

        def _loop():
            import time as _time
            polls = 0
            while True:
                _time.sleep(60)
                polls += 1
                try:
                    auth = _LIVE.get('auth')
                    network = _LIVE.get('network')
                    if not auth or not network:
                        continue
                    cid = str(auth[0])
                    try:
                        url = _INVITES_URL % cid
                        req, headers = network._generateRestRequest(url, auth, None)
                        data, _info, status = network._downloadUrl(req, headers)
                        if status == 200 and data:
                            import json as _json
                            doc = _json.loads(data)
                            root = (doc.get('denormalized') or {}).get(doc.get('id')) or {}
                            count = (root.get('data') or {}).get('total_count')
                            changed = count != _INVITE_WATCH.get('invites', 'unknown')
                            _INVITE_WATCH['invites'] = count
                            if changed:
                                logger.info('t5de: watch invites total_count=%r', count)
                                _t5de_log_invite_payload(url, status, data, 'watch-invites')
                    except Exception:
                        logger.exception('t5de: invite collection poll failed')
                    else:
                        try:
                            check_invite_activities()
                        except Exception:
                            logger.exception('t5de: invite activity check failed')

                    if polls <= 3:
                        logger.info('t5de: invite watch poll %d done (types so far: %r)', polls, _LIVE.get('activityTypes'))
                except Exception:
                    logger.exception('t5de: invite watch failed')

            return

        thread.start_new_thread(_loop, ())
        logger.info('t5de: invite watcher started')
    except Exception:
        logger.exception('t5de: could not start invite watcher')


def leave_live_room(instanceId=None):
    """Tell that live room we have left, otherwise we linger there as a presenter."""
    try:
        import thread
        thread.start_new_thread(_do_leave, (instanceId,))
    except Exception:
        logger.exception('t5de: could not start leave thread')


def _do_leave(instanceId=None):
    state = live_state(instanceId)
    instance = state.get('instance')
    url = state.get('experienceUrl')
    try:
        if not url:
            logger.info('t5de: leave skipped for %r (not in a live room)', instance)
        else:
            _t5de_leave(url, instance)
    finally:
        state['leaveGeneration'] = state.get('leaveGeneration', 0) + 1
        clear_scene_participants('left live room', instance)
        if str(_LIVE.get('currentRoom')) == str(instance):
            _LIVE['currentRoom'] = None
        key = str(instance) if instance is not None else ''
        (_LIVE.get('rooms') or {}).pop(key, None)
        logger.info('t5de: live-room state cleared for %r after leave (still live: %r)', instance, live_instances())

    return


def post_set_seat(seat, furni, instanceId=None):
    """Publish a seat change to that live room (movement)."""
    try:
        import thread
        thread.start_new_thread(_do_set_seat, (seat, furni, instanceId))
    except Exception:
        logger.exception('t5de: could not start setSeat thread')


_T5DE_REFUSED_SEATS = {}


def _t5de_http_error_info(exc):
    """(status, body) of a urllib2.HTTPError, or (None, None) for anything else.

    The experience endpoints answer 4xx with a JSON body such as
    `{"error": "SCENE-EXPERIENCE-017", "message": "Cannot take seat that is already taken"}`;
    without reading it, a normal refusal looks like a crashed request.
    """
    code = getattr(exc, 'code', None)
    if code is None:
        return (None, None)
    kept = getattr(exc, 't5de_body', None)
    if kept is not None:
        return (code, kept)
    body = ''
    try:
        fp = getattr(exc, 'fp', None)
        if fp is not None:
            body = fp.read()
            try:
                fp.close()
            except Exception:
                pass
    except Exception:
        body = ''
    return (code, body)


def _do_set_seat(seat, furni, instanceId=None):
    try:
        import json as _json
        state = live_state(instanceId)
        instance = state.get('instance')
        refusedKey = str(instance)
        refused = _T5DE_REFUSED_SEATS.get(refusedKey)
        if refused and refused[0] == str(seat) and refused[1] == str(furni):
            if _time.time() - refused[2] < 60.0:
                logger.info('t5de: setSeat skipped - seat %r/%r refused for %r recently',
                            seat, furni, instance)
                return
        url = state.get('experienceUrl')
        auth = _LIVE.get('auth')
        network = _LIVE.get('network')
        if not url or not auth or not network:
            logger.info('t5de: setSeat skipped for %r (missing exp/auth/network)', instance)
            return
        myId = None
        try:
            myId = int(auth[0])
        except Exception:
            myId = None

        seats = current_scene_seats(instance)
        for uid, val in seats.items():
            if not val:
                continue
            if uid == myId:
                # the client re-sends its own SeatAssignment on every state re-announce; the
                # server answers 017 for a seat we already hold, so skip it up front
                if str(val[0]) == str(seat) and str(val[1]) == str(furni):
                    logger.info('t5de: setSeat skipped - already seated at %r/%r in %r',
                                seat, furni, instance)
                    return
                continue
            # a seat is only taken when the same seat *of the same furniture* is held:
            # seat 1 of furni 1227 must not block seat 1 of furni 0
            if str(val[0]) == str(seat) and str(val[1]) == str(furni):
                logger.info('t5de: setSeat skipped - seat %r/%r already held by %r',
                            seat, furni, uid)
                return

        body = _json.dumps({'action': {'type': 'setSeat', 'payload': {'seat_furni_id': str(furni), 'seat_number': str(seat)}}})
        req, headers = network._generateRestRequest(url, auth, body)
        data, _info, status = network._downloadUrl(req, headers)
        logger.info('t5de: setSeat %r seat=%r furni=%r -> %r %r', instance, seat, furni, status, str(data)[:160])
    except Exception as exc:
        code, body = _t5de_http_error_info(exc)
        text = str(body)
        if code in (400, 409) and ('SCENE-EXPERIENCE-017' in text or 'already taken' in text
                                   or not text.strip()):
            # the logging transport reads the error body ("HTTP 400 Body: ..."), so by the time
            # this handler runs the body may already be consumed; on the setSeat action a 400
            # is the taken-seat refusal
            # the seat belongs to someone else: the hangout roster is authoritative, and
            # re-announcing our state must not turn this into an error every time
            try:
                _T5DE_REFUSED_SEATS[str(live_state(instanceId).get('instance'))] = (
                    str(seat), str(furni), _time.time())
            except Exception:
                pass
            logger.info('t5de: seat %r/%r already taken in %r - not retrying', seat, furni,
                        instanceId)
            return
        logger.exception('t5de: setSeat failed for %r/%r', seat, furni)

    return


def is_audience_room(instanceId=None):
    """True when the room is an audience (live) room - no chat exists for it."""
    if instanceId:
        return instanceId in _AUDIENCE_ROOMS
    return bool(_AUDIENCE_ROOMS)


_PENDING_HANGOUT = {}
_PENDING_AUDIENCE = {}

def set_audience_channel(queue, stateMount, messageMount, instanceId=None):
    """Remember the audience experience channel: it is where live-room chat/whispers live.

    A normal room whispers on its *chat* queue. A live room has no chat relation, but its
    hangout exposes an `audience_experience` with `queue=/exp/<id>/subexperiences` and
    `message_mount=audience_message_mount`; Desktop runs the live-room conversation there,
    which is why addressed messages belong on that queue rather than on the scene mount
    (the scene mount answers `not_allowed_to_perform_operation` for them).
    """
    if not queue or not messageMount:
        return
    state = live_state(instanceId)
    state['audienceQueue'] = queue
    state['audienceStateMount'] = stateMount
    state['audienceMsgMount'] = messageMount


def get_audience_channel(instanceId=None):
    state = live_state(instanceId)
    return (
     state.get('audienceQueue'), state.get('audienceMsgMount'))


def join_audience(instanceId=None):
    """Join the room's audience experience.

    Desktop's live-room chat lives on the audience side, and IMQ refuses publishes from
    clients that are not members of that experience (`not_allowed_to_perform_operation` when
    whispering on its mount). Joining uses the same action shape as the scene experience.
    """
    state = live_state(instanceId)
    instance = state.get('instance')
    url = state.get('audienceExperienceUrl')
    if not url:
        logger.info('t5de: no audience experience url for %r', instance)
        return False
    if state.get('audienceJoined'):
        return True
    try:
        status, data = _t5de_json_request(url, _LIVE.get('auth'), {'action': {'type': 'join'}})
        logger.info('t5de: audience join for %r -> %r %r', instance, status, str(data)[:300])
        if status == 200:
            state['audienceJoined'] = True
            return True
    except Exception as exc:
        code, body = _t5de_http_error_info(exc)
        text = str(body)
        if code == 400 and ('AUDIENCE-EXPERIENCE-005' in text
                            or 'already participating' in text):
            # the server says we are already in the audience experience: that is success for
            # our purpose (the flag only gates publish permission)
            state['audienceJoined'] = True
            logger.info('t5de: audience already joined for %r', instance)
            return True
        logger.exception('t5de: audience join failed for %r', instance)

    return False


def audience_joined(instanceId=None):
    return bool(live_state(instanceId).get('audienceJoined'))


def _t5de_queue_audience(queue, stateMount, messageMount, instanceId=None):
    if not queue or not messageMount:
        return
    state = live_state(instanceId)
    _PENDING_AUDIENCE[str(state.get('instance'))] = (queue, stateMount, messageMount)
    logger.info('t5de: queued audience subscribe for %r: %r (%r)', state.get('instance'), queue, messageMount)


def consume_pending_audience(instanceId=None):
    if instanceId is not None:
        entry = _PENDING_AUDIENCE.pop(str(instanceId), None)
        if not entry:
            return (None, None, None)
        return entry
    if not _PENDING_AUDIENCE:
        return (None, None, None)
    else:
        key = _PENDING_AUDIENCE.keys()[0]
        return _PENDING_AUDIENCE.pop(key)


def _t5de_queue_hangout(queue, stateMount, messageMount, instanceId=None):
    """Stash a hangout queue for the main thread to subscribe to (per room)."""
    if not queue:
        return
    state = live_state(instanceId)
    _PENDING_HANGOUT[str(state.get('instance'))] = (queue, stateMount, messageMount)
    logger.info('t5de: queued hangout subscribe for %r: %r', state.get('instance'), queue)


def consume_pending_hangout(instanceId=None):
    """Called from a @task (main thread); pops *that* room's pending hangout queue.

    A window must never take another room's channel: with two live rooms open the two
    StateBroadcasters poll independently, and stealing would leave one room unsubscribed.
    """
    if instanceId is not None:
        entry = _PENDING_HANGOUT.pop(str(instanceId), None)
        if not entry:
            return (None, None, None)
        queue, stateMount, messageMount = entry
        return (
         queue, stateMount, messageMount)
    else:
        if not _PENDING_HANGOUT:
            return (None, None, None)
        key = _PENDING_HANGOUT.keys()[0]
        queue, stateMount, messageMount = _PENDING_HANGOUT.pop(key)
        return (
         queue, stateMount, messageMount)


def _t5de_resolve_chat_id(gateway, instanceId):
    """Ask REST for the room's chat id; the legacy XML-RPC path cannot find audience chats."""
    try:
        note_room_entry(instanceId)
    except Exception:
        logger.exception('t5de: could not note room entry for %r', instanceId)
    else:
        state = live_state(instanceId)
        if state.get('experienceUrl') and state.get('queue'):
            logger.info('t5de: already discovered %r this session, skipping re-discovery', instanceId)
            return _CHAT_ID_CACHE.get(instanceId)
        result = None
        try:
            import json
            auth = gateway._requestUserInfoForRestCall()
            network = gateway._network()
            url = 'https://api.imvu.com/room/room-%s' % instanceId
            req, headers = network._generateRestRequest(url, auth, None)
            data, _info, status = network._downloadUrl(req, headers)
            logger.info('t5de: REST GET %s -> %r (%d bytes)', url, status, len(data))
            doc = json.loads(data)
            denorm = doc.get('denormalized') or {}
            logger.info('t5de: envelope documents: %r', list(denorm.keys()))
            root = denorm.get(doc.get('id')) or {}
            rootData = root.get('data') or {}
            isAudience = bool(rootData.get('supports_audience'))
            logger.info('t5de: room supports_audience=%r  data keys: %r', isAudience, sorted(rootData.keys()))
            relations = root.get('relations') or {}
            logger.info('t5de: relation keys: %r', sorted(relations.keys()) if hasattr(relations, 'keys') else relations)
            if not isAudience:
                logger.info('t5de: ordinary room, leaving chatId untouched')
                _CHAT_ID_CACHE[instanceId] = None
                return
            _AUDIENCE_ROOMS.add(instanceId)
            logger.info('t5de: marked %r as an audience room', instanceId)
            chatUrl = relations.get('chat') if hasattr(relations, 'get') else None
            logger.info('t5de: chat relation url: %r', chatUrl)
            hangoutUrl = relations.get('hangout_experience') if hasattr(relations, 'get') else None
            logger.info('t5de: hangout_experience url: %r', hangoutUrl)
            if hangoutUrl:
                try:
                    hreq, hheaders = network._generateRestRequest(hangoutUrl, auth, None)
                    hdata, _hi, hstatus = network._downloadUrl(hreq, hheaders)
                    logger.info('t5de: hangout GET -> %r (%d bytes)', hstatus, len(hdata))
                    hdoc = json.loads(hdata)
                    hdenorm = hdoc.get('denormalized') or {}
                    logger.info('t5de: hangout documents: %r', list(hdenorm.keys()))
                    hroot = hdenorm.get(hdoc.get('id')) or {}
                    hfields = hroot.get('data') or {}
                    logger.info('t5de: hangout data keys: %r', sorted(hfields.keys()))
                    for field in ('queue', 'state_mount', 'message_mount', 'chat',
                                  'type', 'experience_type'):
                        if field in hfields:
                            logger.info('t5de: hangout.data[%r] = %r', field, hfields[field])

                    hrel = hroot.get('relations') or {}
                    logger.info('t5de: hangout relation keys: %r', sorted(hrel.keys()) if hasattr(hrel, 'keys') else hrel)
                    for relName in ('scene_experience', 'audience_experience'):
                        relUrl = hrel.get(relName) if hasattr(hrel, 'get') else None
                        if not relUrl:
                            continue
                        try:
                            xreq, xheaders = network._generateRestRequest(relUrl, auth, None)
                            xdata, _xi, xstatus = network._downloadUrl(xreq, xheaders)
                            xdoc = json.loads(xdata)
                            xdenorm = xdoc.get('denormalized') or {}
                            xroot = xdenorm.get(xdoc.get('id')) or {}
                            xf = xroot.get('data') or {}
                            logger.info('t5de: %s -> %r queue=%r state_mount=%r msg_mount=%r', relName, xstatus, xf.get('queue'), xf.get('state_mount'), xf.get('message_mount'))
                            if relName == 'audience_experience':
                                set_audience_channel(xf.get('queue'), xf.get('state_mount'), xf.get('message_mount'), instanceId)
                                _t5de_queue_audience(xf.get('queue'), xf.get('state_mount'), xf.get('message_mount'), instanceId)
                                try:
                                    live_state(instanceId)['audienceExperienceUrl'] = relUrl
                                    import thread
                                    thread.start_new_thread(join_audience, (instanceId,))
                                except Exception:
                                    logger.exception('t5de: could not start the audience join')

                            _t5de_queue_hangout(xf.get('queue'), xf.get('state_mount'), xf.get('message_mount'), instanceId)
                            if relName == 'scene_experience':
                                set_live_queue(xf.get('queue'), xf.get('message_mount'), relUrl, instanceId)
                                set_live_rest_context(auth, network)
                        except Exception:
                            logger.exception('t5de: %s fetch failed', relName)

                    sceneJoinUrl = hrel.get('scene_experience') if hasattr(hrel, 'get') else None
                    logger.info('t5de: scene experience is %r - join deferred until subscribed', sceneJoinUrl)
                    _t5de_queue_hangout(hfields.get('queue'), hfields.get('state_mount'), hfields.get('message_mount'), instanceId)
                    if hasattr(hrel, 'get') and hrel.get('chat'):
                        chatUrl = hrel.get('chat')
                        logger.info('t5de: chat found on experience: %r', chatUrl)
                except Exception:
                    logger.exception('t5de: hangout fetch failed')

            sceneUrl = 'https://api.imvu.com/scene/scene-%s' % instanceId
            try:
                sreq, sheaders = network._generateRestRequest(sceneUrl, auth, None)
                sdata, _si, sstatus = network._downloadUrl(sreq, sheaders)
                logger.info('t5de: scene GET %s -> %r (%d bytes)', sceneUrl, sstatus, len(sdata))
                sdoc = json.loads(sdata)
                sdenorm = sdoc.get('denormalized') or {}
                logger.info('t5de: scene documents: %r', list(sdenorm.keys()))
                sroot = sdenorm.get(sdoc.get('id')) or {}
                logger.info('t5de: scene data: %r', str(sroot.get('data'))[:1800])
                srel = sroot.get('relations') or {}
                logger.info('t5de: scene relation keys: %r', sorted(srel.keys()) if hasattr(srel, 'keys') else srel)
            except Exception:
                logger.exception('t5de: scene fetch failed')

            if chatUrl:
                try:
                    creq, cheaders = network._generateRestRequest(chatUrl, auth, None)
                    cdata, _ci, cstatus = network._downloadUrl(creq, cheaders)
                    logger.info('t5de: chat edge GET -> %r (%d bytes)', cstatus, len(cdata))
                    cdoc = json.loads(cdata)
                    cdenorm = cdoc.get('denormalized') or {}
                    logger.info('t5de: chat edge documents: %r', list(cdenorm.keys()))
                    for key in cdenorm.keys():
                        if '/chat/' in key:
                            chatUrl = key
                            break

                except Exception:
                    logger.exception('t5de: chat edge fetch failed')

            candidates = list(denorm.keys())
            if chatUrl:
                candidates.append(chatUrl)
            for key in candidates:
                if '/chat/' in key:
                    tail = key.split('?')[0].rstrip('/').rsplit('-', 1)[(-1)]
                    try:
                        result = int(tail)
                    except ValueError:
                        result = None

                    logger.info('t5de: chat %r -> chatId %r', key, result)
                    break
            else:
                logger.info('t5de: no chat id found anywhere')

        except Exception:
            logger.exception('t5de: REST chat resolution failed for %r', instanceId)

    _CHAT_ID_CACHE[instanceId] = result
    return result


class ChatGateway(object):

    def __init__(self, serviceProvider, xmlrpcGatewayFactory=XmlrpcGateway.XmlrpcGateway):
        self.__authData = (None, None)
        self.__restAuthData = (None, None, None)
        hostInfo = imvu.gateway.getXmlrpcHostInfo(imvu.gateway.CHAT)
        chatGateway = xmlrpcGatewayFactory(serviceProvider, hostInfo, self)
        self.__chatProxy = imvu.gateway.LoggingServerProxy(chatGateway.getServerProxy())
        self.__network = serviceProvider.network
        self.__serviceProvider = serviceProvider
        return

    def _t5de_service_provider(self):
        return self.__serviceProvider

    def setAuthData(self, authData, restAuthData):
        assertInRelease((None, None) == self.__authData, self.__authData)
        self.__authData = authData
        self.__restAuthData = restAuthData
        try:
            set_live_rest_context(restAuthData, self.__network, self.__serviceProvider)
            logger.info('t5de: rest context available from login - live rooms listable without joining')
        except Exception:
            logger.exception('t5de: could not stash rest context')
        else:
            try:
                import thread
                thread.start_new_thread(fetch_live_rooms, ())
                logger.info('t5de: live rooms prefetch started at login')
            except Exception:
                logger.exception('t5de: could not start login prefetch')
            else:
                try:
                    watch_invites()
                except Exception:
                    logger.exception('t5de: could not start invite watcher')

                try:
                    tune_asset_cache()
                except Exception:
                    logger.exception('t5de: could not tune the asset cache')

                try:
                    apply_frame_rate()
                except Exception:
                    logger.exception('t5de: could not apply the frame rate')

                try:
                    watch_frame_rate_pref()
                except Exception:
                    logger.exception('t5de: could not watch the frame rate preference')

                try:
                    start_memory_display()
                except Exception:
                    logger.exception('t5de: could not start the memory display')

                try:
                    start_background_fps()
                except Exception:
                    logger.exception('t5de: could not start the background frame rate')

                try:
                    start_cache_maintenance()
                except Exception:
                    logger.exception('t5de: could not start cache maintenance')

                try:
                    import thread
                    thread.start_new_thread(log_patch_health, ())
                except Exception:
                    logger.exception('t5de: could not start the patch health check')

        return

    def clearAuthData(self):
        self.__authData = (None, None)
        self.__restAuthData = (None, None, None)
        return

    def _requestUserInfoForXmlrpcCall(self):
        return self.__authData

    def _requestUserInfoForRestCall(self):
        return self.__restAuthData

    def _network(self):
        return self.__network

    @retryOnPow
    @threadtask
    def getOrMakeChat(self, userId, activity=None, chatId=None, publicRoom=None, private=None, chatNowParams=None):
        args = dict(userId=userId, version=__version__)
        if isinstance(activity, basestring) and activity.startswith('publicroom-') and not chatId:
            resolvedId = _t5de_resolve_chat_id(self, activity[len('publicroom-'):])
            if resolvedId:
                chatId = resolvedId
                logger.info('t5de: attaching to REST chatId %r instead of making one', chatId)
        if activity is not None:
            args['activity'] = activity
        if chatId is not None:
            args['chatId'] = chatId
        if publicRoom is not None:
            args['publicroom'] = publicRoom
        if private is not None:
            args['private'] = private
        if chatNowParams is not None:
            args['chatnowparams'] = chatNowParams
        logger.info('getOrMakeChat(): args: %r', args)
        result = self.__chatProxy.chat.getOrMakeChat(args)
        logger.info('getOrMakeChat(): result: %r', result)
        return result

    @retryOnPow
    @threadtask
    def getParticipants(self, userId, chatId, roomInstanceId=None):
        synthetic = current_scene_participants(roomInstanceId)
        if synthetic is not None:
            filtered = [ p for p in synthetic if p.get('userId') != userId ]
            logger.info('t5de: serving %d scene participants (%d after excluding self %r) for %r', len(synthetic), len(filtered), userId, roomInstanceId or current_room_instance())
            return filtered
        else:
            instance = roomInstanceId or current_room_instance()
            if chatId and instance and is_audience_room(instance):
                try:
                    args = dict(userId=userId, chatId=chatId)
                    result = self.__chatProxy.chat.getParticipants(args)
                    logger.info('t5de: audience-room participants from chat proxy: %r', str(result)[:200])
                    if result is not None:
                        return result
                except Exception:
                    logger.info('t5de: chat proxy participants unavailable for chatId %r', chatId)

                logger.info('t5de: no roster yet for %r (chatId=%r) - empty participant list', instance, chatId)
                return []
            if not chatId:
                logger.info('t5de: no roster yet for %r (chatId=%r) - empty participant list', instance, chatId)
                return []
            args = dict(userId=userId, chatId=chatId)
            return self.__chatProxy.chat.getParticipants(args)

    @retryOnPow
    @threadtask
    def terminateChat(self, userId, chatId):
        args = dict(userId=userId, chatId=chatId)
        return self.__chatProxy.chat.terminateChat(args)

    @retryOnPow
    @threadtask
    def attemptInvite(self, userId, partnerId, chatId=0, inviteId=None, location=0):
        args = dict(userId=userId, version=__version__, partnerId=partnerId, chatId=chatId, location=location)
        if inviteId is not None:
            args['inviteId'] = inviteId
        return self.__chatProxy.chat.attemptInvite(args)

    @retryOnPow
    @threadtask
    def leaveInviteAwayNote(self, userId, inviteId, awayNote):
        args = dict(userId=userId, inviteId=inviteId, awayNote=awayNote)
        return self.__chatProxy.chat.leaveInviteAwayNote(args)

    @retryOnPow
    @threadtask
    def acceptInvite(self, *args):
        return self.__chatProxy.chat.acceptInvite(*args)

    @retryOnPow
    @threadtask
    def declineInvite(self, *args):
        return self.__chatProxy.chat.declineInvite(*args)

    @retryOnPow
    @threadtask
    def bootOutOfChat(self, *args):
        return self.__chatProxy.chat.bootOutOfChat(*args)

    @retryOnPow
    @threadtask
    def setChatRoomInstanceId(self, *args):
        return self.__chatProxy.chat.setChatRoomInstanceId(*args)

    @retryOnPow
    @threadtask
    def getChatIdForRoomInstance(self, *args):
        return self.__chatProxy.chat.getChatIdForRoomInstance(*args)

    @retryOnPow
    @threadtask
    def getChatRoomInstanceId(self, *args):
        return self.__chatProxy.chat.getChatRoomInstanceId(*args)


def _t5de_probe_card_hooks():
    import time
    dumped = False
    for _attempt in range(120):
        time.sleep(2)
        try:
            from imvu.client import modemanager as _mm
        except Exception:
            if not dumped:
                continue
            continue
        else:
            try:
                cls = _mm.ModeManager
                if not dumped:
                    dumped = True
                    try:
                        names = [ n for n in dir(cls) if 'oom' in n or 'ard' in n ]
                    except Exception:
                        names = [
                         '<dir failed>']
                    else:
                        logger.info('t5de: ModeManager card attrs: %r', names)
                        try:
                            import imvu.dialog as _d
                            logger.info('t5de: dialog module attrs: %r', [ n for n in dir(_d) if 'Card' in n or 'Room' in n ])
                        except Exception:
                            logger.exception('t5de: dialog module dump failed')

                if getattr(cls, '_t5de_card_patched', False):
                    return
                target = None
                for cand in dir(cls):
                    if 'RoomCardModal' in cand or 'showRoomCardModal' in cand:
                        target = cand
                        break

                if not target:
                    continue
                orig = getattr(cls, target)
                logger.info('t5de: patching card hook %r', target)

                def _t5de_hook(self, *args, **kwargs):
                    try:
                        info = None
                        for a in args:
                            if isinstance(a, dict):
                                info = a
                                break

                        inst = None
                        if info is not None:
                            inst = info.get('roomInstanceId') or info.get('room_instance_id')
                        if inst:
                            occ = get_fresh_room_occupants(inst)
                            if occ is None:
                                occ = fetch_room_occupants(inst, force=True)
                            if not is_live_room(inst):
                                logger.info('t5de: card %r is an ordinary room - keeping the legacy occupants', inst)
                            else:
                                info['t5deLive'] = True
                                try:
                                    viewers = audience_viewers(inst)
                                except Exception:
                                    viewers = []
                                if viewers:
                                    # the card already has a "viewer" row style for
                                    # presenter:false entries; viewers go after the presenters
                                    info['t5deOccupants'] = list(occ) + list(viewers)
                                else:
                                    info['t5deOccupants'] = occ
                                logger.info('t5de: injected %d occupants and %d viewers for live room %r', len(occ), len(viewers), inst)
                                ownerCid = room_owner_cid(inst)
                                if ownerCid:
                                    info['owner_cid'] = ownerCid
                                    try:
                                        doc = fetch_user_doc(ownerCid, blocking=True)
                                    except Exception:
                                        doc = {}

                                    ownerName = (doc or {}).get('name') or ''
                                    if ownerName:
                                        info['owner'] = ownerName
                                        info['customers_name'] = ownerName
                                    logger.info('t5de: live room %r owner %r (cid %r)', inst, ownerName, ownerCid)
                    except Exception:
                        logger.exception('t5de: card hook failed')

                    return orig(self, *args, **kwargs)

                setattr(cls, target, _t5de_hook)
                cls._t5de_card_patched = True
                logger.info('t5de: room card hook installed on %r', target)
                return
            except Exception:
                logger.exception('t5de: card hook probe failed')
                return

    logger.info('t5de: card hook probe gave up')
    return


try:
    import thread as _t5de_thread
    _t5de_thread.start_new_thread(_t5de_probe_card_hooks, ())
    logger.info('t5de: card hook probe started')
except Exception:
    pass