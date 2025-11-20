from django import template

register = template.Library()

@register.filter
def multiply(value, arg):
    """
    将 value 和 arg 相乘，返回浮点数
    """
    try:
        return float(value) * float(arg)
    except Exception:
        return value

