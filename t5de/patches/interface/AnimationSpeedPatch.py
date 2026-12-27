from ...patch import InterfacePatch


class AnimationSpeedPatch(InterfacePatch):
    """
    Shows the animation speed slider in Settings > Advanced.

    The slider is fully wired up in the settings UI and drives the
    frameIntervalMultiplier preference, which SceneWindow passes to the scene
    viewer's FrameIntervalMaker to scale how far animations advance per frame.
    IMVU gates both the slider and the preference on a legacy account id, so
    anyone with a newer account gets no way to change animation speed and the
    preferred value is ignored.
    """

    def __init__(self):
        super(AnimationSpeedPatch, self).__init__()

        self.register('ENABLE_ANIMATION_SPEED_SLIDER', 'settings/SettingsController.js',
                      r"if \(imvu\.call\('getCustomerId'\) < 42000000\)\{")
        self.register('ADD_FRAME_RATE_SELECT', 'settings/SettingsController.js',
                      r"settings\.section_advanced\.push\(\{name:'frameIntervalMultiplier'")

    def patch(self, context):
        if context.pattern == 'ENABLE_ANIMATION_SPEED_SLIDER':
            context.write('if (true) {', indent=1)
        else:
            context.write(context.line)
            context.write("settings.section_advanced.push({name:'frameRateLimit'});", indent=2)
            context.write("settings.section_advanced.push('lowerBackgroundFps');", indent=2)
            context.write("settings.section_advanced.push('showMemoryUsage');", indent=2)
            context.write("settings.section_general.push('sendUsageData');", indent=2)
