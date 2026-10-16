from ...patch import InterfacePatch


class RadioAutoPlayPatch(InterfacePatch):
    """
    Keeps room radios off until you start one yourself.

    On entering a room the client bootstraps the room's radio state and starts
    playing whenever the server reports playback_status 'playing', which means
    every room with a radio starts playing at you. Playback is tracked with a
    per-room flag that only the radio panel's play/stop buttons set, so a room's
    radio no longer starts on its own but can still be played normally.
    """

    def __init__(self):
        super(RadioAutoPlayPatch, self).__init__()

        self.register('RADIO_TRACK_PLAYBACK', 'tool/radio/RadioTool.js',
                      r"this\.pendingPlaybackStatusAfterLoad = '';")
        self.register('RADIO_TRACK_PLAYBACK_COMMAND', 'tool/radio/RadioTool.js',
                      r'postCommand: function \(action, stationUrl\) \{')
        self.register('RADIO_DISABLE_AUTOPLAY', 'tool/radio/RadioTool.js',
                      r'var playbackStatus = data\.playback_status;')
        self.register('RADIO_RESET_ON_ROOM', 'tool/radio/RadioTool.js',
                      r"this\.imvu\.call\('loadRadioRoomBootstrap'\);")

    def patch(self, context):
        if context.pattern == 'RADIO_TRACK_PLAYBACK':
            context.write(context.line)
            context.write('this.playbackRequestedByUser = false;', indent=1)
        elif context.pattern == 'RADIO_TRACK_PLAYBACK_COMMAND':
            context.write(context.line)
            context.write("if ((action === 'play') || (action === 'stop')) {", indent=2)
            context.write("this.playbackRequestedByUser = (action === 'play');", indent=3)
            context.write("}", indent=2)
        elif context.pattern == 'RADIO_DISABLE_AUTOPLAY':
            context.write(context.line)
            context.write('if (!this.playbackRequestedByUser) {', indent=2)
            context.write("playbackStatus = 'stopped';", indent=3)
            context.write("}", indent=2)
        elif context.pattern == 'RADIO_RESET_ON_ROOM':
            context.write('this.playbackRequestedByUser = false;', indent=2)
            context.write(context.line)
        else:
            context.write(context.line)
