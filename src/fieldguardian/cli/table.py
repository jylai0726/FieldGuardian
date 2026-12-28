"""命令行的表格输出：中英文混排时按显示宽度对齐，字节数写成便于阅读的大小。"""

import unicodedata


def display_width(text: str) -> int:
    """字符串在终端里占几格：汉字等全角字符占 2 格，其他字符占 1 格。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def format_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """把表头和各行排成左对齐的文本，列之间空两格，行尾不留空格。"""
    for row in rows:
        if len(row) != len(header):
            raise ValueError(f"每行应有 {len(header)} 列，这一行有 {len(row)} 列：{row}")
    table = [header, *rows]
    widths = [max(display_width(row[c]) for row in table) for c in range(len(header))]
    return [
        "  ".join(
            cell + " " * (width - display_width(cell))
            for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in table
    ]


def human_size(n: int) -> str:
    """字节数换成便于阅读的写法，按 1024 进位：1536 -> "1.5 KB"，不到 1 KB 的写整数。"""
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{n} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"
