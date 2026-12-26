from ...patch import PythonPatch


class PowWarningPatch(PythonPatch):
    """
    Silences the "Security Check / We are verifying you are human" popup.

    IMVU's anti-automation gate answers a REST call with HTTP 400 ``VERIFY-001`` or an
    XML-RPC Fault 110 ("Please update your client."). ``Network.handlePow()`` then solves
    the proof-of-work and retries the call, and one second later
    ``Network.displayPowWarning()`` pops an AlertDialog while the proof is in flight - the
    modal only flashes when the nonce is solved quickly.

    The proof-of-work itself is left alone, so requests still go through; only the dialog
    is skipped (the early return makes the rest of the original body unreachable).
    """

    def __init__(self):
        super(PowWarningPatch, self).__init__()

        self.register('SILENCE_POW_WARNING', 'imvu/network.py', r'def displayPowWarning')

    def patch(self, context):
        context.write(context.line)
        context.write('return', indent=2)
