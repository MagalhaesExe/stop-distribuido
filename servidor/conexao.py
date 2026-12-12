"""camada de rede: uma corrotina por conexão WebSocket (seção 1 do docs/PROTOCOLO.md).

cada navegador ganha uma execução de `tratar_websocket`, que lê as mensagens
em ordem, interpreta o envelope (protocolo.py) e repassa pro tratador do
`type` (tabela DESPACHO). erro previsto volta pro remetente como mensagem
`erro` e a conexão continua aberta.
"""

import logging

from aiohttp import WSMsgType, web

from . import config, protocolo
from .protocolo import ErroProtocolo
from .sala import Jogador, Sala, Salas

log = logging.getLogger(__name__)

CHAVE_SALAS = web.AppKey("salas", Salas)


class Sessao:
    def __init__(self, ws: web.WebSocketResponse):
        """Armazena o vínculo entre uma conexão WebSocket, o jogador e sua sala.

        Parâmetros:
            ws (web.WebSocketResponse): conexão WebSocket ativa do cliente.
        Retorno:
            None.
        """
        self.ws = ws
        self.jogador: Jogador | None = None
        self.sala: Sala | None = None


async def tratar_websocket(request: web.Request) -> web.WebSocketResponse:
    """Gerencia o ciclo de vida completo de uma conexão WebSocket de cliente.

    Parâmetros:
        request (web.Request): requisição HTTP de upgrade para WebSocket.
    Retorno:
        web.WebSocketResponse: conexão WebSocket encerrada ao final do loop.
    """
    ws = web.WebSocketResponse(heartbeat=config.HEARTBEAT_S)
    await ws.prepare(request)
    salas = request.app[CHAVE_SALAS]
    sessao = Sessao(ws)
    log.info("conexão aberta: %s", request.remote)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                await processar(sessao, salas, msg.data)
    finally:
        # roda tanto no fechamento normal quanto se a conexão cair
        await sair(sessao, salas)
        log.info("conexão fechada: %s", request.remote)
    return ws


async def processar(sessao: Sessao, salas: Salas, texto: str) -> None:
    """Interpreta uma mensagem recebida, despacha para o tratador e responde erros.

    Parâmetros:
        sessao (Sessao): sessão do cliente remetente.
        salas (Salas): gerenciador global de salas ativas.
        texto (str): payload JSON recebido pelo WebSocket.
    Retorno:
        None.
    """
    try:
        tipo, data = protocolo.interpretar(texto)
        tratador = DESPACHO.get(tipo)
        if tratador is None:
            raise ErroProtocolo(protocolo.MENSAGEM_INVALIDA, f"type desconhecido: {tipo!r}")
        if tipo != protocolo.ENTRAR_SALA and sessao.sala is None:
            raise ErroProtocolo(protocolo.ESTADO_INVALIDO, "entre em uma sala primeiro")
        await tratador(sessao, salas, data)
    except ErroProtocolo as erro:
        await sessao.ws.send_str(protocolo.montar_erro(erro))


def _texto_obrigatorio(data: dict, campo: str) -> str:
    """Extrai e valida um campo textual obrigatório dentro do limite de caracteres.

    Parâmetros:
        data (dict): dicionário de dados da mensagem recebida.
        campo (str): nome da chave obrigatória a validar.
    Retorno:
        str: texto validado e sem espaços nas pontas.
    """
    valor = data.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise ErroProtocolo(protocolo.MENSAGEM_INVALIDA, f"campo {campo!r} obrigatório")
    valor = valor.strip()
    if len(valor) > config.TAM_MAX_NOME:
        raise ErroProtocolo(
            protocolo.MENSAGEM_INVALIDA, f"campo {campo!r} com mais de {config.TAM_MAX_NOME} caracteres"
        )
    return valor


async def entrar_sala(sessao: Sessao, salas: Salas, data: dict) -> None:
    """Trata o pedido de entrada do jogador em uma sala (criando-a se não existir).

    Parâmetros:
        sessao (Sessao): sessão WebSocket do cliente.
        salas (Salas): gerenciador global de salas.
        data (dict): dados contendo 'nome' e 'sala'.
    Retorno:
        None.
    """
    if sessao.sala is not None:
        raise ErroProtocolo(protocolo.ESTADO_INVALIDO, "você já está em uma sala")
    nome = _texto_obrigatorio(data, "nome")
    nome_sala = _texto_obrigatorio(data, "sala")

    # sem await entre criar a sala e adicionar o jogador: fica atômico
    sala = salas.obter_ou_criar(nome_sala)
    jogador = Jogador(nome, sessao.ws)
    sala.adicionar(jogador)
    sessao.jogador, sessao.sala = jogador, sala
    log.info("%s entrou na sala %s", nome, nome_sala)

    await jogador.enviar(
        protocolo.montar(protocolo.BEM_VINDO, {"voce": nome, "sala": nome_sala, "dono": sala.dono})
    )
    await sala.enviar_estado()


async def sair(sessao: Sessao, salas: Salas) -> None:
    """Remove o jogador da sala ao desconectar e descarta a sala se ficar vazia.

    Parâmetros:
        sessao (Sessao): sessão WebSocket que foi encerrada.
        salas (Salas): gerenciador global de salas.
    Retorno:
        None.
    """
    sala, jogador = sessao.sala, sessao.jogador
    if sala is None or jogador is None:
        return
    sessao.sala = sessao.jogador = None
    log.info("%s saiu da sala %s", jogador.nome, sala.nome)
    await sala.remover(jogador.nome)
    salas.descartar_se_vazia(sala)


DESPACHO = {
    protocolo.ENTRAR_SALA: entrar_sala,
    protocolo.INICIAR_PARTIDA: lambda s, _, d: s.sala.iniciar_partida(s.jogador.nome, d),
    protocolo.STOP: lambda s, _, d: s.sala.receber_stop(s.jogador.nome, d),
    protocolo.ENVIAR_RESPOSTAS: lambda s, _, d: s.sala.receber_respostas(s.jogador.nome, d),
    protocolo.ENVIAR_VOTOS: lambda s, _, d: s.sala.receber_votos(s.jogador.nome, d),
    protocolo.PROXIMA_RODADA: lambda s, _, d: s.sala.proxima_rodada(s.jogador.nome, d),
}