"""Importação de dados em lote (Excel ou CSV) para módulos, pacotes, testes e ações.

Fluxo: `gerar_modelo_*` entrega a planilha para preencher; `ler_arquivo` lê o arquivo enviado;
`analisar` valida linha a linha sem gravar (novo, já existe ou erro); `gravar` grava as linhas
novas, cada uma na sua própria transação, para que um erro não derrube o restante da carga.

Registro que já existe é ignorado (nunca atualizado): a chave é o nome do módulo e o número da
requisição do pacote. Para testes e ações a chave está descrita em cada `Entidade`.
"""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from argus.models import (
    Acao, Analista, Linguagem, Modulo, Pacote, Plataforma, RegistroTeste, Sistema, TipoAcao,
    validar_multiplo_meia_hora,
)
from argus.servicos import status as servico

LIMITE_BYTES = 5 * 1024 * 1024
LIMITE_LINHAS = 5000
LINHAS_FORMATADAS = 1000  # linhas do modelo que já saem com formato (data, hora, texto)
SEPARADORES = re.compile(r"[;,\n]+")


class ErroImportacao(Exception):
    """Problema que impede a leitura do arquivo inteiro (formato, colunas, tamanho)."""


def norm(texto):
    """Chave de comparação: sem acentos, sem '*', minúsculas, espaços únicos."""
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", texto.lower().replace("*", "")).strip()


# ---------------------------------------------------------------- definição das planilhas


@dataclass(frozen=True)
class Coluna:
    chave: str
    titulo: str
    obrigatoria: bool = False
    ajuda: str = ""
    exemplo: str = ""
    formato: str = "texto"          # texto | data | hora | numero | percentual (formato da célula no Excel)
    lista: tuple = ()               # valores aceitos, viram lista suspensa na planilha
    aliases: tuple = ()

    @property
    def cabecalho(self):
        return self.titulo + ("*" if self.obrigatoria else "")


@dataclass(frozen=True)
class Entidade:
    slug: str
    rotulo: str                     # plural, para menus e títulos
    singular: str
    recurso: str                    # recurso de acesso exigido (sempre 'importacao': só nível 1, argus/acesso.py)
    icone: str
    colunas: tuple
    chave_existencia: str           # texto da regra "já existe", mostrado na tela e na ajuda
    vincula_analista: bool = False  # abre o painel de vínculo de analista antes de gravar

    @property
    def obrigatorias(self):
        """Títulos das colunas obrigatórias, já separados por vírgula (para telas e ajuda)."""
        return ", ".join(c.titulo for c in self.colunas if c.obrigatoria)


@dataclass
class Analise:
    situacao: str                   # novo | existe | erro
    mensagens: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    dados: dict = field(default_factory=dict)


def _tipos_para_lista(incluir_testar):
    qs = TipoAcao.objects.filter(ativo=True).order_by("ordem", "nome")
    if not incluir_testar:
        qs = qs.exclude(codigo=TipoAcao.CODIGO_TESTAR)
    return tuple(t.nome for t in qs)


def _entidades():
    sim_nao = ("Sim", "Não")
    modulos = Entidade(
        "modulos", "Módulos", "módulo", "importacao", "bi-box-seam",
        (
            Coluna("nome", "Nome", True, "Sem espaços. Linguagens de padrão mainframe (ex.: COBOL, NATURAL, JCL): 3 a 8 letras "
                   "maiúsculas ou números, os 3 primeiros são a sigla de um sistema cadastrado. As demais (ex.: JAVA, HTML): até 60 caracteres.",
                   "ALRPS001", "texto"),
            Coluna("linguagem", "Linguagem", True, "Uma linguagem cadastrada e ativa (Administração › Linguagens). A lista do modelo "
                   "vem do cadastro.", "COBOL"),
            Coluna("titulo", "Título", True, "Até 60 caracteres.", "Cálculo de encargos"),
            Coluna("sistema", "Sistema", False, "Sigla do sistema (3 letras). Obrigatória para linguagens fora do padrão mainframe; "
                   "nas de padrão mainframe é deduzida do nome.", "ALR", aliases=("sigla", "sigla do sistema")),
            Coluna("plataforma", "Plataforma", False, "Uma plataforma cadastrada e ativa (Administração › Plataformas). Vazio = a "
                   "plataforma sugerida da linguagem.", "Alta"),
            Coluna("descricao", "Descrição", False, "Até 255 caracteres.", "Rotina de multa e juros"),
        ),
        "nome do módulo (sem diferenciar maiúsculas de minúsculas)",
    )
    pacotes = Entidade(
        "pacotes", "Pacotes", "pacote", "importacao", "bi-box2",
        (
            Coluna("requisicao", "Requisição", True, "Número da requisição (até 30 caracteres, único).", "8PJP95GJ909025",
                   aliases=("numero da requisicao", "numero requisicao")),
            Coluna("sistema", "Sistema", True, "Sigla do sistema do pacote.", "ALR"),
            Coluna("modulo_guia", "Módulo guia", True, "Precisa estar na lista de módulos.", "ALRPS001", aliases=("guia",)),
            Coluna("modulos", "Módulos", True, "Nomes separados por ponto e vírgula. Cada módulo precisa existir e já ter "
                   "ao menos uma ação registrada.", "ALRPS001; ALRPS002; ALRUT003", aliases=("lista de modulos",)),
            Coluna("data_prevista", "Data prevista de implantação", False, "dd/mm/aaaa. Se informada, o horário é obrigatório.",
                   "18/01/2027", "data", aliases=("data prevista", "data implantacao")),
            Coluna("horario", "Horário previsto", False, "hh:mm.", "22:00", "hora", aliases=("hora", "horario previsto de implantacao")),
            Coluna("observacao", "Observação", False, "Texto livre.", ""),
        ),
        "número da requisição",
    )
    testes = Entidade(
        "testes", "Testes", "teste", "importacao", "bi-clipboard-check",
        (
            Coluna("modulo", "Módulo", True, "Nome de um módulo já cadastrado.", "ALRPS001"),
            Coluna("horas", "Horas planejadas", True, "Múltiplos de 0,5 (ex.: 8 ou 4,5). Vão para a ação TESTAR criada junto.",
                   "8", "numero", aliases=("horas previstas",)),
            Coluna("analista", "Analista", False, "Nome, apelido ou ID funcional. Se não vier, ou não for encontrado, "
                   "você escolhe no painel de vínculo.", "Maria Souza"),
            Coluna("status", "Status", False, "Incluído (padrão), Iniciado, Em andamento, Suspenso, Cancelado ou Concluído. "
                   "A partir de Iniciado são obrigatórios analista e data de início; Concluído exige a data de finalização.",
                   "Incluído", lista=tuple(r for _, r in RegistroTeste.Status.choices)),
            Coluna("data_inicio", "Data de início", False, "dd/mm/aaaa.", "", "data"),
            Coluna("data_fim_prevista", "Data prevista de fim", False, "dd/mm/aaaa.", "", "data"),
            Coluna("data_finalizacao", "Data de finalização", False, "dd/mm/aaaa.", "", "data"),
            Coluna("scripts_codificados", "Scripts codificados", False, "Número inteiro.", "20", "numero", aliases=("total testes",)),
            Coluna("scripts_ok", "Scripts OK", False, "Número inteiro; não pode passar dos codificados.", "18", "numero",
                   aliases=("testes ok",)),
            Coluna("cobertura_nova", "% Cobertura código novo", False, "0 a 100.", "91,5", "percentual", aliases=("cob novo", "% cob novo")),
            Coluna("cobertura_preexistente", "% Cobertura pré-existente", False, "0 a 100.", "", "percentual"),
            Coluna("cobertura_total", "% Cobertura total", False, "0 a 100.", "80,2", "percentual", aliases=("cob total", "% cob total")),
            Coluna("pendencia", "Pendência?", False, "Sim ou Não.", "Não", lista=sim_nao),
            Coluna("descricao_pendencia", "Descrição da pendência", False, "Obrigatória se houver pendência.", ""),
            Coluna("observacao", "Observação", False, "Texto livre.", "", aliases=("observacoes",)),
        ),
        "projeto escolhido no painel + módulo (já existe uma ação TESTAR do módulo no projeto, que não esteja cancelada nem invalidada)",
        vincula_analista=True,
    )
    acoes = Entidade(
        "acoes", "Ações", "ação", "importacao", "bi-list-task",
        (
            Coluna("modulo", "Módulo", False, "Nome de um módulo já cadastrado. Obrigatório nos tipos de módulo; "
                   "vazio nas ações do projeto (ex.: Registrar RDM, Testar aceitação) e opcional nos tipos de módulo opcional.", "ALRPS001"),
            Coluna("tipo", "Ação", True, "Tipo de ação (código ou nome). Testar tem importação própria.",
                   "Alterar", aliases=("tipo", "tipo de acao")),
            Coluna("horas", "Horas previstas", True, "Múltiplos de 0,5 (ex.: 8 ou 4,5).", "8", "numero"),
            Coluna("descricao", "O que deve ser feito", False, "Texto livre. Obrigatório nas ações do projeto, onde distingue "
                   "várias ações do mesmo tipo.", "Ajustar a regra de carência"),
            Coluna("analista", "Analista", False, "Nome, apelido ou ID funcional. Se não vier, ou não for encontrado, "
                   "você escolhe no painel de vínculo.", "Maria Souza"),
        ),
        "projeto escolhido no painel + módulo + tipo de ação (já existe ação desse tipo no módulo e projeto, que não esteja "
        "cancelada nem invalidada); nas ações do projeto (sem módulo): projeto + tipo + descrição",
        vincula_analista=True,
    )
    return {e.slug: e for e in (modulos, pacotes, testes, acoes)}


ENTIDADES = _entidades()


# ---------------------------------------------------------------- planilha modelo

AZUL, OURO, GELO = "0B1933", "E5C158", "F0F6FF"


def gerar_modelo_xlsx(entidade):
    """Planilha com a aba "Dados" (cabeçalhos; obrigatórios com *) e a aba "Instruções"."""
    colunas = entidade.colunas
    # As listas de domínio vêm do banco (editáveis na Administração), por isso entram só aqui e não na definição fixa.
    listas = {}
    if entidade.slug == "acoes":
        listas["tipo"] = _tipos_para_lista(False)
    if entidade.slug == "modulos":
        listas["linguagem"] = tuple(Linguagem.objects.filter(ativo=True).values_list("nome", flat=True))
        listas["plataforma"] = tuple(Plataforma.objects.filter(ativo=True).values_list("nome", flat=True))
    colunas = tuple(replace(c, lista=listas[c.chave]) if c.chave in listas else c for c in colunas)
    wb = Workbook()
    ws = wb.active
    ws.title = "Dados"
    ws.freeze_panes = "A2"
    for i, c in enumerate(colunas, 1):
        cel = ws.cell(row=1, column=i, value=c.cabecalho)
        cel.font = Font(bold=True, color=AZUL if c.obrigatoria else "FFFFFF")
        cel.fill = PatternFill("solid", fgColor=OURO if c.obrigatoria else "2A4A7F")
        cel.alignment = Alignment(vertical="center", wrap_text=True)
        letra = get_column_letter(i)
        ws.column_dimensions[letra].width = max(14, min(34, len(c.cabecalho) + 6))
        formato = {"data": "DD/MM/YYYY", "hora": "HH:MM", "texto": "@", "percentual": "0.00", "numero": "General"}[c.formato]
        if formato != "General":
            for linha in range(2, LINHAS_FORMATADAS + 2):
                ws.cell(row=linha, column=i).number_format = formato
        opcoes = ",".join(c.lista)
        if c.lista and len(opcoes) <= 255:
            validacao = DataValidation(type="list", formula1=f'"{opcoes}"', allow_blank=True)
            validacao.error, validacao.errorTitle = "Escolha um valor da lista.", "Valor inválido"
            ws.add_data_validation(validacao)
            validacao.add(f"{letra}2:{letra}{LINHAS_FORMATADAS + 1}")
    ws.row_dimensions[1].height = 32

    ins = wb.create_sheet("Instruções")
    ins["A1"] = f"Modelo de importação de {entidade.rotulo.lower()} — Argus Inspect"
    ins["A1"].font = Font(bold=True, size=14, color=AZUL)
    linhas = [
        "Preencha a aba “Dados” a partir da linha 2. Não troque nem apague os títulos das colunas.",
        "Colunas com * no título são obrigatórias (cabeçalho dourado).",
        f"Registro que já existe é ignorado e não é alterado. Chave de existência: {entidade.chave_existencia}.",
        "Pode salvar como CSV (separado por ponto e vírgula ou vírgula, UTF-8) em vez de .xlsx.",
        "Datas: dd/mm/aaaa. Horários: hh:mm. Decimais com vírgula ou ponto.",
    ]
    if entidade.vincula_analista:
        linhas.append("Depois do envio abre o painel de vínculo de analista: você confere as linhas e escolhe o analista antes de gravar.")
    for n, texto in enumerate(linhas, 3):
        ins.cell(row=n, column=1, value=texto)
    topo = len(linhas) + 4
    for j, t in enumerate(("Coluna", "Obrigatória", "Como preencher", "Exemplo"), 1):
        cel = ins.cell(row=topo, column=j, value=t)
        cel.font, cel.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2A4A7F")
    for n, c in enumerate(colunas, topo + 1):
        for j, valor in enumerate((c.titulo, "Sim" if c.obrigatoria else "Não", c.ajuda, c.exemplo), 1):
            cel = ins.cell(row=n, column=j, value=valor)
            cel.alignment = Alignment(wrap_text=True, vertical="top")
            if j == 4:
                cel.number_format = "@"
    for letra, largura in zip("ABCD", (28, 12, 80, 30), strict=True):
        ins.column_dimensions[letra].width = largura
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def gerar_modelo_csv(entidade):
    buf = io.StringIO()
    csv.writer(buf, delimiter=";").writerow([c.cabecalho for c in entidade.colunas])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM: o Excel abre os acentos certo


# ---------------------------------------------------------------- leitura do arquivo


def _celula_para_texto(cel):
    """Valor da célula como texto que as rotinas de análise entendem (datas em ISO)."""
    v = cel.value
    if v is None:
        return ""
    if isinstance(v, bool):
        return "sim" if v else "não"
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0, 0) else v.isoformat(timespec="minutes")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float, Decimal)):
        if "%" in (getattr(cel, "number_format", "") or "") and abs(v) <= 1:
            v = Decimal(str(v)) * 100  # célula formatada como porcentagem guarda 0,845 para 84,5%
        return format(Decimal(str(v)).normalize(), "f")
    return str(v).strip()


def _linhas_do_arquivo(arquivo):
    nome = (arquivo.name or "").lower()
    conteudo = arquivo.read()
    if len(conteudo) > LIMITE_BYTES:
        raise ErroImportacao("Arquivo maior que 5 MB. Divida a carga em arquivos menores.")
    if nome.endswith((".xlsx", ".xlsm")):
        try:
            wb = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        except Exception as exc:  # openpyxl levanta vários tipos para arquivo corrompido
            raise ErroImportacao("Não foi possível abrir a planilha. Confira se é um .xlsx válido.") from exc
        try:
            ws = wb["Dados"] if "Dados" in wb.sheetnames else wb.worksheets[0]
            return [[_celula_para_texto(c) for c in linha] for linha in ws.iter_rows()]
        finally:
            wb.close()
    if nome.endswith((".csv", ".txt")):
        for codificacao in ("utf-8-sig", "cp1252"):
            try:
                texto = conteudo.decode(codificacao)
                break
            except UnicodeDecodeError:
                continue
        primeira = texto.splitlines()[0] if texto.strip() else ""
        delimitador = max(";,\t", key=primeira.count)
        return [[c.strip() for c in linha] for linha in csv.reader(io.StringIO(texto), delimiter=delimitador)]
    raise ErroImportacao("Formato não aceito. Envie um arquivo .xlsx ou .csv.")


def ler_arquivo(arquivo, entidade):
    """Devolve [{"n": nº da linha no arquivo, "v": {chave: texto}}]; ErroImportacao se não der para ler."""
    matriz = _linhas_do_arquivo(arquivo)
    pos = next((i for i, linha in enumerate(matriz) if any(linha)), None)
    if pos is None:
        raise ErroImportacao("O arquivo está vazio.")
    indice, cabecalhos = {}, [norm(t) for t in matriz[pos]]
    for col in entidade.colunas:
        nomes = {norm(col.titulo), norm(col.cabecalho), *(norm(a) for a in col.aliases)}
        achou = next((i for i, h in enumerate(cabecalhos) if h in nomes), None)
        if achou is not None:
            indice[col.chave] = achou
    faltam = [c.titulo for c in entidade.colunas if c.obrigatoria and c.chave not in indice]
    if faltam:
        raise ErroImportacao("Colunas obrigatórias ausentes: " + ", ".join(faltam) + ". Use a planilha modelo.")
    linhas = []
    for n, linha in enumerate(matriz[pos + 1:], pos + 2):
        if not any(linha):
            continue
        linhas.append({"n": n, "v": {k: (linha[i] if i < len(linha) else "") for k, i in indice.items()}})
        if len(linhas) > LIMITE_LINHAS:
            raise ErroImportacao(f"Mais de {LIMITE_LINHAS} linhas. Divida a carga em arquivos menores.")
    if not linhas:
        raise ErroImportacao("Não há linhas de dados abaixo dos títulos.")
    return linhas


# ---------------------------------------------------------------- conversões e buscas


def _decimal(texto, nome, casas=None):
    try:
        valor = Decimal(texto.replace("%", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise ValidationError(f"{nome}: “{texto}” não é um número.") from None
    return valor.quantize(Decimal(10) ** -casas) if casas is not None else valor


def _data(texto, nome):
    texto = texto.strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y"):
        try:
            return datetime.strptime(texto[:10] if formato == "%Y-%m-%d" else texto, formato).date()
        except ValueError:
            continue
    raise ValidationError(f"{nome}: “{texto}” não é uma data válida (use dd/mm/aaaa).")


def _hora(texto, nome):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", texto.strip())
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return time(int(m.group(1)), int(m.group(2)))
    raise ValidationError(f"{nome}: “{texto}” não é um horário válido (use hh:mm).")


def _inteiro(texto, nome):
    valor = _decimal(texto, nome)
    if valor != valor.to_integral_value() or valor < 0:
        raise ValidationError(f"{nome}: informe um número inteiro, sem negativo.")
    return int(valor)


def _sim_nao(texto, nome):
    t = norm(texto)
    if t in ("sim", "s", "1", "true", "verdadeiro", "x"):
        return True
    if t in ("nao", "n", "0", "false", "falso", ""):
        return False
    raise ValidationError(f"{nome}: use Sim ou Não.")


def _mensagens(exc):
    """Achata um ValidationError (com dict ou lista) em frases curtas."""
    if hasattr(exc, "message_dict"):
        return [f"{campo}: {'; '.join(msgs)}" if campo != "__all__" else "; ".join(msgs) for campo, msgs in exc.message_dict.items()]
    return list(exc.messages)


class Contexto:
    """Consultas ao banco feitas uma vez por carga (e não por linha) e memória das chaves já vistas no arquivo."""

    def __init__(self):
        self.vistos = set()
        self._cache = {}
        self.projeto_escolhido = None   # projeto único da carga, escolhido no painel (testes e ações)

    def _uma_vez(self, chave, fabrica):
        if chave not in self._cache:
            self._cache[chave] = fabrica()
        return self._cache[chave]

    @property
    def modulos(self):
        return self._uma_vez("modulos", lambda: {m.nome.lower(): m for m in Modulo.objects.all()})

    @property
    def sistemas(self):
        return self._uma_vez("sistemas", lambda: {s.sigla.upper(): s for s in Sistema.objects.filter(ativo=True)})

    @property
    def pacotes(self):
        return self._uma_vez("pacotes", lambda: set(n.lower() for n in Pacote.objects.values_list("numero_requisicao", flat=True)))

    @property
    def modulos_com_acao(self):
        def carregar():
            acoes = Acao.objects.filter(modulo=OuterRef("pk")).exclude(status=Acao.Status.INVALIDADO)
            return set(Modulo.objects.filter(Exists(acoes)).values_list("pk", flat=True))
        return self._uma_vez("com_acao", carregar)

    @property
    def linguagens(self):
        return self._uma_vez("linguagens", lambda: {norm(x.nome): x for x in Linguagem.objects.filter(ativo=True)})

    @property
    def nomes_linguagens(self):
        return [x.nome for x in self.linguagens.values()]

    @property
    def plataformas(self):
        return self._uma_vez("plataformas", lambda: {norm(x.nome): x for x in Plataforma.objects.filter(ativo=True)})

    @property
    def tipos(self):
        def carregar():
            mapa = {}
            for t in TipoAcao.objects.filter(ativo=True):
                mapa[norm(t.codigo)] = mapa[norm(t.nome)] = t
            return mapa
        return self._uma_vez("tipos", carregar)

    @property
    def analistas(self):
        def carregar():
            mapa = {}
            for a in Analista.objects.filter(ativo=True):
                for texto in (a.nome, a.apelido, a.id_funcional):
                    if texto:
                        mapa.setdefault(norm(texto), set()).add(a.pk)
            return mapa
        return self._uma_vez("analistas", carregar)

    @property
    def acoes_existentes(self):
        def carregar():
            qs = Acao.objects.exclude(status__in=[Acao.Status.CANCELADO, Acao.Status.INVALIDADO])
            return set(qs.values_list("projeto_id", "modulo_id", "tipo_id"))
        return self._uma_vez("acoes", carregar)

    @property
    def acoes_do_projeto_existentes(self):
        """Ações sem módulo se distinguem pela descrição (pode haver várias do mesmo tipo no projeto)."""
        def carregar():
            qs = Acao.objects.filter(modulo__isnull=True).exclude(status__in=[Acao.Status.CANCELADO, Acao.Status.INVALIDADO])
            return {(a.projeto_id, a.tipo_id, norm(a.descricao)) for a in qs}
        return self._uma_vez("acoes_projeto", carregar)

    @property
    def testes_existentes(self):
        def carregar():
            qs = Acao.objects.filter(tipo__codigo=TipoAcao.CODIGO_TESTAR).exclude(
                status__in=[Acao.Status.CANCELADO, Acao.Status.INVALIDADO])
            return set(qs.values_list("projeto_id", "modulo_id"))
        return self._uma_vez("testes", carregar)

    # buscas que devolvem (objeto, mensagem de erro)
    def modulo(self, texto):
        m = self.modulos.get(texto.strip().lower())
        return (m, None) if m else (None, f"Módulo “{texto}” não encontrado.")

    def analista(self, texto):
        """(Analista|None, aviso). Só aceita correspondência única entre os ativos."""
        if not texto:
            return None, None
        ids = self.analistas.get(norm(texto), set())
        if len(ids) == 1:
            return next(iter(ids)), None
        return None, (f"Analista “{texto}” não encontrado entre os ativos." if not ids else f"Mais de um analista com “{texto}”.")


def _faltando(entidade, v):
    return [c.titulo for c in entidade.colunas if c.obrigatoria and not v.get(c.chave, "").strip()]


def _erro(*mensagens):
    return Analise("erro", list(mensagens))


# ---------------------------------------------------------------- análise por entidade


def _analisar_modulo(v, ctx, **_):
    nome = v.get("nome", "").strip()
    if nome and nome.lower() in ctx.modulos:
        return Analise("existe", ["Já existe um módulo com este nome; linha ignorada."])
    if nome and ("modulo", nome.lower()) in ctx.vistos:
        return Analise("existe", ["Nome repetido no arquivo; linha ignorada."])
    faltam = _faltando(ENTIDADES["modulos"], v)
    if faltam:
        return _erro("Campos obrigatórios vazios: " + ", ".join(faltam) + ".")
    ctx.vistos.add(("modulo", nome.lower()))
    linguagem = ctx.linguagens.get(norm(v["linguagem"]))
    if linguagem is None:
        return _erro(f"Linguagem “{v['linguagem']}” não encontrada entre as cadastradas e ativas ({', '.join(ctx.nomes_linguagens)}).")
    modulo = Modulo(nome=nome, linguagem=linguagem, titulo=v["titulo"].strip(), descricao=v.get("descricao", "").strip())
    if v.get("plataforma", "").strip():
        modulo.plataforma = ctx.plataformas.get(norm(v["plataforma"]))
        if modulo.plataforma is None:
            return _erro(f"Plataforma “{v['plataforma']}” não encontrada entre as cadastradas e ativas.")
    if v.get("sistema", "").strip():
        sistema = ctx.sistemas.get(v["sistema"].strip().upper())
        if sistema is None:
            return _erro(f"Sistema “{v['sistema']}” não encontrado entre os cadastrados e ativos.")
        modulo.sistema = sistema
    try:
        modulo.full_clean(exclude=["criado_por"])
    except ValidationError as exc:
        return _erro(*_mensagens(exc))
    return Analise("novo", dados={"modulo": modulo})


def _analisar_pacote(v, ctx, **_):
    req = v.get("requisicao", "").strip()
    if req and req.lower() in ctx.pacotes:
        return Analise("existe", ["Já existe um pacote com esta requisição; linha ignorada."])
    if req and ("pacote", req.lower()) in ctx.vistos:
        return Analise("existe", ["Requisição repetida no arquivo; linha ignorada."])
    faltam = _faltando(ENTIDADES["pacotes"], v)
    if faltam:
        return _erro("Campos obrigatórios vazios: " + ", ".join(faltam) + ".")
    ctx.vistos.add(("pacote", req.lower()))
    erros = []
    sistema = ctx.sistemas.get(v["sistema"].strip().upper())
    if sistema is None:
        erros.append(f"Sistema “{v['sistema']}” não encontrado entre os cadastrados e ativos.")
    nomes = list(dict.fromkeys(n.strip() for n in SEPARADORES.split(v["modulos"]) if n.strip()))
    modulos, inexistentes, sem_acao = [], [], []
    for nome in nomes:
        m = ctx.modulos.get(nome.lower())
        if m is None:
            inexistentes.append(nome)
        elif m.pk not in ctx.modulos_com_acao:
            sem_acao.append(nome)
        else:
            modulos.append(m)
    if inexistentes:
        erros.append("Módulos não cadastrados: " + ", ".join(inexistentes) + ".")
    if sem_acao:
        erros.append("Módulos ainda sem ação registrada: " + ", ".join(sem_acao) + " (a ação nasce antes do pacote).")
    guia = ctx.modulos.get(v["modulo_guia"].strip().lower())
    if guia is None:
        erros.append(f"Módulo guia “{v['modulo_guia']}” não encontrado.")
    elif guia not in modulos and not (inexistentes or sem_acao):
        erros.append("O módulo guia precisa estar na lista de módulos do pacote.")
    data = hora = None
    try:
        if v.get("data_prevista", "").strip():
            data = _data(v["data_prevista"], "Data prevista")
        if v.get("horario", "").strip():
            hora = _hora(v["horario"], "Horário")
        if data and not hora:
            erros.append("Horário previsto é obrigatório quando há data prevista.")
    except ValidationError as exc:
        erros.extend(exc.messages)
    if erros:
        return _erro(*erros)
    pacote = Pacote(numero_requisicao=req, sistema=sistema, modulo_guia=guia, data_prevista_implantacao=data,
                    horario_previsto_implantacao=hora, observacao=v.get("observacao", "").strip())
    try:
        pacote.clean_fields(exclude=["criado_por", "modulo_guia"])
        pacote.clean()
    except ValidationError as exc:
        return _erro(*_mensagens(exc))
    return Analise("novo", dados={"pacote": pacote, "modulos": modulos})


def _projeto_e_modulo(v, ctx):
    """O projeto vem do painel (não da planilha): evita gravar no projeto errado por erro de digitação."""
    e1 = None if ctx.projeto_escolhido else "Escolha o projeto no painel antes de importar."
    modulo, e2 = ctx.modulo(v["modulo"]) if v.get("modulo", "").strip() else (None, None)
    return ctx.projeto_escolhido, modulo, [e for e in (e1, e2) if e]


def _resolver_analista(v, ctx, escolhas, n):
    """Analista da linha: escolha no painel > coluna do arquivo. Devolve (pk|None, avisos)."""
    if escolhas is not None and escolhas.get(n):
        return int(escolhas[n]), []
    pk, aviso = ctx.analista(v.get("analista", "").strip())
    return pk, ([aviso] if aviso else [])


def _analisar_acao(v, ctx, n=None, escolhas=None, **_):
    entidade = ENTIDADES["acoes"]
    avisos = []
    projeto, modulo, erros = _projeto_e_modulo(v, ctx)
    tipo = ctx.tipos.get(norm(v.get("tipo", ""))) if v.get("tipo", "").strip() else None
    do_projeto = tipo is not None and tipo.sem_modulo(modulo is not None)
    descricao_norm = norm(v.get("descricao", ""))
    if projeto and tipo:
        if do_projeto and (projeto.pk, tipo.pk, descricao_norm) in ctx.acoes_do_projeto_existentes and descricao_norm:
            return Analise("existe", ["Já existe ação do projeto deste tipo com esta descrição; linha ignorada."])
        if modulo and not do_projeto and (projeto.pk, modulo.pk, tipo.pk) in ctx.acoes_existentes:
            return Analise("existe", ["Já existe ação deste tipo para o módulo no projeto; linha ignorada."])
    faltam = _faltando(entidade, v)
    if faltam:
        return _erro("Campos obrigatórios vazios: " + ", ".join(faltam) + ".")
    if erros:
        return _erro(*erros)
    if tipo is None:
        return _erro(f"Tipo de ação “{v['tipo']}” não encontrado.")
    if not tipo.ativo:
        return _erro(f"Tipo de ação “{tipo.nome}” está inativo.")
    if tipo.codigo == TipoAcao.CODIGO_TESTAR:
        return _erro("Ações do tipo Testar entram pela importação de Testes.")
    if tipo.e_do_projeto and modulo:
        return _erro(f"“{tipo.nome}” é ação do projeto: deixe o módulo vazio.")
    if do_projeto and not descricao_norm:
        return _erro(f"“{tipo.nome}” sem módulo: descreva o que deve ser feito.")
    if tipo.escopo == TipoAcao.Escopo.MODULO and modulo is None:
        return _erro(f"“{tipo.nome}” é ação de módulo: informe o módulo.")
    chave = ("acao", projeto.pk, modulo.pk if modulo else descricao_norm, tipo.pk)
    if chave in ctx.vistos:
        return Analise("existe", ["Combinação repetida no arquivo; linha ignorada."])
    ctx.vistos.add(chave)
    try:
        horas = _decimal(v["horas"], "Horas previstas", 1)
        analista_pk, avisos = _resolver_analista(v, ctx, escolhas, n)
        acao = Acao(projeto=projeto, modulo=modulo, tipo=tipo, descricao=v.get("descricao", "").strip(), horas_previstas=horas)
        acao.clean_fields(exclude=["criado_por", "analista"])
    except ValidationError as exc:
        return _erro(*_mensagens(exc))
    return Analise("novo", avisos=avisos, dados={"acao": acao, "analista_id": analista_pk})


_STATUS_TESTE = {norm(r): c for c, r in RegistroTeste.Status.choices} | {norm(c): c for c, _ in RegistroTeste.Status.choices}


def _analisar_teste(v, ctx, n=None, escolhas=None, estrito=False, **_):
    entidade = ENTIDADES["testes"]
    projeto, modulo, erros = _projeto_e_modulo(v, ctx)
    if projeto and modulo and (projeto.pk, modulo.pk) in ctx.testes_existentes:
        return Analise("existe", ["Já existe teste deste módulo no projeto; linha ignorada."])
    faltam = _faltando(entidade, v)
    if faltam:
        return _erro("Campos obrigatórios vazios: " + ", ".join(faltam) + ".")
    if erros:
        return _erro(*erros)
    chave = ("teste", projeto.pk, modulo.pk)
    if chave in ctx.vistos:
        return Analise("existe", ["Combinação projeto + módulo repetida no arquivo; linha ignorada."])
    ctx.vistos.add(chave)
    avisos = []
    try:
        horas = _decimal(v["horas"], "Horas planejadas", 1)
        validar_multiplo_meia_hora(horas)
        status = RegistroTeste.Status.INCLUIDO
        if v.get("status", "").strip():
            status = _STATUS_TESTE.get(norm(v["status"]))
            if status is None:
                return _erro(f"Status “{v['status']}” inválido para teste.")
        analista_pk, avisos = _resolver_analista(v, ctx, escolhas, n)
        teste = RegistroTeste(
            status=status, horas_planejadas=horas, analista_id=analista_pk,
            data_inicio=_data(v["data_inicio"], "Data de início") if v.get("data_inicio", "").strip() else None,
            data_fim_prevista=_data(v["data_fim_prevista"], "Data prevista de fim") if v.get("data_fim_prevista", "").strip() else None,
            data_finalizacao=_data(v["data_finalizacao"], "Data de finalização") if v.get("data_finalizacao", "").strip() else None,
            scripts_codificados=_inteiro(v["scripts_codificados"], "Scripts codificados") if v.get("scripts_codificados", "").strip() else None,
            scripts_ok=_inteiro(v["scripts_ok"], "Scripts OK") if v.get("scripts_ok", "").strip() else None,
            pendencia=_sim_nao(v.get("pendencia", ""), "Pendência?"),
            descricao_pendencia=v.get("descricao_pendencia", "").strip(), observacao=v.get("observacao", "").strip(),
        )
        for campo, nome in (("cobertura_nova", "% Cobertura código novo"), ("cobertura_preexistente", "% Cobertura pré-existente"),
                            ("cobertura_total", "% Cobertura total")):
            if v.get(campo, "").strip():
                setattr(teste, campo, _decimal(v[campo], nome, 2))
        teste.clean_fields(exclude=["acao", "criado_por", "analista"])
        try:
            teste.clean()
        except ValidationError as exc:
            mensagens = _mensagens(exc)
            # Falta só o analista: na prévia vira aviso (você escolhe no painel); ao gravar, é erro.
            if not estrito and not analista_pk and len(mensagens) == 1 and "analista" in mensagens[0].lower():
                avisos.append("Esse status exige analista: escolha no painel.")
            else:
                raise
    except ValidationError as exc:
        return _erro(*_mensagens(exc))
    return Analise("novo", avisos=avisos, dados={"teste": teste, "projeto": projeto, "modulo": modulo, "analista_id": analista_pk})


_ANALISADORES = {"modulos": _analisar_modulo, "pacotes": _analisar_pacote, "testes": _analisar_teste, "acoes": _analisar_acao}


def descrever(entidade, v):
    """Identificação curta da linha para as telas (a chave que o usuário reconhece)."""
    partes = {
        "modulos": ("nome",), "pacotes": ("requisicao",), "testes": ("modulo",), "acoes": ("modulo", "tipo"),
    }[entidade.slug]
    if entidade.slug == "acoes" and not v.get("modulo", "").strip():  # ação do projeto: a descrição identifica
        partes, v = ("tipo", "descricao"), {**v, "descricao": v.get("descricao", "")[:40]}
    return " · ".join(v.get(p, "") for p in partes if v.get(p, ""))


def analisar(entidade, linhas, escolhas=None, estrito=False, projeto=None):
    """Valida sem gravar. Devolve [(linha, Analise)] na ordem do arquivo. `projeto`: Projeto da carga (testes e ações)."""
    ctx = Contexto()
    ctx.projeto_escolhido = projeto
    funcao = _ANALISADORES[entidade.slug]
    return [(linha, funcao(linha["v"], ctx, n=linha["n"], escolhas=escolhas, estrito=estrito)) for linha in linhas]


# ---------------------------------------------------------------- gravação


def _gravar_modulo(dados, usuario):
    modulo = dados["modulo"]
    modulo.criado_por = usuario
    modulo.save()
    return f"Módulo {modulo.nome} incluído."


def _gravar_pacote(dados, usuario):
    pacote = dados["pacote"]
    pacote.criado_por = usuario
    pacote.save()
    pacote.modulos.set(dados["modulos"])
    servico.registrar_historico(pacote, "", pacote.status, usuario, "Inclusão por importação")
    return f"Pacote {pacote.numero_requisicao} incluído."


def _gravar_acao(dados, usuario):
    acao = dados["acao"]
    acao.analista_id = dados["analista_id"]
    servico.criar_acao(acao, usuario)
    return f"Ação #{acao.pk} incluída."


def _gravar_teste(dados, usuario):
    modelo = dados["teste"]
    acao = Acao(projeto=dados["projeto"], modulo=dados["modulo"], horas_previstas=modelo.horas_planejadas,
                tipo=TipoAcao.objects.get(codigo=TipoAcao.CODIGO_TESTAR), analista_id=dados["analista_id"])
    servico.criar_acao(acao, usuario)  # cria também o registro de teste (status Incluído)
    teste = acao.registro_teste
    for campo in ("analista_id", "data_inicio", "data_fim_prevista", "data_finalizacao", "scripts_codificados", "scripts_ok",
                  "cobertura_nova", "cobertura_preexistente", "cobertura_total", "pendencia", "descricao_pendencia", "observacao"):
        setattr(teste, campo, getattr(modelo, campo))
    teste.horas_planejadas = modelo.horas_planejadas
    anterior, teste.status = teste.status, modelo.status
    teste.full_clean(exclude=["criado_por"])
    teste.save()
    if teste.status != anterior:
        servico.registrar_historico(teste, anterior, teste.status, usuario, "Importação")
    return f"Teste do módulo {dados['modulo'].nome} incluído (ação #{acao.pk})."


_GRAVADORES = {"modulos": _gravar_modulo, "pacotes": _gravar_pacote, "testes": _gravar_teste, "acoes": _gravar_acao}


def gravar(entidade, linhas, usuario, escolhas=None, projeto=None):
    """Grava as linhas novas. Cada linha tem sua transação: erro numa não impede as outras.

    Devolve [{"n", "descricao", "situacao": criado|ignorado|erro, "mensagens": [...]}].
    """
    resultado = []
    for linha, analise in analisar(entidade, linhas, escolhas=escolhas, estrito=True, projeto=projeto):
        item = {"n": linha["n"], "descricao": descrever(entidade, linha["v"]), "mensagens": analise.mensagens + analise.avisos}
        if analise.situacao == "existe":
            item["situacao"] = "ignorado"
        elif analise.situacao == "erro":
            item["situacao"] = "erro"
        else:
            try:
                with transaction.atomic():
                    item["mensagens"] = [_GRAVADORES[entidade.slug](analise.dados, usuario)]
                item["situacao"] = "criado"
            except (ValidationError, IntegrityError) as exc:
                item["situacao"] = "erro"
                item["mensagens"] = _mensagens(exc) if isinstance(exc, ValidationError) else ["Não foi possível gravar (dado duplicado ou inválido)."]
        resultado.append(item)
    return resultado
