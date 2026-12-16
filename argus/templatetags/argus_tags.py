"""Filtros de template do Argus."""

from django import template

register = template.Library()


@register.filter
def rotulo(objeto, codigo):
    """Converte o código de status gravado no histórico no rótulo legível da entidade."""
    return objeto.rotulo_status(codigo) if codigo else "—"


@register.filter
def pode(perfil, regra):
    """Uso: {% if perfil|pode:"acao:incluir" %} — operação padrão é "ver"."""
    recurso, _, operacao = regra.partition(":")
    return perfil.pode(recurso, operacao or "ver")
