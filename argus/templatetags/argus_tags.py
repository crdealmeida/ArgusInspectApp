"""Filtros de template do Argus."""

from django import template

register = template.Library()


@register.filter
def rotulo(objeto, codigo):
    """Converte o código de status gravado no histórico no rótulo legível da entidade."""
    return objeto.rotulo_status(codigo) if codigo else "—"
