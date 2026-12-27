from ...patch import PythonPatch


class UsageDataPatch(PythonPatch):
    """
    Stops the client reporting activity to IMVU unless 'sendUsageData' is switched on.

    Every "fact" (rooms visited, seat changes, modes opened, time in rooms, memory use, ...)
    goes through FactReporter.recordFact. The session heartbeat is kept, because the server
    may rely on it, but without its memory statistics and error keys.
    """

    def __init__(self):
        super(UsageDataPatch, self).__init__()
        self.register('NO_FACTS', 'imvu/account.py', r"^        if not params\.get\('customers_id'\):")
        self.register('BARE_SESSION_EVENTS', 'imvu/account.py',
                      r"^ +logger\.info\('notifyClientSessionEvent\(\): blocking")

    def patch(self, context):
        if context.pattern == 'NO_FACTS':
            context.write("if not self.__serviceProvider.prefService.getPref('sendUsageData'):", indent=2)
            context.write('return', indent=3)
            context.write(context.line)
        else:
            context.write("if not self.__serviceProvider.prefService.getPref('sendUsageData'):", indent=3)
            context.write("event = {'event_type': event['event_type']}", indent=4)
            context.write(context.line)
