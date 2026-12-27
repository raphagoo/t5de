from ...patch import PythonPatch

# Inserted into imvu/log.py in front of xmlRpcFilter, which formats every record for the log
# file, stdout and the error buffer. Doing it there covers all modules, stock and T5DE alike.
FILTER = r'''
T5DE_HIDDEN = '<hidden>'
T5DE_COMMAND = '(?:msg|use|uid|imvu|putOnOutfit|removeOutfit|hiresnobg|hiressnap)'
T5DE_LOG_RULES = [
 # Request with userId,key,auth = (123,'...','...')
 (re.compile('(userId,key,auth = \\([^,]*,).*'), '\\1' + T5DE_HIDDEN + ')'),
 (re.compile('(got auth challenge: ).*'), '\\1' + T5DE_HIDDEN),
 # 'securityKey': '...', 'imq_cookie': '...', 'X-imvu-auth': '...'
 (re.compile('(?i)(\\\\*[\'"][\\w.-]*(?:auth|sauce|cookie|token|secret|password|securitykey|authcode|csid)[\\w.-]*\\\\*[\'"]\\s*:\\s*[ub]?)(\\\\*[\'"])(?:(?!\\2).)*\\2'), '\\1\\2' + T5DE_HIDDEN + '\\2'),
 (re.compile('(?i)([?&;](?:[\\w-]*(?:token|sauce|secret|password)|auth|key)=)[^&\\s\'"\\\\]+'), '\\1' + T5DE_HIDDEN),
 # chat, whispers and IMs; protocol commands such as *msg stay readable
 (re.compile('(notifyNewMessage called for \\S*?/u?)[\'"](?!\\*' + T5DE_COMMAND + '\\b).*'), '\\1' + T5DE_HIDDEN),
 (re.compile('(sendImMessage\\(\\): messageText: u?)[\'"](?!\\*' + T5DE_COMMAND + '\\b).*'), '\\1' + T5DE_HIDDEN),
 (re.compile('(notifyChatMessage: u?)[\'"](?!\\*' + T5DE_COMMAND + '\\b).*'), '\\1' + T5DE_HIDDEN),
 (re.compile('(flushMessages dequeued messages ).*?\\(u?[\'"](?!\\*' + T5DE_COMMAND + '\\b).*'), '\\1' + T5DE_HIDDEN),
]
T5DE_MESSAGE_RULE = re.compile('(\\\\*["\'](?:message|content)\\\\*["\']\\s*:\\s*u?)(\\\\*["\'])(?!\\*' + T5DE_COMMAND + '\\b).*?(?=,\\s*\\\\*["\'](?:userId|user_id|to|chatId|audienceId|timestamp|type|status|error)\\\\*["\']\\s*:|$)', re.M)


def t5dePrivacyFilter(message):
    """Drop credentials and private messages from a formatted log line."""
    try:
        for rule, replacement in T5DE_LOG_RULES:
            message = rule.sub(replacement, message)

        if 'Body: {"status":"failure"' not in message:
            message = T5DE_MESSAGE_RULE.sub('\\1' + T5DE_HIDDEN, message)
        return message
    except Exception:
        return 't5de: log line withheld (could not be filtered)'


def xmlRpcFilter(handler, record, excludePing):
    return t5dePrivacyFilter(t5deStockXmlRpcFilter(handler, record, excludePing))


'''


class LogPrivacyPatch(PythonPatch):
    """
    Keeps credentials and private messages out of IMVULog.log.

    The stock client logs the session key and request signature of every XML-RPC call, the
    login response (securityKey, imq_cookie, ...) and the text of every chat message, so a
    log posted for support gave all of that away.
    """

    def __init__(self):
        super(LogPrivacyPatch, self).__init__()
        self.register('LOG_PRIVACY', 'imvu/log.py', r'^def xmlRpcFilter')

    def patch(self, context):
        for line in FILTER.strip('\n').split('\n'):
            context.write(line)
        context.write()
        context.write()
        context.write(context.line.replace('def xmlRpcFilter', 'def t5deStockXmlRpcFilter'))
