import os
import shutil

from ...patch import InterfacePatch

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'sources', 'interface')


def _whole_file_sources():
    """
    List the bundled whole-file interface replacements.

    :return: (relative path inside the jar, absolute source path) pairs, sorted by path
    :rtype: list[tuple[str, str]]
    """
    found = []
    for base, _dirs, files in os.walk(SOURCES):
        for name in sorted(files):
            path = os.path.join(base, name)
            found.append((os.path.relpath(path, SOURCES).replace(os.sep, '/'), path))
    return sorted(found)


class KitInterfacePatch(InterfacePatch):
    """
    Install the whole-file interface replacements.

    Same idea as :class:`KitPythonPatch`: the chat-rooms, room-card and notification-center
    changes touch so much of each file that they are kept as complete files under
    ``t5de/sources/interface`` instead of as line replacements.

    These files already contain the room-card extras that ``RoomCardPatch`` used to add
    (visitor and boot counts, the owner row), which is why that patch is gone.
    """

    def cleanup(self, context):
        sources = _whole_file_sources()
        if not sources:
            raise RuntimeError('no whole-file sources found under {}'.format(SOURCES))

        for relative, source in sources:
            target = os.path.join(context.cwd, 'imvuContent', *relative.split('/'))
            print('REPLACING: imvuContent/{}'.format(relative))
            if context.dry_run:
                continue
            if not os.path.isdir(os.path.dirname(target)):
                os.makedirs(os.path.dirname(target))
            shutil.copyfile(source, target)

        super(KitInterfacePatch, self).cleanup(context)
