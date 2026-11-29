# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import re
from copy import deepcopy

from cached_property import cached_property

from deploy.utils import DEPLOY_TEMPLATE, poor_yaml_read, poor_yaml_write
from module.base.timer import timer
from module.config.migrations.v2 import ConfigV2Store
from module.config.utils import *

class ConfigUpdater:

    @cached_property
    def args(self):
        return read_file(filepath_args(filename='args'))

    @timer
    def update_template(self, template_name: str = "template") -> None:
        """
        更新模板 。从args.json更新
        :param template_name:
        :return:
        """
        pass

    @timer
    def update_config(self, config_name: str) -> None:
        """
        更新配置文件.从template更新
        :param config_name:
        :return:
        """
        pass

    def read_file(self, config_name, is_template=False):
        """
        Read and update config file.

        Args:
            config_name (str): ./config/{file}.json
            is_template (bool):

        Returns:
            dict:
        """
        return ConfigV2Store(filepath_config(config_name)).read()

    @staticmethod
    def write_file(config_name, data, mod_name='alas'):
        """
        Write config file.

        Args:
            config_name (str): ./config/{file}.json
            data (dict):
            mod_name (str):
        """
        ConfigV2Store(filepath_config(config_name, mod_name)).replace(data)

