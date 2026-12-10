# -*- coding: utf-8 -*-
"""命令行入口：分派到 workflow_cli。"""
import sys


def main(argv=None):
    from .workflow_cli import main as workflow_main
    return workflow_main(argv)


if __name__ == "__main__":
    sys.exit(main())
