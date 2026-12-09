"""estado das salas e broadcast pros jogadores (seções 4 e 7 do docs/PROTOCOLO.md).

regra de concorrência: o asyncio roda uma corrotina por vez e só troca de
tarefa num `await`. então todo trecho que verifica e depois muda o estado da
sala fica sem `await` no meio. é isso que deixa a operação atômica e resolve,
por exemplo, dois STOPs chegando quase juntos. ordem nos métodos:

    1. validar (lança ErroProtocolo se algo estiver errado);
    2. mudar o estado;
    3. só depois `await self.broadcast(...)`.
"""

import asyncio
import logging
from dataclasses import dataclass
from enum import Enum

from aiohttp import web

from . import config, protocolo, regras
from .protocolo import ErroProtocolo

log = logging.getLogger(__name__)


class Estado(str, Enum):
    AGUARDANDO = "AGUARDANDO"
    JOGANDO = "JOGANDO"
    COLETANDO = "COLETANDO"
    VOTANDO = "VOTANDO"
    RESULTADO = "RESULTADO"
    FIM = "FIM"


@dataclass(eq=False)
class Jogador:
    nome: str
    ws: web.WebSocketResponse

    async def enviar(self, texto: str) -> None:
        await self.ws.send_str(texto)


def _nao_implementado(funcionalidade: str) -> ErroProtocolo:
    return ErroProtocolo(protocolo.ESTADO_INVALIDO, f"{funcionalidade}: ainda não implementado")


def _validar_config(data: dict) -> tuple[list[str], str, int]:
    """confere o `data` do iniciar_partida e devolve (categorias, modo, limite)."""

    def invalida(mensagem: str) -> ErroProtocolo:
        return ErroProtocolo(protocolo.CONFIG_INVALIDA, mensagem)

    categorias = data.get("categorias")
    if not isinstance(categorias, list) or not all(isinstance(c, str) for c in categorias):
        raise invalida("categorias deve ser uma lista de textos")
    categorias = [c.strip() for c in categorias]
    if not config.MIN_CATEGORIAS <= len(categorias) <= config.MAX_CATEGORIAS:
        raise invalida(f"escolha de {config.MIN_CATEGORIAS} a {config.MAX_CATEGORIAS} categorias")
    if any(not c or len(c) > config.TAM_MAX_CATEGORIA for c in categorias):
        raise invalida(f"categoria vazia ou com mais de {config.TAM_MAX_CATEGORIA} caracteres")
    # "Cor" e "cor " seriam duas colunas iguais pro jogador
    if len({regras.normalizar(c) for c in categorias}) != len(categorias):
        raise invalida("categorias repetidas")

    modo = data.get("modo")
    if modo not in ("rodadas", "pontos"):
        raise invalida('modo deve ser "rodadas" ou "pontos"')

    limite = data.get("limite")
    # bool é subclasse de int: sem esse cuidado, true passaria como limite 1
    if not isinstance(limite, int) or isinstance(limite, bool) or limite <= 0:
        raise invalida("limite deve ser um inteiro maior que zero")
    if modo == "rodadas" and limite > len(config.LETRAS):
        raise invalida(f"no máximo {len(config.LETRAS)} rodadas, as letras não se repetem")

    return categorias, modo, limite


class Sala:
    def __init__(self, nome: str):
        self.nome = nome
        self.jogadores: dict[str, Jogador] = {}  # o dict guarda a ordem de entrada
        self.dono: str | None = None
        self.estado = Estado.AGUARDANDO

        # partida (preenchidos no iniciar_partida)
        self.categorias: list[str] = []
        self.modo = "rodadas"
        self.limite = 0
        self.rodada = 0
        self.letra: str | None = None
        self.letras_usadas: set[str] = set()
        self.placar: dict[str, int] = {}

        # rodada atual
        self.respostas: dict[str, dict[str, str]] = {}  # jogador -> categoria -> resposta
        self.automaticas: dict[str, set[str]] = {}  # inválidas sem voto, calculadas ao abrir a votação
        self.votos: dict[str, dict[str, dict[str, bool]]] = {}  # votante -> jogador -> categoria -> válida?
        self.prazo: asyncio.Task | None = None  # timer da fase atual (rodada, coleta ou votação)

    @property
    def vazia(self) -> bool:
        return not self.jogadores

    def adicionar(self, jogador: Jogador) -> None:
        # síncrono de propósito: sem await entre checar o nome e incluir
        if self.estado != Estado.AGUARDANDO:
            raise ErroProtocolo(protocolo.PARTIDA_EM_ANDAMENTO, "a partida desta sala já começou")
        if jogador.nome in self.jogadores:
            raise ErroProtocolo(protocolo.NOME_EM_USO, f"já existe um jogador chamado {jogador.nome!r}")
        self.jogadores[jogador.nome] = jogador
        if self.dono is None:
            self.dono = jogador.nome

    async def remover(self, nome: str) -> None:
        self.jogadores.pop(nome, None)
        if self.dono == nome:
            self.dono = next(iter(self.jogadores), None)
        # TODO [Servidor] Desconexões e timeouts:
        #   - com partida em andamento e menos de config.MIN_JOGADORES,
        #     cancelar o timer (self.prazo) e voltar para AGUARDANDO;
        #   - em COLETANDO/VOTANDO, se todos os que restaram já enviaram,
        #     avançar de fase sem esperar o prazo.
        if not self.vazia:
            await self.enviar_estado()

    def estado_publico(self) -> dict:
        """dados da mensagem `sala_atualizada`."""
        return {"jogadores": list(self.jogadores), "dono": self.dono, "estado": self.estado.value}

    async def broadcast(self, tipo: str, data: dict | None = None) -> None:
        texto = protocolo.montar(tipo, data)
        destinatarios = list(self.jogadores.values())  # cópia: a sala pode mudar durante os awaits
        resultados = await asyncio.gather(
            *(j.enviar(texto) for j in destinatarios), return_exceptions=True
        )
        for jogador, resultado in zip(destinatarios, resultados):
            if isinstance(resultado, Exception):
                log.warning("falha ao enviar %s para %s: %r", tipo, jogador.nome, resultado)

    async def enviar_estado(self) -> None:
        await self.broadcast(protocolo.SALA_ATUALIZADA, self.estado_publico())

    def _exigir_dono(self, nome: str) -> None:
        if nome != self.dono:
            raise ErroProtocolo(protocolo.NAO_E_DONO, "apenas o dono da sala pode fazer isso")

    def _exigir_estado(self, *estados: Estado) -> None:
        if self.estado not in estados:
            raise ErroProtocolo(
                protocolo.ESTADO_INVALIDO, f"mensagem não aceita no estado {self.estado.value}"
            )

    def _agendar(self, segundos: float, ao_esgotar) -> None:
        """troca o timer da fase atual. `ao_esgotar` é uma função que devolve corrotina."""
        self._cancelar_prazo()
        self.prazo = asyncio.create_task(self._esperar(segundos, ao_esgotar))

    def _cancelar_prazo(self) -> None:
        if self.prazo is not None:
            self.prazo.cancel()
            self.prazo = None

    async def _esperar(self, segundos: float, ao_esgotar) -> None:
        await asyncio.sleep(segundos)
        # solta antes de chamar: se ao_esgotar agendar o próximo prazo,
        # o _cancelar_prazo lá dentro cancelaria esta própria task
        self.prazo = None
        try:
            await ao_esgotar()
        except Exception:
            # task solta: sem isso o erro some sem ninguém ver
            log.exception("erro no prazo da sala %s", self.nome)

    async def iniciar_partida(self, nome: str, data: dict) -> None:
        """mensagem `iniciar_partida` (só o dono, só em AGUARDANDO)."""
        self._exigir_dono(nome)
        self._exigir_estado(Estado.AGUARDANDO)
        if len(self.jogadores) < config.MIN_JOGADORES:
            raise ErroProtocolo(
                protocolo.JOGADORES_INSUFICIENTES,
                f"são precisos pelo menos {config.MIN_JOGADORES} jogadores",
            )
        self.categorias, self.modo, self.limite = _validar_config(data)
        self.rodada = 0
        self.letras_usadas = set()
        self.placar = {j: 0 for j in self.jogadores}
        # sem await até o estado virar JOGANDO: dois cliques do dono não iniciam duas partidas
        await self._iniciar_rodada()

    async def _iniciar_rodada(self) -> None:
        letra = regras.sortear_letra(self.letras_usadas)
        if letra is None:
            # no modo "pontos" as 22 letras podem acabar antes de alguém chegar no limite
            await self._encerrar_partida()
            return
        self.rodada += 1
        self.letra = letra
        self.letras_usadas.add(letra)
        self.respostas = {}
        self.automaticas = {}
        self.votos = {}
        self.estado = Estado.JOGANDO
        rodada = self.rodada
        self._agendar(config.TEMPO_RODADA_S, lambda: self._tempo_esgotado(rodada))
        log.info("sala %s: rodada %d, letra %s", self.nome, rodada, letra)

        await self.broadcast(
            protocolo.RODADA_INICIADA,
            {
                "rodada": rodada,
                "letra": letra,
                "categorias": self.categorias,
                "tempo_s": config.TEMPO_RODADA_S,
            },
        )
        await self.enviar_estado()

    async def _tempo_esgotado(self, rodada: int) -> None:
        # timer velho (de outra fase ou rodada) não pode dar STOP na rodada nova
        if self.estado != Estado.JOGANDO or self.rodada != rodada:
            return
        log.info("sala %s: tempo da rodada %d esgotado", self.nome, rodada)
        await self._acionar_stop(por=None)

    async def _acionar_stop(self, por: str | None) -> None:
        """JOGANDO -> COLETANDO. por = None quando foi o tempo que acabou."""
        self.estado = Estado.COLETANDO
        rodada = self.rodada
        self._agendar(config.PRAZO_COLETA_S, lambda: self._coleta_esgotada(rodada))
        log.info("sala %s: STOP de %s na rodada %d", self.nome, por or "(tempo)", rodada)

        await self.broadcast(
            protocolo.STOP_ACIONADO, {"por": por, "prazo_s": config.PRAZO_COLETA_S}
        )
        await self.enviar_estado()

    async def _coleta_esgotada(self, rodada: int) -> None:
        if self.estado != Estado.COLETANDO or self.rodada != rodada:
            return
        await self._iniciar_votacao()

    async def _iniciar_votacao(self) -> None:
        """COLETANDO -> VOTANDO, com as respostas de quem está na sala."""
        vazias = {c: "" for c in self.categorias}
        # quem não enviou no prazo fica com tudo vazio; quem caiu sai, senão a
        # ausência dele na votação contaria como voto a favor de todo mundo
        self.respostas = {j: self.respostas.get(j, dict(vazias)) for j in self.jogadores}
        self.automaticas = regras.auto_invalidas(self.respostas, self.letra)
        self.votos = {}
        self.estado = Estado.VOTANDO
        rodada = self.rodada
        self._agendar(config.PRAZO_VOTACAO_S, lambda: self._votacao_esgotada(rodada))

        await self.broadcast(
            protocolo.VOTACAO_INICIADA,
            {
                "respostas": self.respostas,
                "auto_invalidas": {
                    j: [c for c in self.categorias if c in cats]
                    for j, cats in self.automaticas.items()
                },
                "prazo_s": config.PRAZO_VOTACAO_S,
            },
        )
        await self.enviar_estado()

    async def _votacao_esgotada(self, rodada: int) -> None:
        if self.estado != Estado.VOTANDO or self.rodada != rodada:
            return
        log.info("sala %s: prazo da votação esgotado", self.nome)
        # TODO [Servidor] Votação (prazo 45s): apurar com os votos que chegaram

    def _ler_respostas(self, data: dict) -> dict[str, str]:
        """`data.respostas` só com as categorias da partida, e sempre texto."""
        bruto = data.get("respostas")
        if not isinstance(bruto, dict):
            raise ErroProtocolo(protocolo.MENSAGEM_INVALIDA, "campo 'respostas' obrigatório")
        # corta em vez de recusar: na coleta o cliente não tem como reenviar
        return {
            c: bruto[c].strip()[: config.TAM_MAX_RESPOSTA] if isinstance(bruto.get(c), str) else ""
            for c in self.categorias
        }

    async def _enviar_progresso(self, fase: str, feitos: dict) -> None:
        concluidos = sum(1 for j in self.jogadores if j in feitos)
        await self.broadcast(
            protocolo.PROGRESSO,
            {"fase": fase, "concluidos": concluidos, "total": len(self.jogadores)},
        )

    async def _encerrar_partida(self) -> None:
        """estado FIM, broadcast `partida_encerrada` e volta pro lobby."""
        self._cancelar_prazo()
        self.estado = Estado.FIM
        placar = dict(self.placar)
        await self.broadcast(
            protocolo.PARTIDA_ENCERRADA,
            {"placar": placar, "vencedores": regras.vencedores(placar)},
        )
        self.estado = Estado.AGUARDANDO
        await self.enviar_estado()

    async def receber_stop(self, nome: str, data: dict) -> None:
        """mensagem `stop`: o ponto de condição de corrida do sistema."""
        self._exigir_estado(Estado.JOGANDO, Estado.COLETANDO)
        if self.estado == Estado.COLETANDO:
            # perdeu a corrida: o stop vira envio de respostas, nada se perde
            await self.receber_respostas(nome, data)
            return
        respostas = self._ler_respostas(data)
        if not regras.respostas_completas(respostas, self.categorias):
            raise ErroProtocolo(protocolo.STOP_INCOMPLETO, "preencha todas as categorias antes do STOP")
        self.respostas[nome] = respostas
        # o _acionar_stop troca o estado antes do primeiro await dele. então do
        # `if` lá em cima até COLETANDO ninguém mais roda: só um STOP ganha
        await self._acionar_stop(por=nome)

    async def receber_respostas(self, nome: str, data: dict) -> None:
        """mensagem `enviar_respostas` (uma vez por jogador, em COLETANDO)."""
        if self.estado in (Estado.VOTANDO, Estado.RESULTADO):
            # chegou depois da coleta fechar (prazo ou todo mundo já tinha
            # mandado). acontece direto, então não é erro: só não conta
            return
        self._exigir_estado(Estado.COLETANDO)
        if nome in self.respostas:
            # normal: quem mandou STOP também recebe stop_acionado e o cliente
            # reenvia sozinho. fica a primeira, sem erro
            return
        self.respostas[nome] = self._ler_respostas(data)
        # decide antes de qualquer await: se o progresso fosse antes, duas
        # respostas chegando juntas veriam "todos enviaram" e abririam duas votações
        if all(j in self.respostas for j in self.jogadores):
            await self._iniciar_votacao()
        else:
            await self._enviar_progresso("coleta", self.respostas)

    async def receber_votos(self, nome: str, data: dict) -> None:
        """mensagem `enviar_votos` (uma vez por jogador, em VOTANDO).

        TODO [Servidor] Votação (prazo 45s)
          guardar os votos, broadcast `progresso` (fase "votacao") e, se todos
          votaram: regras.apurar_votos, regras.calcular_pontos, somar no placar,
          estado RESULTADO e broadcast `resultado_rodada`. Se
          regras.partida_terminou (ou as letras acabaram): self._encerrar_partida().
        """
        self._exigir_estado(Estado.VOTANDO)
        raise _nao_implementado("enviar_votos")

    async def proxima_rodada(self, nome: str, data: dict) -> None:
        """mensagem `proxima_rodada` (só o dono, em RESULTADO)."""
        self._exigir_dono(nome)
        self._exigir_estado(Estado.RESULTADO)
        await self._iniciar_rodada()


class Salas:
    def __init__(self):
        self._salas: dict[str, Sala] = {}

    def obter_ou_criar(self, nome: str) -> Sala:
        if nome not in self._salas:
            self._salas[nome] = Sala(nome)
            log.info("sala criada: %s", nome)
        return self._salas[nome]

    def descartar_se_vazia(self, sala: Sala) -> None:
        if sala.vazia and self._salas.get(sala.nome) is sala:
            del self._salas[sala.nome]
            log.info("sala removida: %s", sala.nome)

    def __len__(self) -> int:
        return len(self._salas)
