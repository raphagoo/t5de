# Whole-file patch sources

Most T5DE patches edit one function or one line of the client. Two features are too big for
that, so the patched file is kept here in full and copied over the client at build time:

```
sources/python/<module>.py       installed as library/<module>.pyo, replacing the module
sources/interface/<path>         installed into ui/chrome/imvuContent.jar
sources/runtime/cache_policy.py  installed next to the client as IMVUClient/_t5de_kit/cache_policy.py
```

The installers are `t5de/patches/python/KitPythonPatch.py` and
`t5de/patches/interface/KitInterfacePatch.py`; they run as part of the normal
`python -m t5de --patch` flow.

## Python modules

| module | what it adds |
|---|---|
| `imvu/gateway/ChatGateway.py` | live-room REST discovery, `room_list`, roster, chat channel, seat/leave publishing, room-card occupants (cached with an 8 s TTL, invalidated when the chat-rooms tab reopens), invitations, whispers, cache maintenance, asset-cache budget |
| `im/StateBroadcaster.py` | IMQ subscriptions, roster/outfit/seat publishing, incoming chat dispatch |
| `im/meet.py` | connecting to a room that has no chat server (live rooms), dispatcher registration, leave on close |
| `imvu/mode/ChatRoomsMode.py` | live-room prefetch and the `t5deLiveRooms` / `t5deRoomOccupants` calls |
| `imvu/mode/HasSessionWindow.py` | suppress the generic teardown for rooms joined without a chat |
| `imvu/imq/MQManager.py` | tolerate missing queues, route chat to the live mount, intercept seat changes |
| `imvu/imq/servereventtransport.py` | log every server event, forward invite-shaped ones |
| `imvu/gecko/StandardGeckoListener.py` | host the invite popup call on the main thread |
| `imvu/fs/windows.py` | keep the extracted-texture cache out of Temporary Internet Files |

## Interface files

`chat_rooms/ChatModeAllRooms.js`, `chat_rooms/ChatRoomsMode.js`, `dialogs/room_card/*` and
`tool/notification_center/*`. They already include the room-card extras that the old
`RoomCardPatch` added (visitor/boot counts, owner row), so that patch was removed.

## Editing these

They are decompiled 554.8 sources (the whole-file modules are unchanged in 554.10): keep them Python 2.7 compatible, and remember that a
client update replaces `library.zip` and the jar, so a new IMVU build means re-decompiling
and re-applying the change (see `scripts/decompile.py`).
