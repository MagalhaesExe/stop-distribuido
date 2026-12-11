/*
 * Descrição: Lógica do cliente web do Stop Distribuído. Gerencia a conexão WebSocket,
 *            troca de mensagens JSON conforme docs/PROTOCOLO.md, cronômetros e
 *            atualização das telas (lobby, rodada, STOP, votação e placar).
 * Autor: Alex Magalhães e Henrique Bittencourt
 * Criação: 09/12/2026
 * Atualização: 11/12/2026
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

function enviar(type, data = {}) {
  ws.send(JSON.stringify({ type, data }));
}

const tratadores = {
  bem_vindo(data) {
    estado.eu = data.voce;
    estado.sala = data.sala;
    $("#nome-sala").textContent = data.sala;
    mostrarTela("tela-lobby");
  },

  sala_atualizada(data) {
    estado.dono = data.dono;
    $("#estado-sala").textContent = data.estado;
    renderizarJogadores(data.jogadores);
    atualizarLobby(data);
  },

  erro(data) {
    mostrarErro(`${data.mensagem} (${data.codigo})`);
  },

rodada_iniciada(data) {
    estado.mostrandoFim = false;
    esconderErro();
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
votacao_iniciada(data) {
    esconderErro();
    $("#progresso-votacao").hidden = true;
    $("#botao-votar").disabled = false;
    $("#botao-votar").textContent = "Enviar votos";
    renderizarVotacao(data.respostas, data.auto_invalidas);
    iniciarTimer("#tempo-votacao", data.prazo_s);
    mostrarTela("tela-votacao");
  },

  progresso(data) {
    if (data.fase === "votacao") {
      const el = $("#progresso-votacao");
      el.textContent = `Votos recebidos: ${data.concluidos} / ${data.total}`;
      el.hidden = false;
    }
  },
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

function $(seletor) {
  return document.querySelector(seletor);
}

function mostrarTela(id) {
  document.querySelectorAll(".tela").forEach((tela) => {
    tela.hidden = tela.id !== id;
  });
}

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

function definirStatus(texto) {
  $("#status-conexao").textContent = texto;
}

function mostrarErro(texto) {
  const caixa = $("#erro");
  caixa.textContent = texto;
  caixa.hidden = false;
}

function esconderErro() {
  $("#erro").hidden = true;
}

$("#form-rodada").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  $("#botao-stop").disabled = true;
  enviar("stop", { respostas: coletarRespostas() });
});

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

function coletarRespostas() {
  const respostas = {};
  document.querySelectorAll("#campos-categorias input").forEach((input) => {
    respostas[input.dataset.categoria] = input.value.trim();
  });
  return respostas;
}

function atualizarBotaoStop() {
  const inputs = [...document.querySelectorAll("#campos-categorias input")];
  const todosPreenchidos = inputs.length > 0 && inputs.every((i) => i.value.trim() !== "");
  $("#botao-stop").disabled = !todosPreenchidos;
}

function travarCamposRodada() {
  document.querySelectorAll("#campos-categorias input").forEach((input) => {
    input.disabled = true;
  });
  $("#botao-stop").disabled = true;
}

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

function pararTimer() {
  if (estado.timer !== null) {
    clearInterval(estado.timer);
    estado.timer = null;
  }
}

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

function coletarVotos() {
  const votos = {};
  document.querySelectorAll("#lista-votacao input[type=checkbox]").forEach((cb) => {
    const { jogador, categoria } = cb.dataset;
    if (!votos[jogador]) votos[jogador] = {};
    votos[jogador][categoria] = cb.checked;
  });
  return votos;
}

$("#botao-proxima-rodada").addEventListener("click", () => {
  esconderErro();
  $("#botao-proxima-rodada").disabled = true;
  enviar("proxima_rodada");
});

$("#botao-voltar-lobby").addEventListener("click", () => {
  estado.mostrandoFim = false;
  mostrarTela("tela-lobby");
});

function atualizarAcoesResultado(fim) {
  const souDono = estado.eu !== null && estado.eu === estado.dono;
  $("#botao-proxima-rodada").hidden = fim || !souDono;
  $("#botao-proxima-rodada").disabled = false;
  $("#aviso-proxima-rodada").hidden = fim || souDono;
  $("#botao-voltar-lobby").hidden = !fim;
}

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