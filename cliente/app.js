/*
 * Descrição: Lógica do cliente web do Stop Distribuído. Gerencia a conexão WebSocket,
 *            troca de mensagens JSON conforme docs/PROTOCOLO.md, cronômetros e
 *            atualização das telas (lobby, rodada, STOP, votação e placar).
 * Autor: Henrique Bittencourt
 * Criação: 09/12/2026
 * Atualização: 12/12/2026
 */
"use strict";

const estado = {
  eu: null,
  sala: null,
  dono: null,
  categorias: [],
  timer: null,
  mostrandoFim: false,
};

const protocoloWs = location.protocol === "https:" ? "wss" : "ws";
const ws = new WebSocket(`${protocoloWs}://${location.host}/ws`);

ws.addEventListener("open", () => {
  definirStatus("conectado");
  $("#botao-entrar").disabled = false;
});

ws.addEventListener("close", () => {
  definirStatus("desconectado");
  $("#botao-entrar").disabled = true;
  pararTimer();
  mostrarErro("Conexão com o servidor perdida. Recarregue a página.");
});

ws.addEventListener("message", (evento) => {
  const msg = JSON.parse(evento.data);
  const tratador = tratadores[msg.type];
  if (tratador) {
    tratador(msg.data);
  } else {
    console.warn("mensagem sem tratador:", msg.type, msg.data);
  }
});

/**
 * Envia uma mensagem no formato do protocolo JSON pelo WebSocket.
 * @param {string} type - Tipo da mensagem definida no protocolo.
 * @param {object} [data={}] - Dados associados à mensagem.
 * @returns {void}
 */
function enviar(type, data = {}) {
  ws.send(JSON.stringify({ type, data }));
}

const tratadores = {
  /**
   * Registra identificação do jogador e exibe a tela do lobby ao entrar na sala.
   * @param {{voce: string, sala: string, dono: string}} data - Dados de confirmação de entrada.
   * @returns {void}
   */
  bem_vindo(data) {
    estado.eu = data.voce;
    estado.sala = data.sala;
    $("#nome-sala").textContent = data.sala;
    mostrarTela("tela-lobby");
  },

  /**
   * Atualiza o dono, estado da sala, lista de jogadores e controles do lobby.
   * @param {{jogadores: string[], dono: string, estado: string}} data - Estado público da sala.
   * @returns {void}
   */
  sala_atualizada(data) {
    estado.dono = data.dono;
    $("#estado-sala").textContent = data.estado;
    renderizarJogadores(data.jogadores);
    atualizarLobby(data);
  },

  /**
   * Prepara e exibe o formulário da nova rodada com letra sorteada e cronômetro.
   * @param {{rodada: number, letra: string, categorias: string[], tempo_s: number}} data - Dados da rodada iniciada.
   * @returns {void}
   */
  rodada_iniciada(data) {
    esconderErro();
    estado.mostrandoFim = false;
    estado.categorias = data.categorias;
    $("#num-rodada").textContent = data.rodada;
    $("#letra-rodada").textContent = data.letra;
    $("#aviso-stop").hidden = true;
    renderizarCamposRodada(data.categorias);
    iniciarTimer("#tempo-rodada", data.tempo_s);
    mostrarTela("tela-rodada");
    const primeiro = $("#campos-categorias input");
    if (primeiro) primeiro.focus();
  },

  /**
   * Trava os campos da rodada, informa quem acionou o STOP e envia as respostas coletadas.
   * @param {{por: string|null, prazo_s: number}} data - Autor do STOP (ou null por tempo) e prazo de coleta.
   * @returns {void}
   */
  stop_acionado(data) {
    pararTimer();
    travarCamposRodada();
    const aviso = $("#aviso-stop");
    aviso.textContent = data.por
      ? `STOP acionado por ${data.por}! Coletando respostas (${data.prazo_s}s)...`
      : `Tempo esgotado! Coletando respostas (${data.prazo_s}s)...`;
    aviso.hidden = false;
    // reenvia mesmo pra quem deu STOP: o servidor ignora duplicata sem erro
    enviar("enviar_respostas", { respostas: coletarRespostas() });
  },

  /**
   * Monta a tela de votação com as respostas da rodada e inicia o prazo de votação.
   * @param {{respostas: object, auto_invalidas: object, prazo_s: number}} data - Respostas, inválidas automáticas e tempo.
   * @returns {void}
   */
  votacao_iniciada(data) {
    esconderErro();
    $("#progresso-votacao").hidden = true;
    $("#botao-votar").disabled = false;
    $("#botao-votar").textContent = "Enviar votos";
    renderizarVotacao(data.respostas, data.auto_invalidas);
    iniciarTimer("#tempo-votacao", data.prazo_s);
    mostrarTela("tela-votacao");
  },

  /**
   * Exibe o progresso de quantos jogadores já enviaram seus votos.
   * @param {{fase: string, concluidos: number, total: number}} data - Fase atual e contagem de envios.
   * @returns {void}
   */
  progresso(data) {
    if (data.fase === "votacao") {
      const el = $("#progresso-votacao");
      el.textContent = `Votos recebidos: ${data.concluidos} / ${data.total}`;
      el.hidden = false;
    }
  },

  /**
   * Exibe a pontuação obtida na rodada e o placar geral acumulado.
   * @param {{pontos: object, placar: object}} data - Pontos por jogador/categoria e placar geral.
   * @returns {void}
   */
  resultado_rodada(data) {
    pararTimer();
    esconderErro();
    estado.mostrandoFim = false;
    $("#titulo-resultado").textContent = "Resultado da rodada";
    $("#banner-vencedores").hidden = true;
    $("#bloco-pontos-rodada").hidden = false;
    renderizarTabelaRodada(data.pontos);
    renderizarPlacar(data.placar);
    atualizarAcoesResultado(false);
    mostrarTela("tela-resultado");
  },

  /**
   * Exibe o banner com o(s) vencedor(es), o placar final e libera o botão de voltar ao lobby.
   * @param {{placar: object, vencedores: string[]}} data - Placar final e lista de vencedores.
   * @returns {void}
   */
  partida_encerrada(data) {
    pararTimer();
    esconderErro();
    estado.mostrandoFim = true;
    $("#titulo-resultado").textContent = "Fim de partida!";
    const banner = $("#banner-vencedores");
    const plural = data.vencedores.length > 1;
    banner.textContent = plural
      ? `Empate! Vencedores: ${data.vencedores.join(", ")}`
      : `Vencedor: ${data.vencedores[0] || "-"}`;
    banner.hidden = false;
    renderizarPlacar(data.placar);
    atualizarAcoesResultado(true);
    mostrarTela("tela-resultado");
  },

  /**
   * Exibe na interface uma mensagem de erro enviada pelo servidor.
   * @param {{codigo: string, mensagem: string}} data - Código e descrição do erro.
   * @returns {void}
   */
  erro(data) {
    mostrarErro(`${data.mensagem} (${data.codigo})`);
  },
};

$("#form-entrada").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  enviar("entrar_sala", {
    nome: $("#campo-nome").value.trim(),
    sala: $("#campo-sala").value.trim(),
  });
});

$("#campo-modo").addEventListener("change", () => {
  const modo = $("#campo-modo").value;
  const campoLimite = $("#campo-limite");
  if (modo === "rodadas") {
    campoLimite.max = "22"; // letras não se repetem
    if (Number(campoLimite.value) > 22) campoLimite.value = "5";
  } else {
    campoLimite.removeAttribute("max");
    if (Number(campoLimite.value) < 10) campoLimite.value = "100";
  }
});

$("#form-config").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  const categorias = $("#campo-categorias").value
    .split("\n")
    .map((c) => c.trim())
    .filter(Boolean);
  enviar("iniciar_partida", {
    categorias,
    modo: $("#campo-modo").value,
    limite: Number.parseInt($("#campo-limite").value, 10),
  });
});

$("#form-rodada").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  $("#botao-stop").disabled = true;
  enviar("stop", { respostas: coletarRespostas() });
});

$("#form-votacao").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  enviar("enviar_votos", { votos: coletarVotos() });
  // trava a tela até o resultado chegar
  document.querySelectorAll("#lista-votacao input[type=checkbox]").forEach((cb) => {
    cb.disabled = true;
  });
  $("#botao-votar").disabled = true;
  $("#botao-votar").textContent = "Votos enviados, aguardando os outros...";
});

$("#botao-proxima-rodada").addEventListener("click", () => {
  esconderErro();
  $("#botao-proxima-rodada").disabled = true;
  enviar("proxima_rodada");
});

$("#botao-voltar-lobby").addEventListener("click", () => {
  estado.mostrandoFim = false;
  mostrarTela("tela-lobby");
});

/**
 * Seleciona o primeiro elemento do DOM correspondente ao seletor CSS.
 * @param {string} seletor - Seletor CSS do elemento.
 * @returns {Element|null} Elemento encontrado ou null.
 */
function $(seletor) {
  return document.querySelector(seletor);
}

/**
 * Exibe apenas a tela indicada e oculta todas as demais seções `.tela`.
 * @param {string} id - ID da seção a ser exibida.
 * @returns {void}
 */
function mostrarTela(id) {
  document.querySelectorAll(".tela").forEach((tela) => {
    tela.hidden = tela.id !== id;
  });
}

/**
 * Renderiza a lista de jogadores presentes na sala indicando dono e usuário atual.
 * @param {string[]} jogadores - Nomes dos jogadores conectados na sala.
 * @returns {void}
 */
function renderizarJogadores(jogadores) {
  const lista = $("#lista-jogadores");
  lista.replaceChildren();
  for (const nome of jogadores) {
    const item = document.createElement("li");
    item.textContent = nome;
    const marcas = [];
    if (nome === estado.dono) marcas.push("dono");
    if (nome === estado.eu) marcas.push("você");
    if (marcas.length) {
      const marcador = document.createElement("span");
      marcador.className = "marcador";
      marcador.textContent = ` (${marcas.join(", ")})`;
      item.append(marcador);
    }
    lista.append(item);
  }
}

/**
 * Atualiza a visibilidade do formulário do dono, botão de início e retorno ao lobby.
 * @param {{jogadores: string[], dono: string, estado: string}} data - Estado atual da sala.
 * @returns {void}
 */
function atualizarLobby(data) {
  const souDono = estado.eu !== null && estado.eu === data.dono;
  const aguardando = data.estado === "AGUARDANDO";
  $("#form-config").hidden = !(souDono && aguardando);
  $("#aviso-espera").hidden = !(!souDono && aguardando);

  const suficientes = data.jogadores.length >= 2;
  $("#botao-iniciar").disabled = !suficientes;
  $("#dica-jogadores").hidden = suficientes;

  if (data.estado === "RESULTADO" && !estado.mostrandoFim) {
    atualizarAcoesResultado(false);
  }

  // se a partida foi cancelada por falta de jogadores, volta pro lobby
  if (aguardando && estado.eu !== null && !estado.mostrandoFim) {
    pararTimer();
    mostrarTela("tela-lobby");
  }
}

/**
 * Gera os campos de entrada de texto para cada categoria da rodada atual.
 * @param {string[]} categorias - Lista de categorias configuradas para a partida.
 * @returns {void}
 */
function renderizarCamposRodada(categorias) {
  const container = $("#campos-categorias");
  container.replaceChildren();
  for (const cat of categorias) {
    const label = document.createElement("label");
    label.textContent = cat;
    const input = document.createElement("input");
    input.dataset.categoria = cat;
    input.maxLength = 50;
    input.autocomplete = "off";
    input.addEventListener("input", atualizarBotaoStop);
    label.append(input);
    container.append(label);
  }
  $("#botao-stop").disabled = true;
}

/**
 * Lê e devolve as respostas preenchidas pelo jogador em cada categoria da rodada.
 * @returns {Record<string, string>} Mapa de categoria para texto da resposta.
 */
function coletarRespostas() {
  const respostas = {};
  document.querySelectorAll("#campos-categorias input").forEach((input) => {
    respostas[input.dataset.categoria] = input.value.trim();
  });
  return respostas;
}

/**
 * Habilita o botão STOP somente quando todos os campos de categoria estiverem preenchidos.
 * @returns {void}
 */
function atualizarBotaoStop() {
  const inputs = [...document.querySelectorAll("#campos-categorias input")];
  const todosPreenchidos = inputs.length > 0 && inputs.every((i) => i.value.trim() !== "");
  $("#botao-stop").disabled = !todosPreenchidos;
}

/**
 * Desabilita todos os campos de texto da rodada e o botão STOP.
 * @returns {void}
 */
function travarCamposRodada() {
  document.querySelectorAll("#campos-categorias input").forEach((input) => {
    input.disabled = true;
  });
  $("#botao-stop").disabled = true;
}

/**
 * Monta os blocos de votação agrupados por categoria, marcando inválidas automáticas e próprias.
 * @param {Record<string, Record<string, string>>} respostas - Respostas de cada jogador por categoria.
 * @param {Record<string, string[]>} autoInvalidas - Categorias invalidadas automaticamente por jogador.
 * @returns {void}
 */
function renderizarVotacao(respostas, autoInvalidas) {
  const container = $("#lista-votacao");
  container.replaceChildren();
  const jogadores = Object.keys(respostas);

  for (const cat of estado.categorias) {
    const bloco = document.createElement("div");
    bloco.className = "bloco-categoria";
    const titulo = document.createElement("h3");
    titulo.textContent = cat;
    bloco.append(titulo);

    for (const jogador of jogadores) {
      const texto = respostas[jogador]?.[cat] || "";
      const invalidaAuto = (autoInvalidas[jogador] || []).includes(cat);
      const linha = document.createElement("div");
      linha.className = "item-voto";

      const info = document.createElement("span");
      const nome = document.createElement("strong");
      nome.textContent = `${jogador}: `;
      const valor = document.createElement("span");
      valor.textContent = texto || "(vazio)";
      if (invalidaAuto) valor.className = "resposta-invalida";
      info.append(nome, valor);
      linha.append(info);

      if (invalidaAuto) {
        const tag = document.createElement("span");
        tag.className = "tag-status";
        tag.textContent = "inválida (auto)";
        linha.append(tag);
      } else if (jogador === estado.eu) {
        const tag = document.createElement("span");
        tag.className = "tag-status";
        tag.textContent = "sua resposta";
        linha.append(tag);
      } else {
        const label = document.createElement("label");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = true; // padrão válida: jogador só desmarca o que discordar
        cb.dataset.jogador = jogador;
        cb.dataset.categoria = cat;
        label.append(cb, "Válida");
        linha.append(label);
      }

      bloco.append(linha);
    }

    container.append(bloco);
  }
}

/**
 * Coleta os votos marcados nas caixas de seleção da tela de votação.
 * @returns {Record<string, Record<string, boolean>>} Mapa de jogador -> categoria -> resposta válida.
 */
function coletarVotos() {
  const votos = {};
  document.querySelectorAll("#lista-votacao input[type=checkbox]").forEach((cb) => {
    const { jogador, categoria } = cb.dataset;
    if (!votos[jogador]) votos[jogador] = {};
    votos[jogador][categoria] = cb.checked;
  });
  return votos;
}

/**
 * Alterna os botões de ação na tela de resultado conforme seja fim de rodada ou de partida.
 * @param {boolean} fim - Indica se a partida terminou.
 * @returns {void}
 */
function atualizarAcoesResultado(fim) {
  const souDono = estado.eu !== null && estado.eu === estado.dono;
  $("#botao-proxima-rodada").hidden = fim || !souDono;
  $("#botao-proxima-rodada").disabled = false;
  $("#aviso-proxima-rodada").hidden = fim || souDono;
  $("#botao-voltar-lobby").hidden = !fim;
}

/**
 * Preenche a tabela de pontuação individual de cada jogador por categoria na rodada.
 * @param {Record<string, Record<string, number>>} pontos - Pontos por jogador e categoria.
 * @returns {void}
 */
function renderizarTabelaRodada(pontos) {
  const tabela = $("#tabela-rodada");
  tabela.replaceChildren();

  const thead = document.createElement("thead");
  const cab = document.createElement("tr");
  for (const col of ["Jogador", ...estado.categorias, "Total"]) {
    const th = document.createElement("th");
    th.textContent = col;
    cab.append(th);
  }
  thead.append(cab);
  tabela.append(thead);

  const tbody = document.createElement("tbody");
  for (const [jogador, porCat] of Object.entries(pontos)) {
    const tr = document.createElement("tr");
    const tdNome = document.createElement("td");
    tdNome.textContent = jogador;
    tr.append(tdNome);

    let soma = 0;
    for (const cat of estado.categorias) {
      const pts = porCat[cat] ?? 0;
      soma += pts;
      const td = document.createElement("td");
      td.textContent = pts;
      tr.append(td);
    }

    const tdTotal = document.createElement("td");
    tdTotal.innerHTML = `<strong>${soma}</strong>`;
    tr.append(tdTotal);
    tbody.append(tr);
  }
  tabela.append(tbody);
}

/**
 * Renderiza a tabela do placar geral ordenada da maior para a menor pontuação.
 * @param {Record<string, number>} placar - Pontuação total acumulada de cada jogador.
 * @returns {void}
 */
function renderizarPlacar(placar) {
  const tabela = $("#tabela-placar");
  tabela.replaceChildren();

  const thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>#</th><th>Jogador</th><th>Pontos</th></tr>";
  tabela.append(thead);

  const ordenado = Object.entries(placar).sort((a, b) => b[1] - a[1]);
  const tbody = document.createElement("tbody");
  ordenado.forEach(([jogador, pts], i) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${i + 1}º</td><td></td><td><strong>${pts}</strong></td>`;
    tr.children[1].textContent = jogador;
    tbody.append(tr);
  });
  tabela.append(tbody);
}

/**
 * Inicia uma contagem regressiva em segundos atualizando o elemento indicado.
 * @param {string} seletor - Seletor CSS do elemento que exibe o tempo.
 * @param {number} segundos - Quantidade inicial de segundos.
 * @returns {void}
 */
function iniciarTimer(seletor, segundos) {
  pararTimer();
  let restante = segundos;
  const el = $(seletor);
  el.textContent = restante;
  estado.timer = setInterval(() => {
    restante = Math.max(0, restante - 1);
    el.textContent = restante;
    if (restante === 0) pararTimer();
  }, 1000);
}

/**
 * Interrompe o cronômetro regressivo ativo, se existir.
 * @returns {void}
 */
function pararTimer() {
  if (estado.timer !== null) {
    clearInterval(estado.timer);
    estado.timer = null;
  }
}

/**
 * Atualiza o texto de status da conexão WebSocket no cabeçalho.
 * @param {string} texto - Estado da conexão (ex.: "conectado", "desconectado").
 * @returns {void}
 */
function definirStatus(texto) {
  $("#status-conexao").textContent = texto;
}

/**
 * Exibe a caixa de erro com a mensagem informada.
 * @param {string} texto - Mensagem de erro a apresentar ao usuário.
 * @returns {void}
 */
function mostrarErro(texto) {
  const caixa = $("#erro");
  caixa.textContent = texto;
  caixa.hidden = false;
}

/**
 * Oculta a caixa de mensagens de erro da interface.
 * @returns {void}
 */
function esconderErro() {
  $("#erro").hidden = true;
}