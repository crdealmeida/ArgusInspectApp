"""Sistema de ajuda do Argus: seções, busca e o link contextual ("Ajuda" abre a seção da tela atual).

O conteúdo fica em templates/argus/ajuda/<slug>.html; para incluir uma seção, crie o arquivo e
acrescente uma linha em SECOES.
"""

import re
import unicodedata
from functools import lru_cache

from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import strip_tags

SECOES = [
    {"slug": "primeiros-passos", "titulo": "Primeiros passos", "icone": "bi-rocket-takeoff",
     "resumo": "O que é o Argus, o caminho de um módulo até a produção e a ordem para começar."},
    {"slug": "painel", "titulo": "Painel e gráficos", "icone": "bi-speedometer2",
     "resumo": "Filtro por projeto, cartões de status e os gráficos de conclusões e de ocupação dos analistas."},
    {"slug": "projetos", "titulo": "Projetos", "icone": "bi-folder2",
     "resumo": "Cadastro, status e o relatório PDF de apoio."},
    {"slug": "modulos", "titulo": "Módulos", "icone": "bi-box-seam",
     "resumo": "Regras de nome por linguagem e a relação com os sistemas."},
    {"slug": "acoes", "titulo": "Ações", "icone": "bi-list-task",
     "resumo": "Status, horas gastas, prazo (timebox) e as regras de cada mudança."},
    {"slug": "testes", "titulo": "Testes e cobertura", "icone": "bi-clipboard-check",
     "resumo": "Registro de teste, percentuais de cobertura e a bolinha verde/vermelha."},
    {"slug": "pacotes", "titulo": "Pacotes", "icone": "bi-box2",
     "resumo": "Requisição, módulo guia e data prevista de implantação."},
    {"slug": "inspecoes", "titulo": "Inspeções", "icone": "bi-search",
     "resumo": "A visão que junta ação, teste, módulo, pacote e analista, e seus status."},
    {"slug": "importacao", "titulo": "Importação de dados", "icone": "bi-upload",
     "resumo": "Carga de módulos, pacotes, testes e ações por planilha Excel ou CSV."},
    {"slug": "relatorio", "titulo": "Relatório PDF do projeto", "icone": "bi-file-earmark-pdf",
     "resumo": "O que há em cada seção e quando aparece “Requer atenção”."},
    {"slug": "acesso", "titulo": "Níveis de acesso", "icone": "bi-shield-lock",
     "resumo": "O que cada nível de analista pode fazer."},
    {"slug": "administracao", "titulo": "Parâmetros e administração", "icone": "bi-gear",
     "resumo": "Metas de cobertura, sistemas e siglas, feriados, tipos de ação e usuários."},
    {"slug": "duvidas", "titulo": "Dúvidas e mensagens comuns", "icone": "bi-life-preserver",
     "resumo": "O que significam as mensagens de erro mais frequentes e como resolver."},
]
SLUGS = {s["slug"] for s in SECOES}

# Prefixo do nome da rota -> seção aberta pelo link "Ajuda" do menu.
ROTAS = (("painel", "painel"), ("importar", "importacao"), ("inspec", "inspecoes"), ("acao", "acoes"), ("acoes", "acoes"), ("teste", "testes"),
         ("pacote", "pacotes"), ("modulo", "modulos"), ("projeto", "projetos"), ("analista", "acesso"),
         ("parametro", "administracao"), ("ajuda", "primeiros-passos"))


def secao_da_rota(nome_rota):
    return next((slug for prefixo, slug in ROTAS if (nome_rota or "").startswith(prefixo)), "primeiros-passos")


def contexto_ajuda(request):
    """Disponibiliza `ajuda_url` (seção da tela atual) para o menu."""
    rota = getattr(getattr(request, "resolver_match", None), "url_name", "") or ""
    return {"ajuda_url": reverse("argus:ajuda_secao", args=[secao_da_rota(rota)])}


def contexto_do_conteudo():
    """Dados que as seções usam (ex.: colunas das planilhas), para a ajuda nunca ficar desatualizada."""
    from argus.servicos import importacao

    return {"entidades": list(importacao.ENTIDADES.values())}


def renderizar(slug):
    return render_to_string(f"argus/ajuda/{slug}.html", contexto_do_conteudo())


def _dobrar(texto):
    """Minúsculas sem acento, mantendo o tamanho (para localizar o trecho no texto original)."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower() for c in texto)


@lru_cache(maxsize=1)
def _textos():
    return {s["slug"]: re.sub(r"\s+", " ", strip_tags(renderizar(s["slug"]))).strip() for s in SECOES}


def buscar(consulta):
    """Seções cujo título ou texto contém todas as palavras; devolve [(seção, trecho)]."""
    palavras = [p for p in _dobrar(consulta).split() if len(p) > 1]
    if not palavras:
        return []
    achados = []
    for secao in SECOES:
        texto = _textos()[secao["slug"]]
        dobrado = _dobrar(texto)
        if all(p in dobrado or p in _dobrar(secao["titulo"]) for p in palavras):
            pos = max(0, min((dobrado.find(p) for p in palavras if p in dobrado), default=0) - 60)
            achados.append((secao, ("… " if pos else "") + texto[pos:pos + 220] + " …"))
    return achados
