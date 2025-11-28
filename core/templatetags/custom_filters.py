from django import template

register = template.Library()

@register.filter(name='replace')
def replace(value, args):
    old, new = args.split(',')  # Split arguments (e.g., "_, " → replace _ with space)
    return value.replace(old, new)

@register.filter(name='mul')
def mul(value, arg):
    return value * arg