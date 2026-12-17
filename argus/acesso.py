"""Controle de acesso por nível do analista vinculado ao usuário Django.

Regras (docs/DECISOES.md, seção 8):
- sem vínculo com analista: só consulta inspeções e ações;
- nível 1: acesso total;
- nível 2: total, exceto cadastro de analistas (só lista nome, cargo e horas/dia) e parâmetros;
- nível 3: consulta tudo e só edita inspeções, testes e ações vinculados a ele.
Superusuário é tratado como nível 1 para nunca ficar trancado fora do sistema.
"""

from django.db.models import Q

VER, INCLUIR, ALTERAR, EXCLUIR = "ver", "incluir", "alterar", "excluir"

# Recursos em que o nível 3 edita somente o que é dele.
RECURSOS_DO_ANALISTA = {"inspecao", "teste", "acao"}
RECURSOS_SEM_VINCULO = {"inspecao", "acao"}
# Restritos ao nível 1 (nível 2 só consulta; a importação em lote nem aparece para ele).
RECURSOS_SO_NIVEL_1 = {"analista", "parametro", "importacao"}


class Perfil:
    """Resumo do que o usuário logado pode fazer; calculado uma vez por requisição."""

    def __init__(self, usuario):
        from argus.models import Analista

        self.usuario = usuario
        self.analista = None
        self.nivel = None
        if not usuario.is_authenticated:
            return
        if usuario.is_superuser:
            self.nivel = Analista.NivelAcesso.TOTAL
        self.analista = Analista.objects.filter(usuario=usuario, ativo=True).first()
        if self.analista and self.nivel is None:
            self.nivel = self.analista.nivel_acesso

    @property
    def sem_vinculo(self):
        return self.nivel is None

    @property
    def rotulo(self):
        from argus.models import Analista

        return "Consulta (sem vínculo)" if self.sem_vinculo else Analista.NivelAcesso(self.nivel).label

    def pode(self, recurso, operacao=VER):
        """Permissão geral para o recurso (sem olhar um registro específico)."""
        if self.usuario is None or not self.usuario.is_authenticated:
            return False
        if self.sem_vinculo:
            return operacao == VER and recurso in RECURSOS_SEM_VINCULO
        if self.nivel == 1:
            return True
        if self.nivel == 2:
            if recurso == "importacao":
                return False
            return operacao == VER or recurso not in RECURSOS_SO_NIVEL_1
        if recurso == "importacao":
            return False
        # Nível 3: consulta tudo; editar só nos próprios registros (checado em pode_editar).
        return operacao == VER or (operacao == ALTERAR and recurso in RECURSOS_DO_ANALISTA)

    def pode_editar(self, recurso, objeto):
        """Permissão de alteração para um registro específico."""
        if not self.pode(recurso, ALTERAR):
            return False
        if self.nivel != 3:
            return True
        return self.e_do_analista(recurso, objeto)

    def e_do_analista(self, recurso, objeto):
        """Vínculo do registro com o analista do usuário (base da regra do nível 3)."""
        if self.analista is None:
            return False
        a = self.analista
        if recurso == "acao":
            # Ação pendente sem responsável pode ser assumida pelo próprio analista.
            from argus.models import Acao

            return objeto.analista_id == a.pk or (objeto.analista_id is None and objeto.status == Acao.Status.PENDENTE)
        if recurso == "teste":
            return objeto.analista_id == a.pk or objeto.acao.analista_id == a.pk
        if recurso == "inspecao":
            from argus.models import Acao, RegistroTeste

            acoes = Acao.objects.filter(projeto_id=objeto.projeto_id, modulo_id=objeto.modulo_id).exclude(status=Acao.Status.INVALIDADO)
            if acoes.filter(analista=a).exists():
                return True
            return RegistroTeste.objects.filter(acao__in=acoes, analista=a).exists()
        return False

    def filtro_proprios(self, recurso):
        """Filtro de queryset para 'Só os meus' nas listagens."""
        if self.analista is None:
            return Q(pk__in=[])
        if recurso == "acao":
            return Q(analista=self.analista)
        if recurso == "teste":
            return Q(analista=self.analista) | Q(acao__analista=self.analista)
        return Q(pk__in=[])


def perfil_da_requisicao(request):
    if not hasattr(request, "_perfil_argus"):
        request._perfil_argus = Perfil(request.user)
    return request._perfil_argus


def contexto_acesso(request):
    """Context processor: disponibiliza `perfil` em todos os templates."""
    return {"perfil": perfil_da_requisicao(request)}
