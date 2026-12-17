"""Telas da ajuda (conteúdo e busca em argus/ajuda.py). Abertas a qualquer usuário logado."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from argus import ajuda


class AjudaIndice(LoginRequiredMixin, TemplateView):
    template_name = "argus/ajuda_indice.html"

    def get_context_data(self, **kwargs):
        consulta = self.request.GET.get("q", "").strip()
        return super().get_context_data(secoes=ajuda.SECOES, consulta=consulta,
                                        resultados=ajuda.buscar(consulta) if consulta else None, **kwargs)


class AjudaSecao(LoginRequiredMixin, TemplateView):
    template_name = "argus/ajuda_secao.html"

    def get_context_data(self, slug, **kwargs):
        if slug not in ajuda.SLUGS:
            raise Http404
        secao = next(s for s in ajuda.SECOES if s["slug"] == slug)
        posicao = ajuda.SECOES.index(secao)
        return super().get_context_data(
            secoes=ajuda.SECOES, secao=secao, conteudo=f"argus/ajuda/{slug}.html", entidades=ajuda.contexto_do_conteudo()["entidades"],
            anterior=ajuda.SECOES[posicao - 1] if posicao else None,
            proxima=ajuda.SECOES[posicao + 1] if posicao + 1 < len(ajuda.SECOES) else None, **kwargs)
