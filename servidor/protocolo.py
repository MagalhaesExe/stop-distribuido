"""envelope e vocabulário das mensagens (seções 2 e 3 do docs/PROTOCOLO.md).

toda mensagem é um JSON {"type": str, "data": objeto}. essa camada não sabe
nada de sala nem de regra: só converte texto <-> (tipo, dados) e define os
nomes usados no resto do código.
"""

import json

# cliente -> servidor
ENTRAR_SALA = "entrar_sala"
INICIAR_PARTIDA = "iniciar_partida"
STOP = "stop"
ENVIAR_RESPOSTAS = "enviar_respostas"
ENVIAR_VOTOS = "enviar_votos"
PROXIMA_RODADA = "proxima_rodada"

# servidor -> cliente
BEM_VINDO = "bem_vindo"
SALA_ATUALIZADA = "sala_atualizada"
RODADA_INICIADA = "rodada_iniciada"
STOP_ACIONADO = "stop_acionado"
VOTACAO_INICIADA = "votacao_iniciada"
PROGRESSO = "progresso"
RESULTADO_RODADA = "resultado_rodada"
PARTIDA_ENCERRADA = "partida_encerrada"
ERRO = "erro"

# códigos de erro
MENSAGEM_INVALIDA = "MENSAGEM_INVALIDA"
NOME_EM_USO = "NOME_EM_USO"
PARTIDA_EM_ANDAMENTO = "PARTIDA_EM_ANDAMENTO"
NAO_E_DONO = "NAO_E_DONO"
ESTADO_INVALIDO = "ESTADO_INVALIDO"
STOP_INCOMPLETO = "STOP_INCOMPLETO"
CONFIG_INVALIDA = "CONFIG_INVALIDA"
JOGADORES_INSUFICIENTES = "JOGADORES_INSUFICIENTES"


class ErroProtocolo(Exception):
    def __init__(self, codigo: str, mensagem: str):
        """Inicializa uma exceção de erro previsto pelo protocolo.

        Parâmetros:
            codigo (str): código padronizado do erro (ex.: NOME_EM_USO).
            mensagem (str): descrição legível do motivo do erro.
        Retorno:
            None.
        """
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem


def montar(tipo: str, data: dict | None = None) -> str:
    """Serializa uma mensagem do protocolo no envelope JSON.

    Parâmetros:
        tipo (str): nome do tipo da mensagem.
        data (dict | None): conteúdo da mensagem (padrão: dicionário vazio).
    Retorno:
        str: string JSON pronta para envio via WebSocket.
    """
    return json.dumps({"type": tipo, "data": data or {}}, ensure_ascii=False)


def montar_erro(erro: ErroProtocolo) -> str:
    """Converte uma instância de ErroProtocolo em mensagem JSON de erro.

    Parâmetros:
        erro (ErroProtocolo): exceção contendo código e mensagem.
    Retorno:
        str: string JSON do tipo "erro".
    """
    return montar(ERRO, {"codigo": erro.codigo, "mensagem": erro.mensagem})


def interpretar(texto: str) -> tuple[str, dict]:
    """Valida e desserializa um texto JSON recebido no envelope do protocolo.

    Parâmetros:
        texto (str): frame textual recebido pelo WebSocket.
    Retorno:
        tuple[str, dict]: par (tipo, dados) extraído da mensagem.
    """
    try:
        msg = json.loads(texto)
    except json.JSONDecodeError:
        raise ErroProtocolo(MENSAGEM_INVALIDA, "JSON malformado") from None
    if (
        not isinstance(msg, dict)
        or not isinstance(msg.get("type"), str)
        or not isinstance(msg.get("data"), dict)
    ):
        raise ErroProtocolo(MENSAGEM_INVALIDA, 'esperado {"type": str, "data": objeto}')
    return msg["type"], msg["data"]