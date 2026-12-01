import os
import py_compile
import shutil

from ...patch import PythonPatch

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'sources')


def _whole_module_sources():
    """
    List the bundled whole-module replacements.

    :return: (relative module path, absolute source path) pairs, sorted by path
    :rtype: list[tuple[str, str]]
    """
    root = os.path.join(SOURCES, 'python')
    found = []
    for base, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.endswith('.py'):
                continue
            path = os.path.join(base, name)
            found.append((os.path.relpath(path, root).replace(os.sep, '/'), path))
    return sorted(found)


class KitPythonPatch(PythonPatch):
    """
    Install the whole-module Python replacements.

    The feature patches in this package edit one function of one module. The live-room work
    rewrites most of the modules it touches (ChatGateway, StateBroadcaster, meet, MQManager,
    ...), so it is kept as decompiled sources under ``t5de/sources/python``; here they are
    copied over the extracted library and compiled in place, which is what
    ``PythonPatch.cleanup`` would have done for a module that had been patched line by line.

    It also drops ``cache_policy.py`` next to the client (``IMVUClient/_t5de_kit``), because
    ChatGateway loads the pruning rules from there at runtime so they can be edited without
    rebuilding library.zip.
    """

    def cleanup(self, context):
        sources = _whole_module_sources()
        if not sources:
            raise RuntimeError('no whole-module sources found under {}'.format(SOURCES))

        for relative, source in sources:
            target = os.path.join(context.cwd, 'library', *relative.split('/'))
            print('REPLACING: library/{}'.format(relative))
            if context.dry_run:
                continue
            if not os.path.isdir(os.path.dirname(target)):
                os.makedirs(os.path.dirname(target))
            shutil.copyfile(source, target)

            print('COMPILING: library/{}'.format(relative))
            py_compile.compile(target, cfile=os.path.splitext(target)[0] + '.pyo', doraise=True)
            os.remove(target)

        runtime_source = os.path.join(SOURCES, 'runtime', 'cache_policy.py')
        runtime_target = os.path.join(context.cwd, 'IMVUClient', '_t5de_kit', 'cache_policy.py')
        print('INSTALLING: IMVUClient/_t5de_kit/cache_policy.py')
        if not context.dry_run:
            if not os.path.isdir(os.path.dirname(runtime_target)):
                os.makedirs(os.path.dirname(runtime_target))
            shutil.copyfile(runtime_source, runtime_target)

        super(KitPythonPatch, self).cleanup(context)
