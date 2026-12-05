(() => {
  'use strict';

  const CFG = window.APP_CONFIG;
  const types = Object.fromEntries(CFG.types.map(t => [t.key, t]));
  const vocab = CFG.vocab; // ADR-010: rótulos vêm dos vocabulários do G1

  // ---------- Utilitários ----------
  const $ = (sel) => document.querySelector(sel);
  const escapeHtml = (v) => String(v ?? '').replace(/[&<>"']/g, ch => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
  ));
  const norm = (s) => String(s ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const uuid = () => (crypto.randomUUID ? crypto.randomUUID()
    : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    }));
  const rotulo = (nome, codigo) => {
    const t = (vocab[nome] || []).find(x => x.codigo === codigo);
    return t ? t.rotulo : (codigo ?? '');
  };

  // ---------- Log / toast / abas ----------
  const logBox = $('#logConsole');
  function logEvent(msg, type = 'event') {
    const time = new Date().toLocaleTimeString('pt-BR');
    const line = document.createElement('div');
    line.className = 'log-line';
    line.innerHTML = `<span class="log-time">[${time}]</span> <span class="log-${type}">${escapeHtml(msg)}</span>`;
    logBox.appendChild(line);
    logBox.scrollTop = logBox.scrollHeight;
  }
  $('#btnClearLog').addEventListener('click', () => { logBox.innerHTML = ''; });

  const toast = bootstrap.Toast.getOrCreateInstance($('#appToast'), { delay: 5000 });
  function showToast(msg) { $('#appToastBody').textContent = msg; toast.show(); }
  const showTab = (id) => bootstrap.Tab.getOrCreateInstance($(id)).show();

  // ---------- Cliente das APIs (via proxy PHP) ----------
  async function api(method, path, { body, headers = {}, tag } = {}) {
    const rid = 'g5-' + uuid().slice(0, 8);
    const t0 = performance.now();
    let res;
    try {
      res = await fetch(path, {
        method,
        headers: { 'X-Request-Id': rid, Accept: 'application/json', ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch (e) {
      logEvent(`[${method} ${tag || path}] falha de rede`, 'err');
      throw Object.assign(new Error('rede'), { status: 0 });
    }
    const ms = Math.round(performance.now() - t0);
    let data = null;
    try { data = await res.json(); } catch { /* corpo vazio */ }
    logEvent(`[${method} ${tag || path}] ${res.status} (${ms} ms) ${rid}`, res.ok ? (method === 'GET' ? 'get' : 'post') : 'err');
    if (!res.ok) throw Object.assign(new Error('http'), { status: res.status, data });
    return { data, headers: res.headers };
  }

  // ---------- Saúde dos serviços ----------
  async function refreshHealth() {
    try {
      const r = await fetch('/api/saude');
      const s = await r.json();
      document.querySelectorAll('.svc-pill').forEach(el => {
        const info = s[el.dataset.svc];
        el.classList.toggle('ok', !!(info && info.ok));
        el.classList.toggle('down', !(info && info.ok));
        el.title = info ? `${info.nome}: ${info.ok ? 'online' : 'fora do ar'} (${info.detalhe})` : '';
      });
    } catch { document.querySelectorAll('.svc-pill').forEach(el => el.classList.add('down')); }
  }

  // ---------- Mapa ----------
  const map = L.map('map').setView(CFG.map.center, CFG.map.zoom);
  // Mapas-base sem chave de API. O primeiro é o padrão; o controle no canto troca entre eles.
  const bases = {
    'Ruas (OpenStreetMap)': L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; Colaboradores do OpenStreetMap | PPGCA Mackenzie', maxZoom: 19,
    }),
    'Claro (CARTO)': L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO | PPGCA Mackenzie', maxZoom: 20,
    }),
    'Satélite (Esri)': L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      attribution: 'Tiles &copy; Esri | PPGCA Mackenzie', maxZoom: 19,
    }),
  };
  const baseNames = Object.keys(bases);
  let baseIdx = 0;
  bases[baseNames[0]].addTo(map);
  L.control.layers(bases, null, { position: 'topright', collapsed: true }).addTo(map);

  // Se o mapa-base atual falhar (bloqueio, offline), passa para o próximo uma única vez por camada.
  baseNames.forEach((name, i) => {
    let falhas = 0;
    bases[name].on('tileerror', () => {
      if (++falhas === 6 && map.hasLayer(bases[name]) && i === baseIdx && baseIdx < baseNames.length - 1) {
        logEvent(`[Mapa] "${name}" não carregou; trocando para "${baseNames[i + 1]}"`, 'err');
        map.removeLayer(bases[name]);
        baseIdx = i + 1;
        bases[baseNames[baseIdx]].addTo(map);
      }
    });
    bases[name].on('add', () => { baseIdx = i; });
  });
  window.addEventListener('resize', () => map.invalidateSize());

  const catalogLayerGroup = L.layerGroup().addTo(map);
  const pendingLayerGroup = L.layerGroup().addTo(map);
  const layerById = new Map();
  const colorOf = (tipo) => (types[tipo] ? types[tipo].color : '#6B6B72');

  // ---------- Catálogo (G4) ----------
  let features = [];
  let offline = false;

  const enderecoTxt = (e) => e ? [e.logradouro, e.numero].filter(Boolean).join(', ') : '';

  function searchableText(p) {
    return [p.nome, p.homenageado, ...(p.unidadesOcupantes || []), p.endereco && p.endereco.logradouro].filter(Boolean).map(norm).join(' ');
  }

  async function loadCatalog() {
    const q = $('#searchInput').value.trim();
    const useServerSearch = q.length >= 2;
    try {
      const all = [];
      let offset = 0, total = Infinity;
      while (offset < total && offset < 1000) {
        const qs = new URLSearchParams({ limite: '100', deslocamento: String(offset) });
        if (useServerSearch) qs.set('q', q);
        const { data } = await api('GET', `/api/catalogo/v1/objetos?${qs}`, { tag: `/v1/objetos?${qs}` });
        all.push(...data.features);
        total = data.paginacao.total;
        offset += data.paginacao.limite;
        if (!data.features.length) break;
      }
      features = all;
      setOffline(false);
    } catch (e) {
      const termos = norm(q).split(/\s+/).filter(Boolean);
      features = CFG.fallback.features.filter(f => {
        const txt = searchableText(f.properties);
        return termos.every(t => txt.includes(t));
      });
      setOffline(true);
    }
    render();
  }

  function setOffline(v) {
    if (v && !offline) logEvent('[G4] indisponível: exibindo dados de exemplo do campus', 'err');
    if (!v && offline) logEvent('[G4] catálogo restabelecido', 'event');
    offline = v;
    $('#offlineNotice').classList.toggle('d-none', !v);
  }

  // ---------- Filtros ----------
  function getFiltered() {
    const active = new Set(Array.from(document.querySelectorAll('.cat-filter:checked')).map(cb => cb.value));
    const uso = $('#filterUso').value;
    const sit = $('#filterSituacao').value;
    return features.filter(f => {
      const p = f.properties;
      if (!active.has(p.tipo)) return false;
      if (p.tipo === 'Edificacao') {
        if (uso && p.categoriaUso !== uso) return false;
        if (sit && p.situacao !== sit) return false;
      }
      return true;
    });
  }

  // ---------- Renderização ----------
  function popupRows(p) {
    const rows = [['Tipo', types[p.tipo] ? types[p.tipo].singular : p.tipo]];
    if (p.tipo === 'Edificacao') {
      rows.push(['Nº no mapa', p.numeroMapa], ['Uso', rotulo('categoriaUso', p.categoriaUso)],
        ['Situação', rotulo('situacao', p.situacao)], ['Localização', p.localizacao === 'externa' ? 'Externa ao perímetro' : 'Interna ao perímetro']);
      if (p.homenageado) rows.push(['Homenageado', p.homenageado]);
      if (p.unidadesOcupantes && p.unidadesOcupantes.length) rows.push(['Unidades', p.unidadesOcupantes.join(', ')]);
      if (p.pavimentos && p.pavimentos.length) rows.push(['Pavimentos', p.pavimentos.length]);
    } else if (p.tipo === 'Via') {
      rows.push(['Classe', rotulo('classeVia', p.classe)]);
      if (p.revestimento) rows.push(['Revestimento', rotulo('revestimento', p.revestimento)]);
    } else if (p.tipo === 'AreaVerde') {
      rows.push(['Cobertura', rotulo('coberturaVegetal', p.cobertura)]);
    } else if (p.tipo === 'PontoDeInteresse') {
      rows.push(['Categoria', rotulo('categoriaPontoDeInteresse', p.categoria)]);
      if (p.numeroPortaria) rows.push(['Portaria nº', p.numeroPortaria]);
    }
    if (enderecoTxt(p.endereco)) rows.push(['Endereço', enderecoTxt(p.endereco)]);
    if (p.metadados && p.metadados.versao) rows.push(['Versão', p.metadados.versao]);
    return rows;
  }

  function popupHtml(f) {
    const p = f.properties;
    return `
      <div class="popup-title">${escapeHtml(p.nome)}</div>
      <div class="popup-id">${escapeHtml(f.id)}</div>
      <table class="popup-table">
        ${popupRows(p).map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td>${escapeHtml(v)}</td></tr>`).join('')}
      </table>`;
  }

  function styleOf(f) {
    const c = colorOf(f.properties.tipo);
    if (f.properties.tipo === 'Via') return { color: c, weight: 5, opacity: 0.85 };
    return { color: c, weight: 2, fillColor: c, fillOpacity: 0.4 };
  }

  function render() {
    catalogLayerGroup.clearLayers();
    layerById.clear();
    const filtered = getFiltered();

    L.geoJSON(filtered, {
      style: styleOf,
      pointToLayer: (f, latlng) => L.circleMarker(latlng, {
        radius: 9, color: '#fff', weight: 2, fillColor: colorOf(f.properties.tipo), fillOpacity: 0.95,
      }),
      onEachFeature: (f, layer) => {
        layer.bindPopup(() => popupHtml(f));
        layer.bindTooltip(escapeHtml(f.properties.nome), { sticky: true });
        layerById.set(f.id, layer);
      },
    }).addTo(catalogLayerGroup);

    renderList(filtered);
    renderCounters();
  }

  function renderList(items) {
    const list = $('#objectList');
    list.innerHTML = '';
    items.forEach(f => {
      const p = f.properties;
      const t = types[p.tipo];
      const detalhe = p.tipo === 'Edificacao' ? `Nº ${p.numeroMapa} · ${rotulo('categoriaUso', p.categoriaUso)}`
        : p.tipo === 'Via' ? rotulo('classeVia', p.classe)
          : p.tipo === 'AreaVerde' ? rotulo('coberturaVegetal', p.cobertura)
            : rotulo('categoriaPontoDeInteresse', p.categoria);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'list-group-item list-group-item-action';
      btn.style.setProperty('--item-color', colorOf(p.tipo));
      btn.innerHTML = `
        <i class="bi ${t ? t.icon : 'bi-geo'} item-icon"></i>
        <span class="flex-grow-1">
          <span class="item-title d-block">${escapeHtml(p.nome)}</span>
          <span class="item-meta">${escapeHtml(t ? t.singular : p.tipo)} · ${escapeHtml(detalhe)}</span>
        </span>
        <i class="bi bi-chevron-right text-muted"></i>`;
      btn.addEventListener('click', () => focusObject(f.id));
      list.appendChild(btn);
    });
    $('#resultCount').textContent = items.length;
    $('#emptyState').classList.toggle('d-none', items.length > 0);
  }

  function renderCounters() {
    CFG.types.forEach(t => {
      const n = features.filter(f => f.properties.tipo === t.key).length;
      const el = document.querySelector(`[data-count-for="${t.key}"]`);
      if (el) el.textContent = n;
    });
  }

  function focusObject(id) {
    const layer = layerById.get(id);
    if (!layer) return;
    if (layer.getBounds) map.flyToBounds(layer.getBounds(), { maxZoom: 19, duration: 0.8 });
    else map.flyTo(layer.getLatLng(), 19, { duration: 0.8 });
    layer.openPopup();
    const off = bootstrap.Offcanvas.getInstance($('#sidebar'));
    if (off) off.hide();
  }

  let searchTimer;
  $('#searchInput').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadCatalog, 300);
  });
  document.querySelectorAll('.cat-filter, #filterUso, #filterSituacao').forEach(el => el.addEventListener('change', render));
  $('#btnRetry').addEventListener('click', loadCatalog);

  // ---------- Desenho + Ingestão (G3) ----------
  const drawnItems = new L.FeatureGroup().addTo(map);
  const shape = (c) => ({ shapeOptions: { color: c, weight: 2 } });
  map.addControl(new L.Control.Draw({
    edit: { featureGroup: drawnItems },
    draw: {
      circle: false, circlemarker: false, polyline: false, // o G3 aceita só Point e Polygon
      rectangle: shape(types.Edificacao.color),
      polygon: shape(types.Edificacao.color),
      marker: true,
    },
  }));

  const form = $('#ingestionForm');
  const btnSubmit = $('#btnSubmit');
  const btnSubmitText = $('#btnSubmitText');
  const drawStatus = $('#drawStatus');
  const drawStatusText = $('#drawStatusText');
  const feedback = $('#submitFeedback');
  let pendingGeometry = null;

  const round8 = (n) => Math.round(n * 1e8) / 1e8;
  const roundCoords = (c) => (typeof c === 'number' ? round8(c) : c.map(roundCoords));
  const tipoDaGeometria = (g) => (g.type === 'Point' ? 'PontoDeInteresse' : 'Edificacao');

  function syncForm() {
    const tipo = $('#objTipo').value;
    document.querySelectorAll('[data-for]').forEach(el => el.classList.toggle('d-none', el.dataset.for !== tipo));
    const portaria = tipo === 'PontoDeInteresse' && $('#objCategoriaPoi').value === 'portaria';
    const externa = tipo === 'Edificacao' && $('#objLocalizacao').value === 'externa';
    $('#portariaFields').classList.toggle('d-none', !portaria);
    $('#enderecoFields').classList.toggle('d-none', !(portaria || externa));
  }
  ['#objTipo', '#objCategoriaPoi', '#objLocalizacao'].forEach(s => $(s).addEventListener('change', syncForm));

  function setDrawState(ready, geomType) {
    btnSubmit.disabled = !ready;
    btnSubmitText.textContent = ready ? 'Enviar para revisão' : 'Desenhe no mapa para habilitar';
    drawStatus.className = `alert d-flex gap-2 align-items-start small ${ready ? 'alert-success' : 'alert-secondary'}`;
    drawStatusText.innerHTML = ready
      ? `<strong>Geometria capturada</strong> (${escapeHtml(geomType === 'Point' ? 'ponto' : 'polígono')}). Preencha os dados abaixo e envie.`
      : '<strong>Passo 1:</strong> use as ferramentas no canto esquerdo do mapa para desenhar um <strong>polígono</strong> (edificação) ou um <strong>marcador</strong> (ponto de interesse).';
  }

  function captured(layer) {
    pendingGeometry = layer.toGeoJSON().geometry;
    $('#objTipo').value = tipoDaGeometria(pendingGeometry);
    syncForm();
    setDrawState(true, pendingGeometry.type);
  }

  map.on(L.Draw.Event.CREATED, (e) => {
    drawnItems.clearLayers();
    drawnItems.addLayer(e.layer);
    captured(e.layer);
    hideFeedback();
    logEvent(`[UI] Geometria capturada (${pendingGeometry.type}). Aguardando metadados...`, 'ui');
    showTab('#tab-register');
    if (window.matchMedia('(max-width: 991.98px)').matches) bootstrap.Offcanvas.getOrCreateInstance($('#sidebar')).show();
    $('#objName').focus({ preventScroll: true });
  });
  map.on(L.Draw.Event.EDITED, () => { const l = drawnItems.getLayers(); if (l.length) captured(l[0]); });
  map.on(L.Draw.Event.DELETED, () => {
    if (drawnItems.getLayers().length === 0) { pendingGeometry = null; setDrawState(false); }
  });

  function hideFeedback() { feedback.className = 'd-none'; feedback.innerHTML = ''; }
  function showFeedback(kind, html) { feedback.className = `alert alert-${kind} small`; feedback.innerHTML = html; }

  function buildProperties(tipo) {
    const nome = $('#objName').value.trim();
    const endereco = () => ({
      logradouro: $('#objLogradouro').value.trim(), numero: $('#objNumeroEnd').value.trim(),
      municipio: 'São Paulo', uf: 'SP',
    });
    if (tipo === 'PontoDeInteresse') {
      const categoria = $('#objCategoriaPoi').value;
      const p = { tipo, nome, categoria };
      if (categoria === 'portaria') { p.numeroPortaria = parseInt($('#objNumeroPortaria').value, 10); p.endereco = endereco(); }
      return p;
    }
    const p = {
      tipo, nome,
      numeroMapa: parseInt($('#objNumeroMapa').value, 10),
      localizacao: $('#objLocalizacao').value,
      categoriaUso: $('#objCategoriaUso').value,
      situacao: $('#objSituacao').value,
    };
    const h = $('#objHomenageado').value.trim();
    if (h) p.homenageado = h;
    if (p.localizacao === 'externa') p.endereco = endereco();
    return p;
  }

  function validateForm(tipo) {
    let ok = true;
    const need = (sel, cond) => { const el = $(sel); const bad = !cond; el.classList.toggle('is-invalid', bad); if (bad) ok = false; };
    need('#objName', $('#objName').value.trim().length > 0);
    const portaria = tipo === 'PontoDeInteresse' && $('#objCategoriaPoi').value === 'portaria';
    const externa = tipo === 'Edificacao' && $('#objLocalizacao').value === 'externa';
    if (tipo === 'Edificacao') {
      const n = parseInt($('#objNumeroMapa').value, 10);
      need('#objNumeroMapa', Number.isInteger(n) && n >= 1 && n <= 999);
    }
    if (portaria) need('#objNumeroPortaria', parseInt($('#objNumeroPortaria').value, 10) >= 1);
    if (portaria || externa) {
      need('#objLogradouro', $('#objLogradouro').value.trim().length > 0);
      need('#objNumeroEnd', $('#objNumeroEnd').value.trim().length > 0);
    }
    return ok;
  }

  function errosDeDominio(data) {
    const itens = (data && data.detalhes) || [];
    if (!itens.length) return '';
    return '<ul class="mb-0 mt-2 ps-3">' + itens.slice(0, 8).map(d =>
      `<li><code>${escapeHtml(d.codigo)}</code>${d.regra ? ` <span class="badge text-bg-secondary">${escapeHtml(d.regra)}</span>` : ''} ${escapeHtml(d.mensagem)}${d.local ? ` <span class="text-muted">(${escapeHtml(d.local)})</span>` : ''}</li>`).join('') + '</ul>';
  }

  const MENSAGENS = {
    0: 'Não foi possível chegar ao servidor.',
    401: 'O G5 não está autorizado no G3 (confira G3_TOKEN).',
    403: 'O perfil configurado não pode enviar submissões.',
    409: 'A chave de idempotência já foi usada com outro conteúdo.',
    502: 'O serviço de ingestão (G3) está indisponível.',
  };

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!pendingGeometry) return;
    const tipo = $('#objTipo').value;
    form.querySelectorAll('.is-invalid').forEach(el => el.classList.remove('is-invalid'));
    if (!validateForm(tipo)) { showFeedback('warning', 'Confira os campos destacados.'); return; }

    const body = {
      operacao: 'CADASTRO',
      feature: {
        type: 'Feature',
        geometry: { type: pendingGeometry.type, coordinates: roundCoords(pendingGeometry.coordinates) },
        properties: buildProperties(tipo),
      },
    };

    btnSubmit.disabled = true;
    btnSubmitText.textContent = 'Enviando...';
    hideFeedback();
    try {
      const { data } = await api('POST', '/api/ingestao/v1/submissoes', {
        body, headers: { 'Idempotency-Key': uuid() }, tag: '/v1/submissoes (CADASTRO)',
      });
      logEvent(`[G3] Submissão ${data.id} ${data.estado} (revisão ${data.revisao}) → ${data.objetoId}`, 'event');

      // Mostra a proposta no mapa como "aguardando revisão" (tracejado) até a aprovação.
      const layer = L.geoJSON(body.feature, {
        style: { color: colorOf(tipo), weight: 2, dashArray: '6 4', fillOpacity: 0.12 },
        pointToLayer: (f, ll) => L.circleMarker(ll, { radius: 9, color: colorOf(tipo), weight: 2, dashArray: '3 3', fillColor: '#fff', fillOpacity: 0.8 }),
      }).bindTooltip(`${escapeHtml(body.feature.properties.nome)} · aguardando revisão`, { sticky: true });
      pendingLayerGroup.addLayer(layer);

      drawnItems.clearLayers();
      pendingGeometry = null;
      form.reset();
      syncForm();
      setDrawState(false);
      showFeedback('success', `<strong>Enviado para revisão.</strong><br><code>${escapeHtml(data.objetoId)}</code><br>Submissão <code>${escapeHtml(data.id)}</code> · estado ${escapeHtml(data.estado)}.`);
      showToast(`"${body.feature.properties.nome}" enviado para revisão.`);
    } catch (err) {
      setDrawState(true, pendingGeometry.type);
      const d = err.data || {};
      const base = d.mensagem || MENSAGENS[err.status] || 'Não foi possível enviar a submissão.';
      showFeedback(err.status === 422 ? 'danger' : 'warning',
        `<strong>${escapeHtml(base)}</strong>${errosDeDominio(d)}`);
    }
  });

  // ---------- Inicialização ----------
  logEvent(`[G5] Vocabulários carregados de: ${CFG.vocabOrigem}`, 'event');
  syncForm();
  refreshHealth();
  setInterval(refreshHealth, 30000);
  loadCatalog();
})();
