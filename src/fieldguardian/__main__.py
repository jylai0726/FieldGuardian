"""支持 ``python -m fieldguardian``，与直接执行 ``fg`` 等价。"""

from fieldguardian.cli.app import cli

if __name__ == "__main__":
    cli()
