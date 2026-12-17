"""Gráficos do painel por projeto, desenhados em SVG no servidor.

SVG próprio (sem biblioteca JS) porque a intranet pode não ter internet e assim o gráfico
sai igual em qualquer navegador. Dois gráficos:
- ações concluídas por data de conclusão;
- ocupação dos analistas: linha do tempo das ações de cada um, do início da primeira ação
  até a conclusão da última, e o % de dias úteis ocupados nesse período.
Todo texto vindo do banco passa por `escape`; cada gráfico também tem versão em tabela.
"""

import math
from collections import Counter
from datetime import timedelta
from html import escape

from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.utils.safestring import mark_safe

from argus.models import Acao, Feriado, HistoricoStatus
from argus.servicos.prazo import e_dia_util

LARGURA = 900


def _dia(valor):
    return timezone.localtime(valor).date() if hasattr(valor, "hour") else valor


def _fmt(dia):
    return f"{dia:%d/%m/%Y}"


def _ticks_dias(inicio, fim, maximo=8):
    """Datas de rótulo do eixo X, espaçadas por um passo inteiro de dias."""
    total = (fim - inicio).days + 1
    passo = max(1, math.ceil(total / maximo))
    return [inicio + timedelta(days=i) for i in range(0, total, passo)]


def _ticks_y(maximo):
    """Valores inteiros 'redondos' do eixo Y, até `maximo`."""
    passo = 1
    for p in (1, 2, 5, 10, 20, 50, 100, 200, 500):
        passo = p
        if maximo / p <= 5:
            break
    topo = max(passo, math.ceil(maximo / passo) * passo)
    return list(range(0, topo + 1, passo)), topo


# ---------------------------------------------------------------- ações concluídas por dia


def concluidas_por_dia(projeto):
    """{dia: quantidade} das ações do projeto concluídas (invalidadas ficam de fora)."""
    contagem = Counter()
    for dt in (projeto.acoes.filter(status=Acao.Status.CONCLUIDO, data_conclusao__isnull=False)
               .values_list("data_conclusao", flat=True)):
        contagem[_dia(dt)] += 1
    return dict(sorted(contagem.items()))


def svg_concluidas(contagem):
    if not contagem:
        return ""
    inicio, fim = min(contagem), max(contagem)
    if inicio == fim:  # um dia só: dá respiro dos lados para a barra não ocupar tudo
        inicio, fim = inicio - timedelta(days=1), fim + timedelta(days=1)
    dias = (fim - inicio).days + 1
    esq, dir_, topo, base, alt = 40, 14, 18, 30, 190
    larg = LARGURA - esq - dir_
    h_total = topo + alt + base
    slot = larg / dias
    largura_barra = min(24, max(3, slot - 2))
    ticks, teto = _ticks_y(max(contagem.values()))
    y = lambda v: topo + alt - alt * v / teto  # noqa: E731
    p = [f'<svg viewBox="0 0 {LARGURA} {h_total}" role="img" aria-label="Ações concluídas por data de conclusão" '
         'xmlns="http://www.w3.org/2000/svg">']
    for t in ticks:
        p.append(f'<line class="g-grid" x1="{esq}" x2="{LARGURA - dir_}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                 f'<text x="{esq - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{t}</text>')
    p.append(f'<line class="g-eixo" x1="{esq}" x2="{LARGURA - dir_}" y1="{topo + alt}" y2="{topo + alt}"/>')
    for d in _ticks_dias(inicio, fim):
        x = esq + ((d - inicio).days + 0.5) * slot
        p.append(f'<text x="{x:.1f}" y="{topo + alt + 18}" text-anchor="middle">{d:%d/%m}</text>')
    maior = max(contagem.values())
    rotular_todas = dias <= 31
    for d, n in contagem.items():
        x = esq + ((d - inicio).days + 0.5) * slot
        x0, yt, r = x - largura_barra / 2, y(n), 4
        h = topo + alt - yt
        forma = (f"M{x0:.1f},{topo + alt:.1f} V{yt + r:.1f} Q{x0:.1f},{yt:.1f} {x0 + r:.1f},{yt:.1f} "
                 f"H{x0 + largura_barra - r:.1f} Q{x0 + largura_barra:.1f},{yt:.1f} {x0 + largura_barra:.1f},{yt + r:.1f} "
                 f"V{topo + alt:.1f} Z") if h > r * 2 else f"M{x0:.1f},{yt:.1f} h{largura_barra:.1f} V{topo + alt:.1f} h-{largura_barra:.1f} Z"
        rotulo = f"{n} ação(ões) concluída(s) em {_fmt(d)}"
        p.append(f'<g class="g-item" tabindex="0" aria-label="{escape(rotulo)}"><title>{escape(rotulo)}</title>'
                 f'<rect class="g-hit" x="{x - slot / 2:.1f}" y="{topo}" width="{slot:.1f}" height="{alt}"/>'
                 f'<path class="g-barra" d="{forma}"/></g>')
        if rotular_todas or n == maior:
            p.append(f'<text class="g-valor" x="{x:.1f}" y="{yt - 5:.1f}" text-anchor="middle">{n}</text>')
    p.append("</svg>")
    return mark_safe("".join(p))


# ---------------------------------------------------------------- ocupação dos analistas


def _intervalos(projeto):
    """Uma entrada por ação já iniciada: (ação, início, fim, aberta).

    Fim = data de conclusão; ação em andamento/bloqueada vai até hoje; suspensa ou cancelada
    termina na data em que saiu de andamento (histórico de status).
    """
    hoje = timezone.localdate()
    acoes = list(projeto.acoes.exclude(status=Acao.Status.INVALIDADO).filter(data_inicio__isnull=False, analista__isnull=False)
                 .select_related("analista", "modulo", "tipo"))
    saidas = {}
    ids = [a.pk for a in acoes if a.status in (Acao.Status.SUSPENSO, Acao.Status.CANCELADO)]
    if ids:
        ct = ContentType.objects.get_for_model(Acao)
        for h in (HistoricoStatus.objects.filter(tipo_conteudo=ct, objeto_id__in=ids,
                                                 status_novo__in=[Acao.Status.SUSPENSO, Acao.Status.CANCELADO])
                  .order_by("registrado_em")):
            saidas[h.objeto_id] = _dia(h.registrado_em)
    resultado = []
    for a in acoes:
        ini = _dia(a.data_inicio)
        if a.status == Acao.Status.CONCLUIDO and a.data_conclusao:
            fim, aberta = _dia(a.data_conclusao), False
        elif a.status in (Acao.Status.EM_ANDAMENTO, Acao.Status.BLOQUEADO):
            fim, aberta = max(hoje, ini), True
        else:
            fim, aberta = saidas.get(a.pk, ini), False
        resultado.append((a, ini, max(fim, ini), aberta))
    return resultado


def ocupacao_analistas(projeto):
    """Dados do gráfico de ocupação, ou None se nenhuma ação foi iniciada.

    Ocupação % = dias úteis com ao menos uma ação do analista ÷ dias úteis do período do projeto.
    """
    itens = _intervalos(projeto)
    if not itens:
        return None
    inicio, fim = min(i[1] for i in itens), max(i[2] for i in itens)
    feriados = set(Feriado.objects.filter(data__gte=inicio, data__lte=fim).values_list("data", flat=True))
    uteis = [inicio + timedelta(days=n) for n in range((fim - inicio).days + 1)]
    uteis = [d for d in uteis if e_dia_util(d, feriados)]
    por_analista = {}
    for a, ini, f, aberta in itens:
        por_analista.setdefault(a.analista, []).append((a, ini, f, aberta))
    linhas = []
    for analista, lista in sorted(por_analista.items(), key=lambda x: x[0].nome.lower()):
        ocupados = set()
        for _, ini, f, _ in lista:
            ocupados.update(inicio_dia for inicio_dia in (ini + timedelta(days=n) for n in range((f - ini).days + 1))
                            if e_dia_util(inicio_dia, feriados))
        pct = round(100 * len(ocupados) / len(uteis)) if uteis else 0
        linhas.append({"analista": analista.nome, "pct": pct, "itens": sorted(lista, key=lambda i: (i[1], i[0].pk))})
    return {"inicio": inicio, "fim": fim, "dias_uteis": len(uteis), "linhas": linhas}


def svg_ocupacao(oc):
    if not oc:
        return ""
    inicio, fim = oc["inicio"], oc["fim"]
    esq, dir_, topo, base = 190, 16, 14, 30
    larg = LARGURA - esq - dir_
    dias = (fim - inicio).days + 1
    px = larg / dias
    alt_faixa, gap = 12, 4
    # Raias: ações simultâneas do mesmo analista ficam em linhas separadas dentro da faixa dele.
    layout, y = [], topo
    for linha in oc["linhas"]:
        raias, fins = [], []
        for item in linha["itens"]:
            for r, ultimo in enumerate(fins):
                if ultimo < item[1]:
                    fins[r] = item[2]
                    raias.append(r)
                    break
            else:
                fins.append(item[2])
                raias.append(len(fins) - 1)
        altura = len(fins) * (alt_faixa + gap) + 12
        layout.append((linha, raias, y, altura))
        y += altura
    h_total = y + base
    p = [f'<svg viewBox="0 0 {LARGURA} {h_total}" role="img" aria-label="Ocupação dos analistas no período do projeto" '
         'xmlns="http://www.w3.org/2000/svg">']
    for d in _ticks_dias(inicio, fim):
        x = esq + (d - inicio).days * px
        p.append(f'<line class="g-grid" x1="{x:.1f}" x2="{x:.1f}" y1="{topo}" y2="{y}"/>'
                 f'<text x="{x:.1f}" y="{y + 18}" text-anchor="middle">{d:%d/%m}</text>')
    hoje = timezone.localdate()
    for linha, raias, y0, altura in layout:
        nome = linha["analista"] if len(linha["analista"]) <= 20 else linha["analista"][:19] + "…"
        p.append(f'<line class="g-grid" x1="0" x2="{LARGURA - dir_}" y1="{y0 + altura:.1f}" y2="{y0 + altura:.1f}"/>'
                 f'<text x="{esq - 10}" y="{y0 + altura / 2 + 4:.1f}" text-anchor="end">'
                 f'{escape(nome)} <tspan class="g-valor">{linha["pct"]}%</tspan></text>')
        for (a, ini, f, aberta), raia in zip(linha["itens"], raias, strict=True):
            x = esq + (ini - inicio).days * px
            w = max(4, ((f - ini).days + 1) * px - 1)
            yb = y0 + 6 + raia * (alt_faixa + gap)
            situacao = a.get_status_display()
            rotulo = (f"{a.modulo.nome} — {a.tipo} ({linha['analista']}): {situacao}, de {_fmt(ini)} "
                      + (f"até {_fmt(f)} (em curso)" if aberta else f"a {_fmt(f)}"))
            p.append(f'<g class="g-item" tabindex="0" aria-label="{escape(rotulo)}"><title>{escape(rotulo)}</title>'
                     f'<rect class="g-hit" x="{x:.1f}" y="{yb - 2:.1f}" width="{max(w, 14):.1f}" height="{alt_faixa + 4}"/>'
                     f'<rect class="{"g-faixa-aberta" if aberta else "g-faixa"}" x="{x:.1f}" y="{yb:.1f}" width="{w:.1f}" '
                     f'height="{alt_faixa}" rx="3"/></g>')
    if inicio <= hoje <= fim and any(i[3] for linha in oc["linhas"] for i in linha["itens"]):
        x = esq + ((hoje - inicio).days + 0.5) * px
        p.append(f'<line class="g-ref" x1="{x:.1f}" x2="{x:.1f}" y1="{topo}" y2="{y}"/>'
                 f'<text x="{x:.1f}" y="{topo - 3}" text-anchor="middle">hoje</text>')
    p.append("</svg>")
    return mark_safe("".join(p))


def montar(projeto):
    """Tudo que o template precisa dos gráficos de um projeto."""
    contagem = concluidas_por_dia(projeto)
    oc = ocupacao_analistas(projeto)
    linhas = [(linha["analista"], a, ini, fim, aberta)
              for linha in (oc["linhas"] if oc else []) for a, ini, fim, aberta in linha["itens"]]
    return {
        "concluidas": {"svg": svg_concluidas(contagem), "total": sum(contagem.values()), "tabela": list(contagem.items())},
        "ocupacao": {"svg": svg_ocupacao(oc), "dados": oc, "tabela": linhas},
    }
