from ...patch import PythonPatch


class ProductLoaderPatch(PythonPatch):
    """
    Bypasses product authorization for direct use.

    IMVU only grants `usableDirect` for products the user is authorized to use,
    so unowned products are rejected before they are ever loaded. Granting it
    unconditionally is what makes `*use <id>` work, and it is also what lets
    modified clients load items worn this way by other modified clients.
    """

    def __init__(self):
        super(ProductLoaderPatch, self).__init__()

        self.register('BYPASS_PRODUCT_AUTH', 'library/imvu/product/productloader.py',
                      r"if trialAuth and not auth\['usableDirect'\]")

    def patch(self, context):
        context.write('auth = auth.copy()', indent=2)
        context.write("auth['usableDirect'] = 1", indent=2)
        context.seek(8)
