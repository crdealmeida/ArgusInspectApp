"""Relatório PDF de apoio de um projeto (botão "Gerar relatório" na tela do projeto).

Duas etapas separadas para facilitar o teste: `coletar` lê o banco e devolve dados simples;
`gerar_pdf` só desenha. Layout aprovado em esboço (azul/dourado da identidade do Argus).
"""

import io
import re
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.graphics.shapes import Drawing, Polygon, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

from argus.models import Acao, Configuracao, Inspecao, Pacote, RegistroTeste

# ---------------------------------------------------------------- dados


@dataclass
class DadosRelatorio:
    """Tudo que o PDF mostra, já calculado; datas e percentuais ainda como objetos."""

    projeto: object
    gerado_em: object
    meta_nova: object
    meta_total: object
    equipe: list = field(default_factory=list)      # (nome, primeira ação, última conclusão | None, em aberto)
    pacotes: list = field(default_factory=list)     # (sistema, requisição, guia, [módulos], data, hora)
    testes: list = field(default_factory=list)      # dicts: módulo, status, nova, total, analista, satisfatorio, atencao
    inspecoes_pend: list = field(default_factory=list)  # (módulo, status)
    acoes_pend: list = field(default_factory=list)      # (ação, módulo, analista, status, observação)


def _dia(valor):
    """Data de um DateTimeField no fuso local (ou o próprio date)."""
    return timezone.localtime(valor).date() if hasattr(valor, "hour") else valor


def _teste_satisfatorio(config, t):
    """Unitário: cobertura acima das metas. Aceitação/integração (sem cobertura): scripts todos OK e sem pendência."""
    if t.mede_cobertura:
        return _satisfatorio(config, t.cobertura_nova, t.cobertura_total)
    return bool(t.scripts_codificados) and t.scripts_ok == t.scripts_codificados and not t.pendencia


def _satisfatorio(config, nova, total):
    """Satisfatório = os dois percentuais informados e acima das metas ("maior que", não "maior ou igual")."""
    return nova is not None and total is not None and nova > config.meta_cobertura_nova and total > config.meta_cobertura_total


def coletar(projeto, agora=None):
    config = Configuracao.obter()
    dados = DadosRelatorio(projeto=projeto, gerado_em=agora or timezone.localtime(),
                           meta_nova=config.meta_cobertura_nova, meta_total=config.meta_cobertura_total)

    acoes = list(projeto.acoes.exclude(status=Acao.Status.INVALIDADO)
                 .select_related("modulo", "tipo", "analista", "registro_teste", "registro_teste__analista", "registro_teste__acao__tipo"))
    nao_abertas = (Acao.Status.CONCLUIDO, Acao.Status.CANCELADO)

    # Equipe: primeira ação = a mais antiga; conclusão = a mais recente entre as concluídas.
    por_analista = {}
    for a in acoes:
        if a.analista_id:
            por_analista.setdefault(a.analista, []).append(a)
    for analista, lista in por_analista.items():
        inicio = min(_dia(a.data_inicio or a.criado_em) for a in lista)
        concluidas = [_dia(a.data_conclusao) for a in lista if a.status == Acao.Status.CONCLUIDO and a.data_conclusao]
        dados.equipe.append((analista.nome, inicio, max(concluidas) if concluidas else None,
                             any(a.status not in nao_abertas for a in lista)))
    dados.equipe.sort(key=lambda e: e[0].lower())

    # Pacotes do projeto (via inspeções), sem os cancelados, ordenados pelo módulo guia.
    pacotes = (Pacote.objects.filter(inspecoes__projeto=projeto).exclude(status=Pacote.Status.CANCELADO)
               .select_related("sistema", "modulo_guia").prefetch_related("modulos").distinct())
    for p in pacotes:
        guia = p.modulo_guia.nome if p.modulo_guia_id else ""
        modulos = sorted((m.nome for m in p.modulos.all()), key=lambda n: (n != guia, n))
        dados.pacotes.append((p.sistema.sigla, p.numero_requisicao, guia, modulos,
                              p.data_prevista_implantacao, p.horario_previsto_implantacao))
    dados.pacotes.sort(key=lambda p: (p[2] == "", p[2].lower(), p[1]))

    # Testes: teste cancelado é tratado como invalidado (não gera alerta nem pendência).
    for a in acoes:
        t = getattr(a, "registro_teste", None)
        if t is None:
            continue
        analista = t.analista or a.analista
        cancelado = t.status == RegistroTeste.Status.CANCELADO
        ok = _teste_satisfatorio(config, t)
        dados.testes.append({
            "modulo": a.alvo if a.modulo_id else f"{a.tipo.nome}: {a.descricao[:40]}", "mede_cobertura": t.mede_cobertura,
            "status": t.get_status_display(), "nova": t.cobertura_nova,
            "total": t.cobertura_total, "analista": analista.nome if analista else "",
            "cancelado": cancelado, "satisfatorio": ok,
            "atencao": not cancelado and (not ok or t.status != RegistroTeste.Status.CONCLUIDO),
        })
    dados.testes.sort(key=lambda t: (t["analista"] == "", t["analista"].lower(), t["modulo"]))

    # Pendências: inspeções não implantadas e ações não concluídas (invalidadas já foram excluídas).
    for i in (Inspecao.objects.filter(projeto=projeto).exclude(status=Inspecao.Status.IMPLANTADO)
              .select_related("modulo").order_by("modulo__nome")):
        dados.inspecoes_pend.append((i.modulo.nome, i.get_status_display()))
    for a in sorted(acoes, key=lambda x: (x.alvo.lower(), x.id)):
        if a.status != Acao.Status.CONCLUIDO:
            obs = f"Em atraso desde {a.data_fim_prevista:%d/%m/%Y}" if a.em_atraso else ""
            dados.acoes_pend.append((str(a.tipo), a.alvo, a.analista.nome if a.analista else "—",
                                     a.get_status_display(), obs))
    return dados


def nome_arquivo(projeto, quando):
    """`ID - título - AAAA-MM-DD_HHMM.pdf`, sem o que o Windows não aceita em nome de arquivo."""
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", f"{projeto.numero_identificador} - {projeto.titulo}")
    base = re.sub(r"\s+", " ", base).strip(" .")[:120].rstrip(" .")
    return f"{base} - {quando:%Y-%m-%d_%H%M}.pdf"


# ---------------------------------------------------------------- desenho

AZUL, OURO, GELO = colors.HexColor("#0b1933"), colors.HexColor("#e5c158"), colors.HexColor("#f0f6ff")
AZUL_SECAO, AZUL_TABELA = colors.HexColor("#2a4a7f"), colors.HexColor("#183564")  # --argus-borda / --argus-azul-3
VERMELHO, CINZA = colors.HexColor("#c0392b"), colors.HexColor("#5b6475")

_ss = getSampleStyleSheet()
N = ParagraphStyle("n", parent=_ss["Normal"], fontName="Helvetica", fontSize=9, leading=12)
PEQ = ParagraphStyle("peq", parent=N, fontSize=8, leading=10, textColor=CINZA)
TH = ParagraphStyle("th", parent=N, fontName="Helvetica-Bold", fontSize=8, textColor=colors.white)
TD = ParagraphStyle("td", parent=N, fontSize=8.5, leading=11)
TITULO = ParagraphStyle("t", parent=N, fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=AZUL)
ATENCAO = '<font color="#c0392b"><b>Requer atenção</b></font>'
CINZA_TXT = '<font color="#5b6475">{}</font>'


def _p(texto):
    """Texto de usuário vira parágrafo seguro (escapa &, <, >)."""
    return escape(str(texto))


def _simbolo(tam=12):
    """Triângulo de atenção em vetor: não depende de fonte que tenha o símbolo."""
    d = Drawing(tam, tam)
    d.add(Polygon([tam / 2, tam - 0.5, 0.5, 1, tam - 0.5, 1], fillColor=OURO, strokeColor=AZUL, strokeWidth=0.8))
    d.add(String(tam / 2, 2.6, "!", fontName="Helvetica-Bold", fontSize=tam * 0.62, fillColor=AZUL, textAnchor="middle"))
    return d


def _secao(numero, texto):
    estilo = ParagraphStyle("s", parent=N, textColor=colors.white, fontSize=10.5)
    t = Table([[Paragraph(f'<font color="#e5c158"><b>{numero}</b></font>', estilo), Paragraph(f"<b>{texto}</b>", estilo)]],
              colWidths=[9 * mm, None])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AZUL_SECAO), ("LINEBELOW", (0, 0), (-1, -1), 1.5, OURO),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (0, 0), 6)]))
    return t


def _tabela(cabecalho, linhas, larguras, marcar=()):
    """`linhas` já com marcação XML nas células; `marcar` = índices que levam o símbolo de atenção."""
    dados = [[""] + [Paragraph(c, TH) for c in cabecalho]]
    for i, linha in enumerate(linhas):
        dados.append([_simbolo() if i in marcar else ""] + [Paragraph(c, TD) for c in linha])
    t = Table(dados, colWidths=[6 * mm] + larguras, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL_TABELA), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GELO]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d5d9e2")),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (0, -1), 2), ("RIGHTPADDING", (0, 0), (0, -1), 0)]))
    return t


def _canvas_com_rodape(titulo, gerado_em):
    """Canvas em duas passagens: só no fim se sabe o total de páginas para "Página X de Y"."""

    class CanvasNumerado(canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._paginas = []

        def showPage(self):
            self._paginas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas)
            for estado in self._paginas:
                self.__dict__.update(estado)
                self._rodape(total)
                super().showPage()
            super().save()

        def _rodape(self, total):
            w, _ = A4
            self.setStrokeColor(OURO)
            self.setLineWidth(1)
            self.line(18 * mm, 15 * mm, w - 18 * mm, 15 * mm)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(CINZA)
            self.drawString(18 * mm, 10.5 * mm, titulo if len(titulo) < 62 else titulo[:59] + "...")
            self.drawCentredString(w / 2 + 28 * mm, 10.5 * mm, f"Página {self._pageNumber} de {total}")
            self.drawRightString(w - 18 * mm, 10.5 * mm, f"Gerado em {gerado_em:%d/%m/%Y %H:%M}")

    return CanvasNumerado


def _pct(v):
    return "—" if v is None else f"{v:.1f}".replace(".", ",") + "%"


def gerar_pdf(d: DadosRelatorio) -> bytes:
    p = d.projeto
    titulo = f"{p.numero_identificador} - {p.titulo}"
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                          bottomMargin=20 * mm, title=titulo, author="Argus Inspect")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(
        doc.leftMargin, doc.bottomMargin, doc.width, doc.height, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)])])
    W = doc.width - 6 * mm  # largura útil das tabelas (a 1ª coluna é o símbolo)
    e = []
    n_test = sum(1 for t in d.testes if t["atencao"])

    # 1. Projeto
    e += [Paragraph("ARGUS INSPECT · Relatório de apoio do projeto", PEQ), Spacer(1, 3),
          Paragraph(f"{_p(p.numero_identificador)} — {_p(p.titulo)}", TITULO), Spacer(1, 6), _secao("1", "Projeto"),
          Spacer(1, 5), Paragraph("<b>Descrição</b>", N),
          Paragraph(_p(p.descricao).replace("\n", "<br/>") if p.descricao else CINZA_TXT.format("sem descrição"), N)]
    if p.data_implantacao:
        e += [Spacer(1, 4), Paragraph(f"<b>Data de implantação:</b> {p.data_implantacao:%d/%m/%Y}", N)]
    if d.inspecoes_pend or d.acoes_pend or n_test:
        resumo = Table([[_simbolo(14), Paragraph(
            f"{ATENCAO} — {len(d.inspecoes_pend)} inspeção(ões), {len(d.acoes_pend)} ação(ões) e {n_test} teste(s) "
            "pendente(s) (ver seção 5).", N)]], colWidths=[8 * mm, None])
        borda, fundo = VERMELHO, colors.HexColor("#fdf1ef")
    else:
        resumo = Table([["", Paragraph('<font color="#1e7b45"><b>Sem pendências.</b></font>', N)]], colWidths=[8 * mm, None])
        borda, fundo = colors.HexColor("#1e7b45"), colors.HexColor("#eef8f1")
    resumo.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, borda), ("BACKGROUND", (0, 0), (-1, -1), fundo),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 6),
                                ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    e += [Spacer(1, 8), resumo, Spacer(1, 12)]

    # 2. Equipe
    linhas = [(_p(n), f"{ini:%d/%m/%Y}", f"{fim:%d/%m/%Y}" if fim else CINZA_TXT.format("em aberto" if aberto else "—"))
              for n, ini, fim, aberto in d.equipe]
    e += [_secao("2", "Equipe"), Spacer(1, 5)]
    e += [_tabela(["Nome", "Primeira ação", "Conclusão da última ação"], linhas, [W * .5, W * .22, W * .28])] if linhas \
        else [Paragraph(CINZA_TXT.format("Nenhuma ação com analista."), N)]
    e += [Paragraph("Primeira ação = a mais antiga; conclusão = a mais recente. “Em aberto” = o analista ainda tem ação não concluída.", PEQ),
          Spacer(1, 12)]

    # 3. Pacotes
    linhas = [(_p(sis), _p(req), _p(guia) or "—", str(len(mods)),
               (f"{data:%d/%m/%Y}" + (f" {hora:%H:%M}" if hora else "")) if data else CINZA_TXT.format("não definida"))
              for sis, req, guia, mods, data, hora in d.pacotes]
    e += [_secao("3", "Pacotes"), Spacer(1, 5)]
    if linhas:
        e += [_tabela(["Sistema", "Requisição", "Módulo guia", "Qtd. módulos", "Prev. implantação"], linhas,
                      [W * .1, W * .27, W * .2, W * .15, W * .28]), Spacer(1, 6),
              Paragraph("<b>Módulos por requisição</b>", N), Spacer(1, 2)]
        e += [Paragraph(f"<b>{_p(req)}</b>" + (f" ({_p(guia)})" if guia else "") + f": {_p('; '.join(mods))}", N)
              for _, req, guia, mods, _, _ in d.pacotes]
    else:
        e.append(Paragraph(CINZA_TXT.format("Nenhum pacote associado às inspeções deste projeto."), N))
    e.append(Spacer(1, 12))

    # 4. Testes
    linhas, marcar = [], set()
    for i, t in enumerate(d.testes):
        if t["cancelado"]:
            res = "—"
        elif t["mede_cobertura"] and (t["nova"] is None or t["total"] is None):
            res = '<font color="#c0392b"><b>Sem cobertura</b></font>'
        else:
            res = ('<font color="#1e7b45"><b>Satisfatório</b></font>' if t["satisfatorio"]
                   else '<font color="#c0392b"><b>Não satisfatório</b></font>')
        linhas.append((_p(t["modulo"]), _p(t["status"]), _pct(t["nova"]), _pct(t["total"]), res, _p(t["analista"]) or "—"))
        if t["atencao"]:
            marcar.add(i)
    e += [_secao("4", "Testes"), Spacer(1, 5)]
    e += [_tabela(["Módulo", "Status do teste", "% Novo", "% Total", "Resultado", "Analista"], linhas,
                  [W * .15, W * .18, W * .1, W * .1, W * .22, W * .25], marcar)] if linhas \
        else [Paragraph(CINZA_TXT.format("Nenhum teste neste projeto."), N)]
    f = lambda v: format(v.normalize(), "f").replace(".", ",")  # noqa: E731  (84.00 -> "84")
    e += [Paragraph(f"Critério (tabela de parâmetros): satisfatório quando % novo maior que {f(d.meta_nova)}% e % total maior que "
                    f"{f(d.meta_total)}%. Ordenado por analista e módulo.", PEQ), Spacer(1, 12)]

    # 5. Pendências (ordem: inspeção, ação, teste)
    e += [_secao("5", "Pendências"), Spacer(1, 3), Paragraph("Não inclui itens invalidados nem testes cancelados. Ordem: inspeção, ação, teste.", PEQ),
          Spacer(1, 5)]
    bloco = [Paragraph("<b>5.1 Inspeções não implantadas</b>", N), Spacer(1, 2)]
    bloco += [_tabela(["Módulo", "Status da inspeção", "Alerta"], [(_p(m), _p(s), ATENCAO) for m, s in d.inspecoes_pend],
                      [W * .2, W * .5, W * .3], range(len(d.inspecoes_pend)))] if d.inspecoes_pend \
        else [Paragraph(CINZA_TXT.format("Nenhuma pendência."), N)]
    e += [KeepTogether(bloco), Spacer(1, 8)]
    bloco = [Paragraph("<b>5.2 Ações não concluídas</b>", N), Spacer(1, 2)]
    bloco += [_tabela(["Ação", "Módulo", "Analista", "Status", "Observação / alerta"],
                      [(_p(t), _p(m), _p(a), _p(s), (_p(o) + "<br/>" if o else "") + ATENCAO) for t, m, a, s, o in d.acoes_pend],
                      [W * .14, W * .14, W * .2, W * .16, W * .36], range(len(d.acoes_pend)))] if d.acoes_pend \
        else [Paragraph(CINZA_TXT.format("Nenhuma pendência."), N)]
    e += [KeepTogether(bloco), Spacer(1, 8)]
    e += [KeepTogether([Paragraph("<b>5.3 Testes</b>", N), Spacer(1, 2), Paragraph(
        "Os testes com cobertura insatisfatória ou não finalizados já estão listados na seção 4, marcados com o símbolo de atenção.", N)])]

    doc.build(e, canvasmaker=_canvas_com_rodape(titulo, d.gerado_em))
    return buf.getvalue()
