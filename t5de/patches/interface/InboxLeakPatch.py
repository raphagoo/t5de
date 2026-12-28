from ...patch import InterfacePatch


class InboxLeakPatch(InterfacePatch):
    """
    Frees the old inbox rows when the lists are refreshed.

    The messages and missed chat lists are rebuilt every five minutes. Every row adds
    click handlers and a date tooltip, and YUI keeps all of them (with the removed row)
    until they are taken off explicitly, which the stock pages never do. Left open for
    hours, that alone used up a good part of the client's 4 GB address space.
    """

    FILES = (('MESSAGES', 'inbox/MessageList.js'),
             ('MISSED', 'inbox/MissedChatList.js'),
             ('MATCHED', 'inbox/GetMatchedList.js'))

    def __init__(self):
        super(InboxLeakPatch, self).__init__()

        for name, path in self.FILES:
            self.register('INBOX_FREE_ROWS_' + name, path,
                          r'this\.dataTable\.onDataReturnInitializeTable\(req, resp, payload\);')
            self.register('INBOX_TOOLTIP_' + name, path,
                          r"var tooltip = new YAHOO\.widget\.Tooltip\('date-time', ")

    def patch(self, context):
        if context.pattern.startswith('INBOX_FREE_ROWS_'):
            context.write('try {', indent=2)
            context.write('var t5deTips = this.t5deTooltips || [], t5deRows = this.dataTable.getTbodyEl().rows, t5de;', indent=3)
            context.write('this.t5deTooltips = [];', indent=3)
            context.write('for (t5de = 0; t5de < t5deTips.length; t5de++) { t5deTips[t5de].destroy(); }', indent=3)
            context.write('for (t5de = 0; t5de < t5deRows.length; t5de++) { YAHOO.util.Event.purgeElement(t5deRows[t5de], true); }', indent=3)
            context.write('} catch (e) { /* never keep the inbox from refreshing */ }', indent=2)
            context.write(context.line)
        elif context.pattern.startswith('INBOX_TOOLTIP_'):
            context.write(context.line)
            context.write('(this.t5deTooltips = this.t5deTooltips || []).push(tooltip);', indent=2)
        else:
            context.write(context.line)
