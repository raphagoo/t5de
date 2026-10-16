from . import Patch


class BinaryPatch(Patch):
    """
    Base class for binary patches.

    A binary patch rewrites bytes at fixed offsets in a binary module. Slots are
    declared as (name, module, offset, expected, value); the bytes at the offset
    are checked against expected before value is written, so a patch that no
    longer applies fails instead of corrupting the module.
    """

    def __init__(self):
        super(BinaryPatch, self).__init__()

        self.slots = []

    def register_slot(self, name, module, offset, expected, value):
        """
        :param str name:
        :param str module:
        :param int offset:
        :param str expected:
        :param str value:
        :return:
        """
        self.slots.append((name, module, offset, expected, value))
