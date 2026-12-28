"""数据模块里用户能处理的错误：标注写得不对、图片打不开。"""

from fieldguardian.common.errors import FgError


class AnnotationError(FgError):
    """标注文件有问题：格式不对、声明的图片尺寸与图片对不上、类别不在类别表里等。"""


class ImageReadError(FgError):
    """图片打不开：文件损坏，或者根本不是图片。"""
