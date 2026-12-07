# -*- coding: utf-8 -*-
from ...patch import PythonPatch


class AccessPassPatch(PythonPatch):
    """
    Keep owned Access Pass products visible and usable outside AP-only rooms.

    The interface asks the session window whether the current room allows Access Pass
    items (`roomAllowsAccessPass` / `roomAllowsAccessPassPlus`) and reacts to "no" by hiding
    everything AP:

    * `tool/inventory/style.css`: `.noap .product.ap { display: none }`
    * `tool/inventory/InventoryTool.js`: hides the maturity filter and the `restricted`
      category, and forces the filter back to "both"
    * `tool/outfits/OutfitsTool.js`: same idea for saved outfits

    The answer comes from `SessionWindow.allowsAccessPass`, which returns False in any GA
    room (`allowApProducts` off) even for an account that owns an Access Pass. Nothing else
    consults it: `main/inventory.py` filters AP products on `hasAccessPass()` alone, and
    dressing an avatar never looks at the room, so the room check only made items the
    account owns unreachable.

    Both methods are `@task` generators, so the patch yields a result before the original
    body runs; the body stays in place, unreachable, keeping this a one-line insertion.
    """

    def __init__(self):
        super(AccessPassPatch, self).__init__()
        self.register('ALLOW_AP_IN_GA_ROOMS', 'library/imvu/client/sessionwindow.py',
                      r'def allowsAccessPass\(')
        self.register('ALLOW_AP_PLUS_IN_GA_ROOMS', 'library/imvu/client/sessionwindow.py',
                      r'def allowsAccessPassPlus\(')

    def patch(self, context):
        context.write(context.line)
        if context.pattern in ('ALLOW_AP_IN_GA_ROOMS', 'ALLOW_AP_PLUS_IN_GA_ROOMS'):
            context.write('yield Return(True)', indent=2)
