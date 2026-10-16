import struct

from ...patch import BinaryPatch

TARGET_FPS = 60


class FrameRatePatch(BinaryPatch):
    """
    Raises the client's frame rate from 30 to 60 frames per second.

    SceneWindow's frame scheduler reads zero.dll's millisecondsPerFrame as the
    budget for a single frame (FrameTimeoutCalculator::getTimeout), so the client
    renders at most 1000 / millisecondsPerFrame frames per second. secondsPerFrame
    is the same budget expressed in seconds and is what animations advance by, so
    both are patched together - patching only one of them would run animations at
    the wrong speed.
    """

    MODULE = 'zero.dll'
    MILLISECONDS_OFFSET = 0x29c0c
    SECONDS_OFFSET = 0x29c10

    def __init__(self):
        super(FrameRatePatch, self).__init__()

        milliseconds_per_frame = 1000 // TARGET_FPS
        seconds_per_frame = milliseconds_per_frame / 1000.0

        self.register_slot(
            'MILLISECONDS_PER_FRAME', self.MODULE, self.MILLISECONDS_OFFSET,
            struct.pack('<I', 1000 // 30), struct.pack('<I', milliseconds_per_frame)
        )
        self.register_slot(
            'SECONDS_PER_FRAME', self.MODULE, self.SECONDS_OFFSET,
            struct.pack('<f', 1.0 / 30), struct.pack('<f', seconds_per_frame)
        )
