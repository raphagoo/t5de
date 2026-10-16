from ...patch import PythonPatch


class AnimationSpeedPatch(PythonPatch):
    """
    Applies the animation speed preference for every account.

    SceneWindow reads frameIntervalMultiplier when the scene viewer is created
    and whenever the preference changes, but IMVU only honours it for legacy
    account ids and hardcodes 1.0 for everyone else. Always read the preference
    so the Settings > Advanced slider takes effect.
    """

    def __init__(self):
        super(AnimationSpeedPatch, self).__init__()

        self.register('ENABLE_ANIMATION_SPEED_MULTIPLIER', 'imvu/client/scenewindow.py',
                      r'def __getMultiplier')

    def patch(self, context):
        context.write(context.line)
        context.write("return self.__serviceProvider.prefService.getPref('frameIntervalMultiplier')",
                      indent=2)
        context.seek(4)
