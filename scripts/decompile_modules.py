import os
import sys
import zipfile

from t5de import Client
from uncompyle6 import decompile_file

# Modules involved in avatar / texture loading and caching
MODULES = [
    'imvu/product/productloader',
    'imvu/scene/PixmapCache',
    'imvu/scene/scenemodel',
    'imvu/scene/roommodel',
    'imvu/scene/avatarpresenter',
    'imvu/scene/avatarmodel',
    'imvu/scene/actorpresenter',
    'imvu/scene/FurniturePresenter',
    'imvu/scene/modeldefinitionbuilder',
    'imvu/scene/scenepresenter',
    'imvu/scene/ProductSet',
    'imvu/http/DownloadManager',
    'imvu/cfl/AssetCache',
    'imvu/cache/limitedsizecache',
    'imvu/client/scenewindow',
    'imvu/avatarwindow/windows',
    'imvu/platform/windows',
    'main/clientapp',
    'imvu/scene/util',
    'imvu/image',
]

if __name__ == '__main__':
    cwd = os.getcwd()
    version = os.getenv('IMVU_VERSION')

    with Client(version) as client:
        client.download()
        client.install()
        client.copy()

    zip_path = os.path.join(cwd, 'IMVUClient', 'library.zip')
    out_dir = os.path.join(cwd, 'decompiled')
    pyo_dir = os.path.join(cwd, 'pyo')

    with zipfile.ZipFile(zip_path) as zf:
        for name in MODULES:
            member = name + '.pyo'
            try:
                zf.extract(member, pyo_dir)
            except KeyError:
                print('MISSING: {}'.format(member))
                continue

            target = os.path.join(out_dir, name + '.py')
            if not os.path.isdir(os.path.dirname(target)):
                os.makedirs(os.path.dirname(target))

            print('DECOMPILING: {}'.format(member))
            try:
                with open(target, 'w') as output:
                    decompile_file(os.path.join(pyo_dir, member), output, showasm=False)
            except Exception as e:
                print('FAILED: {} ({})'.format(member, e))

    sys.exit(0)
