# Stop Distribuído

Jogo **Stop / Adedonha** multiplayer em tempo real no navegador, desenvolvido para a disciplina de **Sistemas Distribuídos** (UTFPR).

Múltiplos jogadores entram em salas virtuais via **WebSocket**, recebem a mesma letra sorteada, preenchem as categorias e disputam quem aciona o **"STOP!"** primeiro. Em seguida, o servidor recolhe as respostas e coordena uma votação colaborativa por maioria simples para validar e pontuar cada jogada.

## Principais características

* **Comunicação em tempo real:** protocolo próprio em JSON sobre WebSocket (`ws://<host>:8080/ws`).
* **Concorrência:** múltiplas salas simultâneas gerenciadas pelo *event loop* do `asyncio`, tratando cliques simultâneos no `STOP!` de forma atômica.
* **Colaboração:** votação entre os jogadores da sala para validar respostas (maioria simples).
* **Tolerância a falhas:** timeouts por fase (rodada, coleta e votação), detecção de queda via *heartbeat* e transferência automática do dono da sala.

## Tecnologias

* **Servidor:** Python 3.12 + `aiohttp`
* **Cliente:** HTML, CSS e JavaScript puro
* **Container:** Docker e Docker Compose

## Como executar

### Com Docker

```bash
docker compose up --build
```

Acesse **`http://localhost:8080`** no navegador.

### Localmente com Python

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m servidor.main
```

Para rodar os testes automatizados:

```bash
.venv/bin/python -m unittest discover testes -v
```

## Documentação adicional

* Especificação completa do protocolo e diagramas: [`docs/PROTOCOLO.md`](docs/PROTOCOLO.md)