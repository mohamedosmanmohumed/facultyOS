from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    return dictionary.get(key)

@register.filter
def divide(value, arg):
    try:
        return float(value) / float(arg)
    except (ValueError, ZeroDivisionError, TypeError):
        return 0

@register.filter
def filter_status(queryset, status):
    """Filters a queryset or list by a status attribute."""
    if not queryset:
        return []
    return [r for r in queryset if getattr(r, 'status', '') == status]
