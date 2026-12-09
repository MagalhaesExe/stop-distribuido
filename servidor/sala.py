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

from . import protocolo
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

    async def iniciar_partida(self, nome: str, data: dict) -> None:
        """mensagem `iniciar_partida` (só o dono, só em AGUARDANDO).

        TODO [Servidor] Rodadas: sortear letra, estados da sala
          1. exigir >= config.MIN_JOGADORES (JOGADORES_INSUFICIENTES) e
             configuração válida: categorias 3..10, modo "rodadas"|"pontos",
             limite > 0 (CONFIG_INVALIDA);
          2. guardar categorias/modo/limite, zerar placar, rodada e letras usadas;
          3. iniciar a rodada: regras.sortear_letra, estado JOGANDO,
             broadcast `rodada_iniciada` e timer de config.TEMPO_RODADA_S
             (ao esgotar, STOP do servidor com por = None).
        """
        self._exigir_dono(nome)
        self._exigir_estado(Estado.AGUARDANDO)
        raise _nao_implementado("iniciar_partida")

    async def receber_stop(self, nome: str, data: dict) -> None:
        """mensagem `stop`: o ponto de condição de corrida do sistema.

        TODO [Servidor] STOP + coleta das respostas (prazo 3s)
          - em COLETANDO (alguém já ganhou a corrida): tratar como
            receber_respostas, para as respostas não se perderem;
          - em JOGANDO: exigir regras.respostas_completas (STOP_INCOMPLETO),
            guardar as respostas, mudar para COLETANDO, cancelar o timer da
            rodada, broadcast `stop_acionado` e timer de config.PRAZO_COLETA_S.
          obs: checar o estado e trocar pra COLETANDO sem `await` no meio.
        """
        self._exigir_estado(Estado.JOGANDO, Estado.COLETANDO)
        raise _nao_implementado("stop")

    async def receber_respostas(self, nome: str, data: dict) -> None:
        """mensagem `enviar_respostas` (uma vez por jogador, em COLETANDO).

        TODO [Servidor] STOP + coleta das respostas (prazo 3s)
          guardar as respostas, broadcast `progresso` (fase "coleta") e, se
          todos enviaram, iniciar a votação sem esperar o prazo:
          regras.auto_invalidas, estado VOTANDO, broadcast `votacao_iniciada`
          e timer de config.PRAZO_VOTACAO_S.
        """
        self._exigir_estado(Estado.COLETANDO)
        raise _nao_implementado("enviar_respostas")

    async def receber_votos(self, nome: str, data: dict) -> None:
        """mensagem `enviar_votos` (uma vez por jogador, em VOTANDO).

        TODO [Servidor] Votação (prazo 45s)
          guardar os votos, broadcast `progresso` (fase "votacao") e, se todos
          votaram: regras.apurar_votos, regras.calcular_pontos, somar no placar,
          estado RESULTADO e broadcast `resultado_rodada`. Se
          regras.partida_terminou: estado FIM, broadcast `partida_encerrada`
          e voltar para AGUARDANDO.
        """
        self._exigir_estado(Estado.VOTANDO)
        raise _nao_implementado("enviar_votos")

    async def proxima_rodada(self, nome: str, data: dict) -> None:
        """mensagem `proxima_rodada` (só o dono, em RESULTADO).

        TODO [Servidor] Rodadas: sortear letra, estados da sala
          limpar respostas/votos e iniciar a próxima rodada (mesmo passo 3
          de iniciar_partida).
        """
        self._exigir_dono(nome)
        self._exigir_estado(Estado.RESULTADO)
        raise _nao_implementado("proxima_rodada")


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
