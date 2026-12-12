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
        """Envia uma mensagem textual pela conexão WebSocket do jogador.

        Parâmetros:
            texto (str): mensagem JSON serializada.
        Retorno:
            None.
        """
        await self.ws.send_str(texto)


EM_PARTIDA = (Estado.JOGANDO, Estado.COLETANDO, Estado.VOTANDO, Estado.RESULTADO)


def _validar_config(data: dict) -> tuple[list[str], str, int]:
    """Valida categorias, modo e limite recebidos em iniciar_partida.

    Parâmetros:
        data (dict): dicionário de configuração enviado pelo dono da sala.
    Retorno:
        tuple[list[str], str, int]: tupla (categorias, modo, limite) validada.
    """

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
        """Inicializa o estado da sala, placar e estruturas auxiliares de rodada.

        Parâmetros:
            nome (str): identificador único da sala.
        Retorno:
            None.
        """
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
        """Indica se não há nenhum jogador conectado na sala.

        Parâmetros:
            Nenhum.
        Retorno:
            bool: True se a sala estiver sem jogadores, False caso contrário.
        """
        return not self.jogadores

    def adicionar(self, jogador: Jogador) -> None:
        """Adiciona um jogador à sala em AGUARDANDO e define o primeiro como dono.

        Parâmetros:
            jogador (Jogador): jogador a ser incluído na sala.
        Retorno:
            None.
        """
        # síncrono de propósito: sem await entre checar o nome e incluir
        if self.estado != Estado.AGUARDANDO:
            raise ErroProtocolo(protocolo.PARTIDA_EM_ANDAMENTO, "a partida desta sala já começou")
        if jogador.nome in self.jogadores:
            raise ErroProtocolo(protocolo.NOME_EM_USO, f"já existe um jogador chamado {jogador.nome!r}")
        self.jogadores[jogador.nome] = jogador
        if self.dono is None:
            self.dono = jogador.nome

    async def remover(self, nome: str) -> None:
        """Trata saída ou queda de um jogador, atualizando dono, placar e fase atual.

        Parâmetros:
            nome (str): nome do jogador que desconectou.
        Retorno:
            None.
        """
        self.jogadores.pop(nome, None)
        if self.dono == nome:
            self.dono = next(iter(self.jogadores), None)
        if self.vazia:
            # a sala vai ser descartada: timer órfão não pode ficar rodando
            self._cancelar_prazo()
            return

        if self.estado in EM_PARTIDA:
            # quem saiu não pontua, não vota e não é mais esperado
            self.placar.pop(nome, None)
            self.respostas.pop(nome, None)
            self.votos.pop(nome, None)
            if len(self.jogadores) < config.MIN_JOGADORES:
                self._cancelar_prazo()
                self.estado = Estado.AGUARDANDO
                log.info("sala %s: partida cancelada, jogadores insuficientes", self.nome)
            elif self.estado == Estado.COLETANDO and self._todos_em(self.respostas):
                # era o último que faltava: não precisa esperar o prazo
                await self._iniciar_votacao()
                return
            elif self.estado == Estado.VOTANDO and self._todos_em(self.votos):
                await self._apurar()
                return
        await self.enviar_estado()

    def _todos_em(self, feitos: dict) -> bool:
        """Verifica se todos os jogadores ativos já constam no dicionário informado.

        Parâmetros:
            feitos (dict): registro de respostas ou votos recebidos por jogador.
        Retorno:
            bool: True se todos os jogadores da sala estiverem em `feitos`.
        """
        return all(j in feitos for j in self.jogadores)

    def estado_publico(self) -> dict:
        """Monta o dicionário público enviado na mensagem `sala_atualizada`.

        Parâmetros:
            Nenhum.
        Retorno:
            dict: dados contendo lista de jogadores, dono e estado atual.
        """
        return {"jogadores": list(self.jogadores), "dono": self.dono, "estado": self.estado.value}

    async def broadcast(self, tipo: str, data: dict | None = None) -> None:
        """Envia uma mensagem do protocolo para todos os jogadores da sala.

        Parâmetros:
            tipo (str): tipo da mensagem a transmitir.
            data (dict | None): payload da mensagem.
        Retorno:
            None.
        """
        texto = protocolo.montar(tipo, data)
        destinatarios = list(self.jogadores.values())  # cópia: a sala pode mudar durante os awaits
        resultados = await asyncio.gather(
            *(j.enviar(texto) for j in destinatarios), return_exceptions=True
        )
        for jogador, resultado in zip(destinatarios, resultados):
            if isinstance(resultado, Exception):
                log.warning("falha ao enviar %s para %s: %r", tipo, jogador.nome, resultado)

    async def enviar_estado(self) -> None:
        """Faz broadcast da mensagem `sala_atualizada` com o estado atual da sala.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
        await self.broadcast(protocolo.SALA_ATUALIZADA, self.estado_publico())

    def _exigir_dono(self, nome: str) -> None:
        """Valida se o jogador informado é o dono atual da sala.

        Parâmetros:
            nome (str): nome do jogador que solicitou a ação.
        Retorno:
            None (lança ErroProtocolo se não for o dono).
        """
        if nome != self.dono:
            raise ErroProtocolo(protocolo.NAO_E_DONO, "apenas o dono da sala pode fazer isso")

    def _exigir_estado(self, *estados: Estado) -> None:
        """Valida se o estado atual da sala está entre os estados permitidos.

        Parâmetros:
            *estados (Estado): estados válidos para a operação.
        Retorno:
            None (lança ErroProtocolo se o estado for inválido).
        """
        if self.estado not in estados:
            raise ErroProtocolo(
                protocolo.ESTADO_INVALIDO, f"mensagem não aceita no estado {self.estado.value}"
            )

    def _agendar(self, segundos: float, ao_esgotar) -> None:
        """Cancela o timer anterior e agenda uma nova tarefa de timeout para a fase atual.

        Parâmetros:
            segundos (float): tempo de espera em segundos.
            ao_esgotar (Callable): função sem argumentos que retorna a corrotina a executar.
        Retorno:
            None.
        """
        self._cancelar_prazo()
        self.prazo = asyncio.create_task(self._esperar(segundos, ao_esgotar))

    def _cancelar_prazo(self) -> None:
        """Cancela a tarefa de timeout ativa, se existir.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
        if self.prazo is not None:
            self.prazo.cancel()
            self.prazo = None

    async def _esperar(self, segundos: float, ao_esgotar) -> None:
        """Aguarda o prazo configurado e executa o callback de expiração.

        Parâmetros:
            segundos (float): duração do timeout em segundos.
            ao_esgotar (Callable): fábrica de corrotina chamada ao vencer o prazo.
        Retorno:
            None.
        """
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
        """Valida permissão e configuração do dono e inicia uma nova partida.

        Parâmetros:
            nome (str): nome do jogador que solicitou o início.
            data (dict): configuração de categorias, modo e limite.
        Retorno:
            None.
        """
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
        """Sorteia a próxima letra, agenda o timeout da rodada e notifica os jogadores.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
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
        """Aciona o STOP automático do servidor quando o tempo da rodada termina.

        Parâmetros:
            rodada (int): número da rodada associada ao timer disparado.
        Retorno:
            None.
        """
        # timer velho (de outra fase ou rodada) não pode dar STOP na rodada nova
        if self.estado != Estado.JOGANDO or self.rodada != rodada:
            return
        log.info("sala %s: tempo da rodada %d esgotado", self.nome, rodada)
        await self._acionar_stop(por=None)

    async def _acionar_stop(self, por: str | None) -> None:
        """Muda o estado para COLETANDO, inicia prazo de coleta e faz broadcast do STOP.

        Parâmetros:
            por (str | None): nome do jogador que deu STOP, ou None se foi por timeout.
        Retorno:
            None.
        """
        self.estado = Estado.COLETANDO
        rodada = self.rodada
        self._agendar(config.PRAZO_COLETA_S, lambda: self._coleta_esgotada(rodada))
        log.info("sala %s: STOP de %s na rodada %d", self.nome, por or "(tempo)", rodada)

        await self.broadcast(
            protocolo.STOP_ACIONADO, {"por": por, "prazo_s": config.PRAZO_COLETA_S}
        )
        await self.enviar_estado()

    async def _coleta_esgotada(self, rodada: int) -> None:
        """Avança para a votação quando o prazo de coleta de respostas vence.

        Parâmetros:
            rodada (int): número da rodada associada ao timer disparado.
        Retorno:
            None.
        """
        if self.estado != Estado.COLETANDO or self.rodada != rodada:
            return
        await self._iniciar_votacao()

    async def _iniciar_votacao(self) -> None:
        """Prepara respostas coletadas, identifica inválidas automáticas e abre a votação.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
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
        """Dispara a apuração dos votos quando o prazo de votação vence.

        Parâmetros:
            rodada (int): número da rodada associada ao timer disparado.
        Retorno:
            None.
        """
        if self.estado != Estado.VOTANDO or self.rodada != rodada:
            return
        log.info("sala %s: prazo da votação esgotado", self.nome)
        await self._apurar()

    async def _apurar(self) -> None:
        """Apura votos, calcula pontuação, atualiza placar e verifica término da partida.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
        invalidas = regras.apurar_votos(self.respostas, self.votos, self.automaticas)
        pontos = regras.calcular_pontos(self.respostas, invalidas, self.categorias)
        for jogador, por_categoria in pontos.items():
            self.placar[jogador] = self.placar.get(jogador, 0) + sum(por_categoria.values())
        self._cancelar_prazo()
        terminou = regras.partida_terminou(
            self.modo, self.limite, self.rodada, self.placar
        ) or len(self.letras_usadas) == len(config.LETRAS)
        # FIM já aqui, antes do await: se ficasse RESULTADO durante o broadcast,
        # um proxima_rodada do dono no meio abriria uma rodada numa partida que acabou
        self.estado = Estado.FIM if terminou else Estado.RESULTADO
        log.info("sala %s: resultado da rodada %d, placar %s", self.nome, self.rodada, self.placar)

        await self.broadcast(
            protocolo.RESULTADO_RODADA, {"pontos": pontos, "placar": dict(self.placar)}
        )
        if terminou:
            await self._encerrar_partida()
        else:
            await self.enviar_estado()

    def _ler_votos(self, nome: str, data: dict) -> dict[str, dict[str, bool]]:
        """Filtra e valida os votos enviados, removendo votos inválidos ou em si mesmo.

        Parâmetros:
            nome (str): nome do jogador votante.
            data (dict): payload recebido contendo o campo 'votos'.
        Retorno:
            dict[str, dict[str, bool]]: mapa validado de jogador -> categoria -> booleano.
        """
        bruto = data.get("votos")
        if not isinstance(bruto, dict):
            raise ErroProtocolo(protocolo.MENSAGEM_INVALIDA, "campo 'votos' obrigatório")
        return {
            jogador: {c: v for c, v in cats.items() if c in self.categorias and isinstance(v, bool)}
            for jogador, cats in bruto.items()
            if jogador in self.respostas and jogador != nome and isinstance(cats, dict)
        }

    def _ler_respostas(self, data: dict) -> dict[str, str]:
        """Normaliza e limita o tamanho das respostas apenas para as categorias da partida.

        Parâmetros:
            data (dict): payload recebido contendo o campo 'respostas'.
        Retorno:
            dict[str, str]: mapa de categoria -> resposta sanitizada.
        """
        bruto = data.get("respostas")
        if not isinstance(bruto, dict):
            raise ErroProtocolo(protocolo.MENSAGEM_INVALIDA, "campo 'respostas' obrigatório")
        # corta em vez de recusar: na coleta o cliente não tem como reenviar
        return {
            c: bruto[c].strip()[: config.TAM_MAX_RESPOSTA] if isinstance(bruto.get(c), str) else ""
            for c in self.categorias
        }

    async def _enviar_progresso(self, fase: str, feitos: dict) -> None:
        """Notifica a sala sobre quantos jogadores concluíram a fase atual.

        Parâmetros:
            fase (str): nome da fase ("coleta" ou "votacao").
            feitos (dict): registros já recebidos na fase.
        Retorno:
            None.
        """
        concluidos = sum(1 for j in self.jogadores if j in feitos)
        await self.broadcast(
            protocolo.PROGRESSO,
            {"fase": fase, "concluidos": concluidos, "total": len(self.jogadores)},
        )

    async def _encerrar_partida(self) -> None:
        """Envia o resultado final com os vencedores e retorna a sala para AGUARDANDO.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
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
        """Processa a mensagem `stop`, resolvendo a condição de corrida de forma atômica.

        Parâmetros:
            nome (str): nome do jogador que acionou STOP.
            data (dict): payload contendo as respostas do jogador.
        Retorno:
            None.
        """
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
        """Registra as respostas enviadas na coleta e avança para votação ao completar.

        Parâmetros:
            nome (str): nome do jogador remetente.
            data (dict): payload contendo o campo 'respostas'.
        Retorno:
            None.
        """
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
        if self._todos_em(self.respostas):
            await self._iniciar_votacao()
        else:
            await self._enviar_progresso("coleta", self.respostas)

    async def receber_votos(self, nome: str, data: dict) -> None:
        """Registra os votos de um jogador e apura a rodada quando todos votarem.

        Parâmetros:
            nome (str): nome do jogador votante.
            data (dict): payload contendo o campo 'votos'.
        Retorno:
            None.
        """
        if self.estado in (Estado.RESULTADO, Estado.FIM):
            # o prazo fechou enquanto o voto vinha: mesmo caso da resposta atrasada
            return
        self._exigir_estado(Estado.VOTANDO)
        if nome in self.votos:
            return
        self.votos[nome] = self._ler_votos(nome, data)
        # mesma regra da coleta: decide antes do await, senão apura duas vezes
        if self._todos_em(self.votos):
            await self._apurar()
        else:
            await self._enviar_progresso("votacao", self.votos)

    async def proxima_rodada(self, nome: str, data: dict) -> None:
        """Inicia a próxima rodada após a exibição do resultado (somente pelo dono).

        Parâmetros:
            nome (str): nome do jogador solicitante.
            data (dict): payload da mensagem (vazio).
        Retorno:
            None.
        """
        self._exigir_dono(nome)
        self._exigir_estado(Estado.RESULTADO)
        await self._iniciar_rodada()


class Salas:
    def __init__(self):
        """Inicializa o repositório em memória das salas ativas no servidor.

        Parâmetros:
            Nenhum.
        Retorno:
            None.
        """
        self._salas: dict[str, Sala] = {}

    def obter_ou_criar(self, nome: str) -> Sala:
        """Retorna a sala existente com o nome informado ou cria uma nova.

        Parâmetros:
            nome (str): nome identificador da sala.
        Retorno:
            Sala: instância da sala encontrada ou recém-criada.
        """
        if nome not in self._salas:
            self._salas[nome] = Sala(nome)
            log.info("sala criada: %s", nome)
        return self._salas[nome]

    def descartar_se_vazia(self, sala: Sala) -> None:
        """Remove a sala da memória caso não restem jogadores conectados nela.

        Parâmetros:
            sala (Sala): instância da sala a ser verificada.
        Retorno:
            None.
        """
        if sala.vazia and self._salas.get(sala.nome) is sala:
            del self._salas[sala.nome]
            log.info("sala removida: %s", sala.nome)

    def __len__(self) -> int:
        """Retorna a quantidade de salas ativas atualmente no servidor.

        Parâmetros:
            Nenhum.
        Retorno:
            int: número total de salas em memória.
        """
        return len(self._salas)