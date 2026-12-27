import struct

from ...patch import BinaryPatch

TARGET_FPS = 60


class FrameRatePatch(BinaryPatch):
    """
    Raises the client's frame rate from 30 to 60 frames per second.

    The 30 fps step is baked into zero.dll in three places that all have to move
    together:

    * ``millisecondsPerFrame`` - the frame budget the frame loop waits between
      steps, and the per-frame animation step read by SceneViewer, SceneObject
      and the particle system;
    * ``secondsPerFrame`` - the same step as float seconds, read by the effect
      code;
    * the 33.0f literal FrameIntervalMaker divides elapsed time by to count
      animation steps (and ``FrameInterval::getSeconds`` multiplies by).

    Patching only the first two leaves the animation steps counted at 33 ms, so
    the simulation stays at 30 Hz while the render loop runs at 60 Hz: the frame
    rate readout (which counts animation steps) does not move, and animations
    advance by half as much per rendered frame (half speed). All three go to the
    60 fps values (16 ms / 0.016 s) so the simulation runs at 60 Hz and keeps its
    wall-clock speed.
    """

    MODULE = 'zero.dll'
    MILLISECONDS_OFFSET = 0x29c0c
    SECONDS_OFFSET = 0x29c10
    INTERVAL_LITERAL_OFFSET = 0x29dd4
    MILLISECONDS_PER_FRAME = 1000 // TARGET_FPS
    SECONDS_PER_FRAME = MILLISECONDS_PER_FRAME / 1000.0

    def __init__(self):
        super(FrameRatePatch, self).__init__()

        self.register_slot(
            'MILLISECONDS_PER_FRAME', self.MODULE, self.MILLISECONDS_OFFSET,
            struct.pack('<I', 1000 // 30), struct.pack('<I', self.MILLISECONDS_PER_FRAME)
        )
        self.register_slot(
            'SECONDS_PER_FRAME', self.MODULE, self.SECONDS_OFFSET,
            struct.pack('<f', 1.0 / 30), struct.pack('<f', self.SECONDS_PER_FRAME)
        )
        self.register_slot(
            'FRAME_INTERVAL_LITERAL', self.MODULE, self.INTERVAL_LITERAL_OFFSET,
            struct.pack('<f', 33.0), struct.pack('<f', float(self.MILLISECONDS_PER_FRAME))
        )
