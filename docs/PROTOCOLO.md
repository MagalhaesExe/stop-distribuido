# Especificação do Protocolo: Stop Distribuído

Versão 1.2 (09/12/2026)

Este documento define **como** clientes (navegadores) e servidor se comunicam:
transporte, formato das mensagens, vocabulário, máquina de estados da sala,
regras do jogo e tratamento de falhas.

---

## 1. Transporte

| Item | Valor |
|---|---|
| Protocolo | WebSocket (RFC 6455) sobre TCP |
| Endpoint | `ws://<host>:8080/ws` |
| Página do jogo | `http://<host>:8080/` (servida pelo mesmo processo) |
| Codificação | Texto UTF-8, um objeto JSON por *frame* |

Cada jogador mantém **uma conexão WebSocket persistente** com o servidor durante
toda a partida. O canal é *full-duplex*: o servidor envia eventos (ex.: STOP)
a qualquer momento, sem que o cliente precise perguntar.

---

## 2. Formato das mensagens (envelope)

Toda mensagem, em qualquer direção, segue o envelope:

```json
{ "type": "<nome_da_mensagem>", "data": { ... } }
```

- `type` (string, obrigatório): identifica a mensagem (ver seção 3).
- `data` (objeto, obrigatório, pode ser `{}`): conteúdo específico da mensagem.

Mensagens que não seguem o envelope, ou com `type` desconhecido, são respondidas
com `erro` (código `MENSAGEM_INVALIDA`) e **não alteram o estado** da sala.

---

## 3. Vocabulário

### 3.1 Cliente → Servidor

| `type` | `data` | Estado válido | Quem pode |
|---|---|---|---|
| `entrar_sala` | `{ "nome": str, "sala": str }` | (antes de entrar) / `AGUARDANDO` | qualquer um |
| `iniciar_partida` | `{ "categorias": [str], "modo": "rodadas" \| "pontos", "limite": int }` | `AGUARDANDO` | dono |
| `stop` | `{ "respostas": {categoria: str} }` | `JOGANDO` | jogador com **todas** as categorias preenchidas |
| `enviar_respostas` | `{ "respostas": {categoria: str} }` | `COLETANDO` | qualquer jogador (uma vez) |
| `enviar_votos` | `{ "votos": {jogador: {categoria: bool}} }` | `VOTANDO` | qualquer jogador (uma vez) |
| `proxima_rodada` | `{}` | `RESULTADO` | dono |

**Observações**
- `entrar_sala`: se a sala não existe, ela é **criada** e quem entrou vira o **dono**.
- `iniciar_partida`: `modo = "rodadas"` encerra após `limite` rodadas;
  `modo = "pontos"` encerra quando alguém atinge `limite` pontos.
  As categorias são livres (mínimo 3, máximo 10, até 30 caracteres cada, sem
  repetidas ignorando maiúsculas e acentos). No modo `"rodadas"`, `limite` vai
  de 1 a 22, pois as letras não se repetem (ver 6.7).
- `enviar_votos`: `true` = resposta válida, `false` = inválida. O jogador
  **não vota nas próprias respostas**. Votos omitidos contam como `true`.

### 3.2 Servidor → Cliente

| `type` | `data` | Destino |
|---|---|---|
| `bem_vindo` | `{ "voce": str, "sala": str, "dono": str }` | quem entrou |
| `sala_atualizada` | `{ "jogadores": [str], "dono": str, "estado": str }` | broadcast |
| `rodada_iniciada` | `{ "rodada": int, "letra": str, "categorias": [str], "tempo_s": int }` | broadcast |
| `stop_acionado` | `{ "por": str \| null, "prazo_s": int }` | broadcast |
| `votacao_iniciada` | `{ "respostas": {jogador: {categoria: str}}, "auto_invalidas": {jogador: [categoria]}, "prazo_s": int }` | broadcast |
| `progresso` | `{ "fase": "coleta" \| "votacao", "concluidos": int, "total": int }` | broadcast |
| `resultado_rodada` | `{ "pontos": {jogador: {categoria: int}}, "placar": {jogador: int} }` | broadcast |
| `partida_encerrada` | `{ "placar": {jogador: int}, "vencedores": [str] }` | broadcast |
| `erro` | `{ "codigo": str, "mensagem": str }` | quem causou |

`stop_acionado.por = null` indica que o **tempo da rodada esgotou** (STOP do servidor).

### 3.3 Códigos de erro

| Código | Situação |
|---|---|
| `MENSAGEM_INVALIDA` | JSON malformado, envelope incorreto ou `type` desconhecido |
| `NOME_EM_USO` | Já existe jogador com esse nome na sala |
| `PARTIDA_EM_ANDAMENTO` | Tentou entrar em sala fora do estado `AGUARDANDO` |
| `NAO_E_DONO` | Ação exclusiva do dono |
| `ESTADO_INVALIDO` | Mensagem não aceita no estado atual da sala |
| `STOP_INCOMPLETO` | STOP com alguma categoria vazia |
| `CONFIG_INVALIDA` | Categorias/modo/limite fora das regras |
| `JOGADORES_INSUFICIENTES` | Iniciar partida com menos de 2 jogadores |

---

## 4. Máquina de estados da sala

Cada sala no servidor está sempre em **exatamente um** estado. Uma mensagem só é
aceita se fizer sentido no estado atual; caso contrário recebe `ESTADO_INVALIDO`
(exceções: o STOP concorrente, ver 6.1, e o `enviar_respostas` repetido ou
atrasado, ver 6.2).

```mermaid
stateDiagram-v2
    [*] --> AGUARDANDO: primeiro jogador entra (vira dono)
    AGUARDANDO --> JOGANDO: iniciar_partida (dono, >= 2 jogadores)
    JOGANDO --> COLETANDO: stop válido OU tempo da rodada esgotado
    COLETANDO --> VOTANDO: todos enviaram OU prazo de coleta (3s)
    VOTANDO --> RESULTADO: todos votaram OU prazo de votação
    RESULTADO --> JOGANDO: proxima_rodada (dono)
    RESULTADO --> FIM: condição de término atingida
    FIM --> AGUARDANDO: automático (nova partida)
    JOGANDO --> AGUARDANDO: jogadores < 2
    COLETANDO --> AGUARDANDO: jogadores < 2
    VOTANDO --> AGUARDANDO: jogadores < 2
```

| Estado | Significado |
|---|---|
| `AGUARDANDO` | Lobby: jogadores entrando; dono configura e inicia |
| `JOGANDO` | Letra sorteada, jogadores preenchendo as categorias |
| `COLETANDO` | Alguém deu STOP; servidor recolhe as respostas de todos |
| `VOTANDO` | Jogadores validam as respostas uns dos outros |
| `RESULTADO` | Pontos da rodada exibidos; aguardando o dono |
| `FIM` | Partida encerrada; placar final enviado |

---

## 5. Fluxo de uma rodada

```mermaid
sequenceDiagram
    participant A as Ana (dono)
    participant S as Servidor
    participant B as Bruno

    A->>S: iniciar_partida {categorias, modo, limite}
    S-->>A: rodada_iniciada {letra: "M", ...}
    S-->>B: rodada_iniciada {letra: "M", ...}

    A->>S: stop {respostas}
    B->>S: stop {respostas}
    Note over S: STOP da Ana chegou primeiro → estado vira COLETANDO.<br/>STOP do Bruno é tratado como envio de respostas.
    S-->>A: stop_acionado {por: "Ana", prazo_s: 3}
    S-->>B: stop_acionado {por: "Ana", prazo_s: 3}
    B->>S: enviar_respostas {respostas}

    S-->>A: votacao_iniciada {respostas de todos}
    S-->>B: votacao_iniciada {respostas de todos}
    A->>S: enviar_votos {votos}
    B->>S: enviar_votos {votos}

    S-->>A: resultado_rodada {pontos, placar}
    S-->>B: resultado_rodada {pontos, placar}
```

---

## 6. Regras

### 6.1 STOP
- Só é aceito em `JOGANDO` e **somente se todas as categorias estiverem
  preenchidas** (texto não vazio após remover espaços). Caso contrário: `STOP_INCOMPLETO`.
  O cliente também desabilita o botão enquanto houver campo vazio, mas a
  **validação oficial é sempre do servidor**.
- **Concorrência:** o servidor processa mensagens em ordem de chegada (event loop
  único). O **primeiro** STOP válido muda o estado para `COLETANDO`; STOPs que
  chegarem depois são tratados como `enviar_respostas` (as respostas não se perdem).
- As respostas de quem deu STOP são registradas junto com o próprio STOP.
- Se o tempo da rodada (padrão **120s**) esgotar, o servidor aciona o STOP com `por: null`.

### 6.2 Coleta
- Ao receber `stop_acionado`, o cliente **trava os campos e envia
  automaticamente** `enviar_respostas`.
- Prazo de coleta: **3 segundos**. Quem não enviar no prazo fica com respostas vazias.
- Vale a **primeira** resposta de cada jogador. `enviar_respostas` repetido (ex.: de
  quem deu STOP) ou que chega com a coleta já encerrada (`VOTANDO`/`RESULTADO`) é
  **ignorado sem erro**: o reenvio automático torna isso comum.
- Respostas são cortadas em 50 caracteres; categorias que não são da partida são descartadas.
- A coleta termina quando **todos enviaram** ou quando o prazo vence, o que vier primeiro.

### 6.3 Validação automática (antes da votação)
Uma resposta é **automaticamente inválida** (não vai à votação) se:
- estiver vazia; ou
- não começar com a letra da rodada (comparação sem acento e sem diferenciar maiúsculas).

### 6.4 Votação (maioria simples)
- Cada jogador vota nas respostas **dos outros** (não nas próprias).
- Para cada resposta: é **inválida** se `votos_invalida > votos_valida`.
  **Empate conta como válida** (benefício da dúvida).
- Votos não enviados (ou jogador que não votou no prazo) contam como **válida**.
- Prazo de votação: padrão **45 segundos**.
- A votação termina quando **todos votaram** ou quando o prazo vence. Como na coleta,
  `enviar_votos` repetido ou atrasado é **ignorado sem erro**.

### 6.5 Pontuação (regra clássica)
Para cada categoria, considerando apenas respostas válidas, normalizadas
(minúsculas, sem acentos, sem espaços nas pontas):

| Situação | Pontos |
|---|---|
| Resposta válida e **única** entre os jogadores | 10 |
| Resposta válida **repetida** (outro jogador deu a mesma) | 5 |
| Vazia ou inválida | 0 |

### 6.6 Término da partida (configurado pelo dono)
- `modo = "rodadas"`: termina após `limite` rodadas.
- `modo = "pontos"`: termina ao final da rodada em que alguém atingir `limite` pontos,
  ou quando as 22 letras acabarem.
- Vencedores: maior placar (empate → todos os empatados vencem).
- Na última rodada o servidor envia `resultado_rodada` e, logo depois, `partida_encerrada`;
  a sala volta sozinha para `AGUARDANDO` e o dono pode iniciar outra partida.

### 6.7 Letras
Sorteadas **sem repetição** dentro da partida, excluindo `K, W, X, Y`.

---

## 7. Falhas e desconexões

| Situação | Comportamento do servidor |
|---|---|
| Jogador desconecta em `AGUARDANDO` | Removido; `sala_atualizada` em broadcast |
| Jogador desconecta durante a partida | Removido; sai do placar e deixa de ser esperado na coleta/votação (se era o último que faltava, a fase avança na hora) |
| **Dono** desconecta | Próximo jogador (ordem de entrada) vira dono; `sala_atualizada` |
| Restam menos de 2 jogadores em jogo | Partida cancelada, sala volta para `AGUARDANDO` |
| Sala fica vazia | Sala é removida da memória |
| Cliente não responde a coleta/votação | Prazo (timeout) vence e a sala segue com quem respondeu |
