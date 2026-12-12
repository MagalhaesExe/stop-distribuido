"""ponto de entrada: sobe o servidor HTTP + WebSocket (porta 8080 por padrão).

uso, na raiz do projeto:
    python -m servidor.main

rotas:
    GET /          página do jogo (cliente/index.html)
    GET /static/*  arquivos do cliente (CSS, JS)
    GET /ws        endpoint WebSocket do protocolo
"""

import logging
from pathlib import Path

from aiohttp import web

from . import config
from .conexao import CHAVE_SALAS, tratar_websocket
from .sala import Salas

PASTA_CLIENTE = Path(__file__).resolve().parent.parent / "cliente"


async def pagina_inicial(request: web.Request) -> web.FileResponse:
    """Serve o arquivo HTML principal do cliente web.

    Parâmetros:
        request (web.Request): requisição HTTP recebida pelo aiohttp.
    Retorno:
        web.FileResponse: resposta contendo o arquivo cliente/index.html.
    """
    return web.FileResponse(PASTA_CLIENTE / "index.html")


def criar_app() -> web.Application:
    """Cria e configura a aplicação aiohttp com rotas HTTP, estáticos e WebSocket.

    Parâmetros:
        Nenhum.
    Retorno:
        web.Application: instância configurada da aplicação pronta para execução.
    """
    app = web.Application()
    app[CHAVE_SALAS] = Salas()
    app.router.add_get("/", pagina_inicial)
    app.router.add_get("/ws", tratar_websocket)
    app.router.add_static("/static", PASTA_CLIENTE)
    return app


def main() -> None:
    """Inicializa o sistema de logs e sobe o servidor no host e porta configurados.

    Parâmetros:
        Nenhum.
    Retorno:
        None.
    """
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    web.run_app(criar_app(), host=config.HOST, port=config.PORTA)


if __name__ == "__main__":
    main()