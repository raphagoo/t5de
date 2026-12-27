from ...patch import PythonPatch


class FrameRatePrefPatch(PythonPatch):
    """
    Registers the frameRateLimit preference (30/60/120/240) so Settings > Advanced can
    offer it as a select.

    A tuple pref type makes SettingsMode.handle_getPrefInfo answer menu_type 'select' with
    the tuple as valid_values (labels translated), which is what the settings page renders
    as a drop-down. The values are strings because the page calls setPref with the option's
    value as a string and Preference.setValue checks membership against the tuple.
    """

    def __init__(self):
        super(FrameRatePrefPatch, self).__init__()
        self.register('REGISTER_FRAME_RATE_PREF', 'imvu/prefs/__init__.py',
                      r"pref\('showFrameRate'")

    def patch(self, context):
        context.write(context.line)
        context.write(
            "pref('frameRateLimit', imvu.translation.LString('Frame rate'), "
            "(('30', imvu.translation.LString('30 FPS')), ('60', imvu.translation.LString('60 FPS')), "
            "('120', imvu.translation.LString('120 FPS')), ('240', imvu.translation.LString('240 FPS'))), '60')",
            indent=1)
        # T5DE: activity reporting is opt-in (see UsageDataPatch); memory readout in the title bar
        context.write("pref('sendUsageData', imvu.translation.LString('Send usage data to IMVU'), bool, False, recordFactOnChange=False)", indent=1)
        context.write("pref('showMemoryUsage', imvu.translation.LString('Show memory use in the title bar'), bool, True, recordFactOnChange=False)", indent=1)
        context.write("pref('lowerBackgroundFps', imvu.translation.LString('Lower to 15 FPS when IMVU is in the background'), bool, True, recordFactOnChange=False)", indent=1)
