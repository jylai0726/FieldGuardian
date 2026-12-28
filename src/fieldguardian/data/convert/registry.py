"""转换用到的注册表：读取器表 READERS、写出器表 WRITERS。"""

from fieldguardian.common.registry import Registry, import_all

READERS = Registry("读取器")
WRITERS = Registry("写出器")

import_all("fieldguardian.data.convert.readers")
import_all("fieldguardian.data.convert.writers")
