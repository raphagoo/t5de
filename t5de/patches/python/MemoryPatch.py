from ...patch import PythonPatch


class MemoryPatch(PythonPatch):
    """
    Reduces peak address-space usage of the 32-bit client:

    * Smaller memory-mapped pixmap / asset caches (mapped files count against the 4 GB address space)
    * Mesh jobs run on a single thread
    * Only one avatar / room / furniture model definition is built at a time (a joining heavy
      avatar queues behind the one currently loading instead of loading in parallel)
    """

    PIXMAP_CACHE_SIZE = 201326592  # 192 MB (was 500 MB)
    ASSET_CACHE_SIZE = 100663296  # 96 MB (was 250 MB)

    def __init__(self):
        super(MemoryPatch, self).__init__()

        self.register('LOWER_PIXMAP_CACHE', 'main/clientapp.py', r'pixmapCache\.setMaxSize\(524288000\)')
        self.register('LOWER_ASSET_CACHE', 'main/clientapp.py', r'assetCache\.setMaxSize\(262144000\)')
        self.register('MESH_SINGLE_THREAD', 'imvu/scene/modeldefinitionbuilder.py', r'ForkJoin\(threadCount=2\)')
        self.register('SERIAL_BUILD', 'imvu/scene/modeldefinitionbuilder.py', r'def build\(self, mdFactory')

    def patch(self, context):
        if context.pattern == 'LOWER_PIXMAP_CACHE':
            context.write(context.line.replace('524288000', str(self.PIXMAP_CACHE_SIZE)))
        elif context.pattern == 'LOWER_ASSET_CACHE':
            context.write(context.line.replace('262144000', str(self.ASSET_CACHE_SIZE)))
        elif context.pattern == 'MESH_SINGLE_THREAD':
            context.write(context.line.replace('threadCount=2', 'threadCount=1'))
        elif context.pattern == 'SERIAL_BUILD':
            # The '@task' decorator was already written, so it now decorates the new wrapper.
            # The original method is kept as _buildImpl with its own decorator.
            context.write(context.line)
            context.write('from imvu.task import Sleep\n', indent=2)
            context.write('waited = 0.0\n', indent=2)
            context.write('while getattr(ModelDefinitionBuilder, \'_buildBusy\', False) and waited < 20.0:\n', indent=2)
            context.write('yield Sleep(0.05)\n', indent=3)
            context.write('waited += 0.05\n', indent=3)
            context.write('ModelDefinitionBuilder._buildBusy = True\n', indent=2)
            context.write('try:\n', indent=2)
            context.write('configResult = yield self._buildImpl(mdFactory, bodyPattern, caches, clothing, skinProducts, additionalAssetSearchProducts, ignoreSkeletonError, dropParticles)\n', indent=3)
            context.write('finally:\n', indent=2)
            context.write('ModelDefinitionBuilder._buildBusy = False\n', indent=3)
            context.write('yield Return(configResult)\n', indent=2)
            context.write('\n')
            context.write('@task\n', indent=1)
            context.write(context.line.replace('def build(', 'def _buildImpl('))
