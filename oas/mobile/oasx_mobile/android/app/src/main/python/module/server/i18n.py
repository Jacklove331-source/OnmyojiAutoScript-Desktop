"""最小 i18n 实现：桌面版从 webui 的翻译文件读，手机端只要不炸即可。"""


class I18n:
    def __init__(self, *args, **kwargs) -> None:
        self._data = {}

    @staticmethod
    def load(path=None):  # noqa: ARG004 - 兼容桌面签名
        return I18n()

    def __getitem__(self, key):
        return self._data.get(key, key)

    def get(self, key, default=None):
        return self._data.get(key, default if default is not None else key)
